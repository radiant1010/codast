"""Worker functions checked inside this process.

Documents are read in spawned processes that the parent stops at once, so coverage never sees their code.
The same behaviour tests run here again with each worker body on a thread and the real pipe protocol.
"""
import ctypes
import inspect
import logging
import multiprocessing
import queue
import threading
import zlib
from types import SimpleNamespace

import pytest
from pdfminer import pdftypes

from app.core import material_image_guard as image_guard
from tests import test_image_guard, test_original_materials, test_pdf_materials, test_pdf_pages
from tests.test_original_materials import store  # noqa: F401, a fixture

CLOSED = object()


class End:
    """One end of a pipe. Parent and worker share it here, so only the end of the worker closes it."""

    def __init__(self, inbox, outbox):
        self.inbox, self.outbox, self.waiting = inbox, outbox, []

    def send(self, item):
        self.outbox.put(item)

    def poll(self, timeout=0):
        if not self.waiting:
            try: self.waiting.append(self.inbox.get(timeout=timeout) if timeout else self.inbox.get_nowait())
            except queue.Empty: return False
        return True

    def recv(self):
        item = self.waiting.pop() if self.waiting else self.inbox.get()
        if item is CLOSED: raise EOFError()
        return item

    def close(self):
        pass


class ThreadProcess:
    pid = None

    def __init__(self, target, args, daemon):
        self.ends = [arg for arg in args if isinstance(arg, End)]
        self.thread = threading.Thread(target=self._run, args=(target, args), daemon=daemon)

    def _run(self, target, args):
        try: target(*args)
        finally:
            for end in self.ends: end.outbox.put(CLOSED)

    def start(self):
        self.pid = 1
        self.thread.start()

    def is_alive(self):
        return self.thread.is_alive()

    def terminate(self):
        for end in self.ends: end.inbox.put(CLOSED)

    def join(self):
        self.thread.join(30)
        assert not self.thread.is_alive()


def pipe(duplex=True):
    first, second = queue.Queue(), queue.Queue()
    return End(first, second), End(second, first)


@pytest.fixture
def inline(monkeypatch):
    """Run worker bodies on threads and undo what they change for their whole process."""
    monkeypatch.setattr(multiprocessing, 'get_context', lambda method: SimpleNamespace(Pipe=pipe, Process=ThreadProcess))
    limits = []
    monkeypatch.setattr(image_guard, '_limit_memory', limits.append)
    for owner, name in ((zlib, 'decompress'), (pdftypes, 'decompress_corrupted'), (pdftypes.PDFStream, 'decode')):
        monkeypatch.setattr(owner, name, getattr(owner, name))
    yield limits
    logging.disable(logging.NOTSET)


def plain(module, *skipped):
    """Behaviour tests of a module that need no fixture and no parameter."""
    return [pytest.param(test, id=name, marks=getattr(test, 'pytestmark', [])) for name, test in vars(module).items()
            if name.startswith('test_') and name not in skipped and not inspect.signature(test).parameters]


@pytest.mark.parametrize('check', plain(test_pdf_materials)+plain(test_pdf_pages))
def test_pdf_reader_behaves_the_same_in_process(inline, check):
    check()
    assert set(inline) <= {image_guard.MAX_MEMORY}


@pytest.mark.parametrize('check', plain(test_image_guard))
def test_picture_worker_behaves_the_same_in_process(inline, check):
    check()


@pytest.mark.parametrize('oversize_predictor,one_over', [(False, False), (True, False), (False, True)])
def test_original_pdf_check_behaves_the_same_in_process(inline, store, oversize_predictor, one_over):
    test_original_materials.test_original_pdf_validation_and_decompression_limit(store, oversize_predictor, one_over)


class Kernel:
    """Only the calls that put this process under a memory limit; making them for real would limit the test run."""

    def __init__(self, assigned):
        self.assigned, self.limit = assigned, None
        for name in ('CreateJobObjectW', 'GetCurrentProcess', 'SetInformationJobObject', 'AssignProcessToJobObject'):
            setattr(self, name, SimpleCall(getattr(self, '_'+name)))

    def _CreateJobObjectW(self, *_): return 7
    def _GetCurrentProcess(self): return 9
    def _SetInformationJobObject(self, job, kind, limits, size):
        self.limit = job, kind, limits._obj.ProcessMemory, limits._obj.Basic.LimitFlags
        return 1
    def _AssignProcessToJobObject(self, job, process): return self.assigned and (job, process) == (7, 9)


class SimpleCall:
    def __init__(self, call): self.call = call
    def __call__(self, *args): return self.call(*args)


@pytest.mark.skipif(not hasattr(ctypes, 'WinDLL'), reason='Windows job objects')
@pytest.mark.parametrize('assigned', [True, False])
def test_memory_limit_is_set_or_the_worker_stops(monkeypatch, assigned):
    kernel = Kernel(assigned)
    monkeypatch.setattr(ctypes, 'WinDLL', lambda *args, **kwargs: kernel)
    if assigned: image_guard._limit_memory(image_guard.MAX_MEMORY)
    else:
        with pytest.raises(OSError, match='memory limit'): image_guard._limit_memory(image_guard.MAX_MEMORY)
    assert kernel.limit == (7, 9, image_guard.MAX_MEMORY, 0x100)
