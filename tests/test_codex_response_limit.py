import io
import json
import subprocess
import sys
from types import SimpleNamespace
import pytest
from app.llm.codex_status import query_readonly, ResponseLimitError


def test_readonly_response_limit_is_explicit_and_configurable(monkeypatch):
    class Process:
        def __init__(self, *args, **kwargs):
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO((json.dumps({'id': 1, 'result': {}})+'\n'+
                                     json.dumps({'id': 2, 'result': {'body': 'x'*300}})+'\n').encode())
        def poll(self):
            return 0
        def wait(self, **kwargs):
            return 0
    monkeypatch.setattr('app.llm.codex_status.subprocess.Popen', Process)
    with pytest.raises(ResponseLimitError):
        query_readonly('fixture', [('thread/read', {})], max_response_bytes=100)
    assert query_readonly('fixture', [('thread/read', {})], max_response_bytes=1000)[0]['result']['body'] == 'x'*300


# The real process protocol, with a small Python program in place of `codex app-server` --------

SERVER = '''
import json, sys
mode = {mode!r}
for line in sys.stdin:
    call = json.loads(line)
    if 'id' not in call: continue
    if mode == 'exit' and call['id'] == 2: break
    print(json.dumps({{'id': 99, 'notice': True}}), flush=True)
    print(json.dumps({{'id': call['id'], ('error' if mode == 'refuse' else 'result'): call['method']}}), flush=True)
'''


@pytest.fixture
def server(monkeypatch):
    started = []
    def start(mode):
        popen = subprocess.Popen
        def replaced(argv, **kwargs):
            if argv[1:] != ['app-server', '--stdio']: return popen(argv, **kwargs)
            started.append(popen([sys.executable, '-c', SERVER.format(mode=mode)], **kwargs))
            return started[-1]
        monkeypatch.setattr('app.llm.codex_status.subprocess.Popen', replaced)
    yield start
    assert started and all(process.poll() is not None for process in started)


def test_answers_are_matched_by_number_and_the_process_is_stopped(server):
    server('answer')
    replies = query_readonly('codex.exe', [('model/list', {}), ('config/read', {})])
    assert [reply['result'] for reply in replies] == ['model/list', 'config/read']


@pytest.mark.parametrize('mode,message', [('refuse', 'initialization'), ('exit', 'exited')])
def test_a_refusing_or_vanishing_server_is_an_error(server, mode, message):
    server(mode)
    with pytest.raises(OSError, match=message): query_readonly('codex.exe', [('model/list', {})])


def test_a_silent_server_is_given_up_on(server, monkeypatch):
    server('answer')
    clock = iter([0, 100, 100, 100])
    monkeypatch.setattr('app.llm.codex_status.time', SimpleNamespace(monotonic=lambda: next(clock)))
    with pytest.raises(TimeoutError): query_readonly('codex.exe', [])


def test_only_reading_methods_can_be_called():
    with pytest.raises(ValueError, match='읽기 전용'): query_readonly('codex.exe', [('turn/start', {})])
