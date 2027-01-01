"""Native CLI adapters; inherit user configuration, never invoke a command shell."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import threading
import time

from app.core.questions import QUESTION_INSTRUCTION
from app.llm.claude_options import claude_options, claude_version
from app.llm.providers import PROVIDERS, CliExecutionError


CLAUDE_TOOLS_CACHE = {}
CLAUDE_TOOLS_TIMEOUT = 10
CLAUDE_TOOLS_LOCK = threading.Lock()
# Personal MCP servers are slow to start and never counted among the built-in tools.
IGNORE_PERSONAL_MCP = ('--strict-mcp-config', '--mcp-config', json.dumps({'mcpServers': {}}))
HEARTBEATS = ('heartbeat', 'ping', 'keep_alive', 'keepalive')


def claude_builtin_tools(path) -> list[str] | None:
    with CLAUDE_TOOLS_LOCK:
        try:
            key = (path, claude_version(path))
            if key not in CLAUDE_TOOLS_CACHE:
                tools, rejected = announced_tools(path, IGNORE_PERSONAL_MCP)
                if rejected:
                    tools, _ = announced_tools(path)
                if tools is None:
                    return None
                CLAUDE_TOOLS_CACHE[key] = tools
            return CLAUDE_TOOLS_CACHE[key]
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None


def announced_tools(path, flags=()):
    """Start Claude in an empty folder and stop it once it lists its tools.

    Returns the tools, and whether the CLI ended by itself with an error, as one that does not know a flag does.
    """
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    with tempfile.TemporaryDirectory() as cwd:
        process = subprocess.Popen(
            [path, '-p', '--output-format', 'stream-json', '--verbose', '--no-session-persistence', *flags],
            cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **options)
        timed_out = threading.Event()

        def expire():
            timed_out.set()
            try:
                process.kill()
            except OSError:
                pass

        timer = threading.Timer(CLAUDE_TOOLS_TIMEOUT, expire)
        timer.start()
        tools, status = None, 0
        try:
            try:
                process.stdin.write(b'ok')
                process.stdin.close()
            except OSError:
                pass  # It already ended; its exit code says why.
            announced, tools = first_tool_list(process.stdout)
            if not announced:
                status = process.wait(timeout=CLAUDE_TOOLS_TIMEOUT)
        finally:
            timer.cancel()
            timer.join()
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
            process.stdin.close()
            process.stdout.close()
    return (None, False) if timed_out.is_set() else (tools, status > 0)


def first_tool_list(stdout):
    """Whether Claude announced its tools, and the built-in ones if the list is usable."""
    for line in stdout:
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(event, dict) and event.get('type') == 'system' and event.get('subtype') == 'init':
            names = event.get('tools')
            usable = isinstance(names, list) and all(isinstance(name, str) for name in names) and 'Read' in names
            return True, [name for name in names if not name.startswith('mcp__')] if usable else None
    return False, None


def discovery_candidates(client):
    """Enumerate PATH and bounded native install locations; never run shell wrappers."""
    provider = PROVIDERS[client]
    found = shutil.which(provider.command)
    if found:
        yield Path(found)
    if os.name != 'nt':
        return
    try:
        yield Path.home() / '.local' / 'bin' / (provider.command + '.exe')
    except RuntimeError:
        pass
    yield from provider.install_locations()


def executable(client, configured=''):
    if client not in PROVIDERS:
        raise ValueError('지원하지 않는 클라이언트입니다.')
    path = configured
    if not path:
        candidates = list(dict.fromkeys(p.resolve() for p in discovery_candidates(client)
                                       if p.is_file() and (os.name != 'nt' or p.suffix.lower() == '.exe')))
        path = str(PROVIDERS[client].choose(candidates)) if candidates else ''
    if not path or not Path(path).is_file():
        raise FileNotFoundError(f'{PROVIDERS[client].name} 실행 파일을 찾지 못했습니다. 설치 후 클라이언트 화면에서 경로를 지정하세요.')
    path = str(Path(path).resolve())
    if os.name == 'nt' and Path(path).suffix.lower() != '.exe':
        raise ValueError('Windows에서는 네이티브 .exe 경로를 지정하세요. 셸 래퍼는 실행하지 않습니다.')
    return path


class ProcessRunner:
    limit = 4 * 1024 * 1024

    async def run(self, argv, cwd, prompt='', timeout=600, on_line=None, env=None):
        cancel = threading.Event()
        worker = asyncio.create_task(asyncio.to_thread(self._run, argv, cwd, prompt, timeout, cancel, on_line, env))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            cancel.set()
            while True:
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    if not worker.cancelled():
                        continue
                except Exception:
                    pass
                break
            raise

    @staticmethod
    def kill(process):
        if os.name == 'nt':
            result = subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
            if result.returncode and process.poll() is None:
                process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def _run(self, argv, cwd, prompt, timeout, cancel, on_line=None, env=None):
        kwargs = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, **kwargs)
        buffers = [bytearray(), bytearray()]
        overflow = threading.Event()
        reader_errors = []

        def drain(stream, target, channel):
            pending = bytearray()
            try:
                while chunk := stream.read1(4096):
                    if len(target) + len(chunk) > self.limit:
                        overflow.set()
                        continue
                    target.extend(chunk)
                    if on_line:
                        pending.extend(chunk)
                        while b'\n' in pending:
                            line, _, rest = pending.partition(b'\n')
                            pending = bytearray(rest)
                            on_line(channel, line.decode('utf-8', errors='replace'))
                if pending and on_line:
                    on_line(channel, pending.decode('utf-8', errors='replace'))
            except Exception as exc:
                reader_errors.append(exc)
            finally:
                stream.close()

        readers = [threading.Thread(target=drain, args=(stream, target, channel), daemon=True)
                   for stream, target, channel in zip((process.stdout, process.stderr), buffers, ('stdout','stderr'))]
        for reader in readers:
            reader.start()
        # Writing stdin in its own thread also permits cancellation if a client never reads it.
        def feed():
            try:
                process.stdin.write(prompt.encode('utf-8'))
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass
        writer = threading.Thread(target=feed, daemon=True)
        writer.start()
        started = time.monotonic()
        try:
            while process.poll() is None:
                if cancel.is_set():
                    raise RuntimeError('실행이 취소되었습니다.')
                if overflow.is_set():
                    raise ValueError('클라이언트 출력이 4 MiB 한도를 초과했습니다.')
                if reader_errors:
                    raise reader_errors[0]
                if timeout is not None and time.monotonic() - started > timeout:
                    raise TimeoutError(f'클라이언트 실행 제한 시간({timeout}초)을 초과했습니다.')
                cancel.wait(.1)
        finally:
            if process.poll() is None:
                self.kill(process)
            process.wait(timeout=10)
            for reader in readers:
                reader.join(timeout=2)
            writer.join(timeout=2)
        if overflow.is_set():
            raise ValueError('클라이언트 출력 한도를 초과했습니다.')
        if reader_errors:
            raise reader_errors[0]
        return process.returncode, *(b.decode('utf-8', errors='replace') for b in buffers)


class CliAdapter:
    def __init__(self, client, path, runner=None):
        self.client, self.path = client, path
        self.provider = PROVIDERS[client]
        self.runner = runner or ProcessRunner()
        self.on_event = None
        self.on_metrics = None
        self.on_progress = None
        self.timeout_seconds = 600
        self.metrics = {}
        self.seen_text = {}
        self.task_calls = {}
        self.model = None
        self.reasoning_effort = None
        self.ultracode = None
        self.original_paths = []
        self.persist_session = True

    @property
    def resumable(self):
        """Whether the CLI keeps this run's session for a later turn."""
        return self.persist_session or self.provider.always_resumable

    def arguments(self, mode, session=None, mcp_args=None):
        return self.provider.arguments(self, mode, session, mcp_args)

    async def check_model(self):
        """Refuse a model, effort or Ultracode choice the installed Claude Code cannot run."""
        choices = await asyncio.to_thread(claude_options, self.path)
        model = next((row for row in choices['models'] if row['model'] == self.model), None)
        if model and not model['available']:
            raise ValueError('선택한 모델에는 Claude Code '+model['minimumVersion']+' 이상이 필요합니다.')
        efforts = [row['reasoningEffort'] for row in model['supportedReasoningEfforts']] if model else []
        if model and self.reasoning_effort and self.reasoning_effort not in efforts:
            raise ValueError('선택한 모델의 추론 강도를 확인할 수 없거나 지원하지 않습니다. 모델과 강도를 다시 선택하세요.')
        if self.ultracode and not choices['ultracode']:
            raise ValueError('Ultracode를 켜려면 Claude Code 2.1.284 이상이 필요합니다.')
        if self.ultracode and 'xhigh' not in efforts:
            raise ValueError('Ultracode를 켜려면 Extra high를 지원하는 모델을 선택하세요.')

    async def task_tools(self):
        tools = await asyncio.to_thread(claude_builtin_tools, self.path)
        if tools:
            return ['--tools', ','.join(tools + ['TaskCreate', 'TaskUpdate', 'TaskList', 'TaskGet'])]
        if self.on_event:
            self.on_event('warning', '작업 계획 표시를 켜지 못했습니다. Claude 도구 목록을 확인하지 못했습니다.')
        return []

    async def execute(self, context, cwd, mode, session=None):
        provider = self.provider
        if 'ultracode' in provider.capabilities and (self.model or self.ultracode):
            await self.check_model()
        from app.core.toolchain import Toolchain, TOOL_GUIDE, client_arguments
        servers = Toolchain().configuration(cwd) if 'mcp_injection' in provider.capabilities else {}
        argv = self.arguments(mode, session, client_arguments(self.client, servers))
        guide = ''
        if 'task_plan' in provider.capabilities:
            argv += await self.task_tools()
            # Measured 2026-11-08: Claude ignored a softer sentence or one placed after the question format
            # (0 of 13 runs); this wording right after the opening line was followed in 5 of 5 multi-step runs.
            guide = ('이 요청이 두 단계 이상이면 작업을 시작하기 전에 반드시 TaskCreate 도구로 단계를 모두 등록하고, 각 단계를 시작할 때 '
                     'TaskUpdate로 status를 in_progress로, 마칠 때 completed로 바꾸세요. 이 작업 목록은 사용자 화면에 진행 상황으로 '
                     '표시됩니다. 한 번에 끝나는 요청에는 만들지 마세요.\n')
        prompt = '프로젝트 규칙과 선택 자료를 참고하여 현재 요청을 처리하세요. history는 이전 대화 기록입니다.\n' + guide + QUESTION_INSTRUCTION + (TOOL_GUIDE if servers else '') + context
        options = {'timeout': self.timeout_seconds}
        if self.on_event:
            options['on_line'] = self.stream_line
        code, stdout, stderr = await self.runner.run(argv, cwd, provider.prompt(prompt), **options)
        if code:
            detail = f'종료 코드: {code}\n\n표준 출력:\n{stdout}\n\n표준 오류:\n{stderr}'
            raise CliExecutionError(self.client, detail, provider.failure_message(stderr + stdout))
        try:
            return self.parse(stdout)
        except ValueError as exc:
            raise CliExecutionError(self.client, stdout + '\n\n응답 처리 오류:\n' + str(exc),
                                    provider.name + '의 최종 응답 형식 또는 완료 결과를 확인하지 못했습니다. CLI 연결 상태를 확인한 뒤 다시 시도하세요.') from exc

    def stream_line(self, channel, line):
        if channel == 'stderr':
            if line.strip():
                self.on_event('warning', line)
            return
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return
        kind = event.get(self.provider.event_key) if isinstance(event, dict) else None
        if not isinstance(kind, str) or kind in HEARTBEATS or kind == 'system' and event.get('subtype') in HEARTBEATS:
            return
        if self.on_progress and self.is_progress_event(event):
            self.on_progress()
        found = self.provider.metrics(self, event) if self.on_metrics else None
        if found:
            self.on_metrics(found)
        self.provider.show(self, event, line)
        plan = self.plan_event(event)
        if plan is not None:
            self.on_event('plan', json.dumps(plan, ensure_ascii=False))

    def is_progress_event(self, event):
        return self.provider.is_progress(event)

    def plan_event(self, event):
        return self.provider.plan_event(self, event)

    def parse(self, stdout):
        return self.provider.parse(stdout)


async def probe(client, configured=''):
    try:
        path = executable(client, configured)
    except (ValueError, FileNotFoundError) as exc:
        row = {'client': client, 'state': 'missing', 'path': configured, 'detail': str(exc)}
        return {**row, 'install_command': PROVIDERS[client].install_command} if client in PROVIDERS else row
    try:
        runner = ProcessRunner()

        async def run(*args):
            return await runner.run([path, *args], str(Path(path).parent), timeout=10)

        code, out, err = await run('--version')
        if code:
            raise RuntimeError((err or out)[-1000:])
        auth = await PROVIDERS[client].auth(run)
        return {'client': client, 'state': 'installed', 'path': path, 'version': out.strip()[:200], 'auth': auth,
                'execution_state': 'not_verified',
                'next_action': {'ready': None, 'check_required': 'login'}.get(auth, 'check_auth')}
    except (OSError, ValueError, RuntimeError, TimeoutError):
        return {'client': client, 'state': 'error', 'path': path, 'auth': 'unknown',
                'detail': 'CLI 확인에 실패했습니다. 실행 권한과 설치 상태를 확인하세요.', 'next_action': 'check_cli'}
