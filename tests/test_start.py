"""start.py: port choice, bounded shutdown, and the record that lets the desktop app find this server."""
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = '''
import asyncio, subprocess, sys
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

def create_app():
    app = FastAPI()

    @app.get('/events')
    async def events():
        async def stream():
            while True:
                yield 'data: x\\n\\n'
                await asyncio.sleep(.05)
        return StreamingResponse(stream(), media_type='text/event-stream')

    @app.get('/child')
    def child():
        # A child without its own stdin must not wait for the pipe the server is watching.
        return subprocess.run([sys.executable, '-c', 'print(1)'], capture_output=True, timeout=10).returncode
    return app
'''


@pytest.fixture
def start(monkeypatch, tmp_path):
    """Run a copy of start.py in-process with a recorded uvicorn.run, away from this checkout's record."""
    calls = []
    script = tmp_path / 'start.py'
    script.write_bytes((ROOT / 'start.py').read_bytes())
    monkeypatch.setattr('app.core.material_image_guard.install_model', lambda: True)
    monkeypatch.setattr('uvicorn.run', lambda *args, **options: calls.append(options))
    monkeypatch.delenv('CODAST_PORT', raising=False)

    def run(*arguments):
        monkeypatch.setattr(sys, 'argv', ['start.py', *arguments])
        runpy.run_path(str(script), run_name='__main__')
        return calls[-1]
    return run


def test_default_port_is_unchanged_and_open_streams_cannot_block_exit(start):
    options = start()
    assert (options['host'], options['port'], options['timeout_graceful_shutdown']) == ('127.0.0.1', 8765, 2)


def test_port_comes_from_the_environment_and_the_argument_wins(start, monkeypatch):
    monkeypatch.setenv('CODAST_PORT', '8801')
    assert start()['port'] == 8801
    assert start('--port', '8802')['port'] == 8802


@pytest.mark.parametrize('value', ['0', '65536', 'web'])
def test_invalid_ports_are_refused(start, monkeypatch, value):
    with pytest.raises(SystemExit):
        start('--port', value)
    monkeypatch.setenv('CODAST_PORT', value)
    with pytest.raises(SystemExit):
        start()


@pytest.fixture
def server(tmp_path):
    """A real start.py process in a copied project, so the record never touches this checkout."""
    (tmp_path / 'start.py').write_bytes((ROOT / 'start.py').read_bytes())
    for package in ('app', 'app/core'):
        (tmp_path / package).mkdir()
        (tmp_path / package / '__init__.py').touch()
    (tmp_path / 'app/main.py').write_text(FIXTURE, encoding='utf-8')
    (tmp_path / 'app/core/material_image_guard.py').write_text('def install_model(): pass\n', encoding='utf-8')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen([sys.executable, 'start.py', '--port', str(port), '--stop-with-stdin'], cwd=tmp_path,
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f'http://127.0.0.1:{port}'
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                socket.create_connection(('127.0.0.1', port), timeout=.2).close()
                break
            except OSError:
                assert process.poll() is None, 'start.py stopped early'
                assert time.monotonic() < deadline, 'start.py did not open the requested port'
        yield process, url, port, tmp_path / '.local/server.json'
    finally:
        process.kill()
        process.wait()


def test_closing_stdin_stops_the_server_despite_an_open_stream(server):
    process, url, port, record = server
    saved = json.loads(record.read_text(encoding='utf-8'))
    assert saved['port'] == port and saved['pid'] != os.getpid()
    with urlopen(url + '/child', timeout=15) as response:
        assert response.read() == b'0'
    with urlopen(url + '/events', timeout=5) as stream:
        assert stream.readline().startswith(b'data')
        process.stdin.close()
        assert process.wait(timeout=8) == 0
    assert not record.exists()


def test_exit_keeps_a_record_that_a_newer_server_wrote(server):
    process, _, _, record = server
    newer = json.dumps({'pid': 1, 'port': 1})
    record.write_text(newer, encoding='utf-8')
    process.stdin.close()
    process.wait(timeout=8)
    assert record.read_text(encoding='utf-8') == newer


def test_a_server_that_cannot_open_its_port_keeps_the_running_servers_record(server):
    process, _, port, record = server
    before = record.read_text(encoding='utf-8')
    second = subprocess.run([sys.executable, 'start.py', '--port', str(port)], cwd=record.parents[1],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    assert second.returncode != 0 and process.poll() is None
    assert record.read_text(encoding='utf-8') == before
