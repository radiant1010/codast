"""Start the local harness with the project's standard single-process settings."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import threading
import time

import uvicorn

# Lets the desktop app recognise a CODAST server of this checkout that is already running.
RECORD = Path(__file__).resolve().parent / '.local/server.json'


def port_number(value):
    number = int(value)
    if not 1 <= number <= 65535:
        raise ValueError(value)
    return number


def stop_with_stdin():
    """Shut down when the process holding our stdin pipe closes it or dies."""
    pipe = os.dup(0)
    # Children inherit fd 0. Left on the watched pipe, they would hang at startup on Windows.
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)

    def watch():
        while os.read(pipe, 1024):
            pass
        signal.raise_signal(signal.SIGINT)
        time.sleep(15)
        os._exit(1)  # Nobody is left to stop a server whose shutdown hangs.
    threading.Thread(target=watch, daemon=True).start()


def write_record(port):
    with socket.socket() as probe:
        try:
            probe.bind(('127.0.0.1', port))
        except OSError:
            return  # Another server owns the port and its record; uvicorn reports the conflict.
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps({'pid': os.getpid(), 'port': port}), encoding='utf-8')


def remove_record():
    try:
        if json.loads(RECORD.read_text(encoding='utf-8'))['pid'] == os.getpid():
            RECORD.unlink()
    except (OSError, ValueError, KeyError, TypeError):
        pass


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Start the local CODAST server.')
    parser.add_argument('--port', type=port_number, default=os.getenv('CODAST_PORT') or '8765')
    parser.add_argument('--stop-with-stdin', action='store_true', help='stop when standard input closes (desktop app)')
    options = parser.parse_args()
    if options.stop_with_stdin:
        stop_with_stdin()
    from app.core.material_image_guard import install_model
    install_model()  # Setup only: skipped once verified, and a failed download never stops the server.
    write_record(options.port)
    try:
        # Open event streams never finish on their own, so an unbounded wait would block every exit.
        uvicorn.run('app.main:create_app', factory=True, host='127.0.0.1', port=options.port,
                    timeout_graceful_shutdown=2)
    finally:
        remove_record()
