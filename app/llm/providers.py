"""What differs between the subscription CLIs: where they live, how they log in, run and answer.

app/llm/cli.py owns processes and calls these providers; `run` below is its per-run CliAdapter.
"""
import json
import os
from pathlib import Path
from typing import get_args

from app.llm.claude_options import claude_version
from app.llm.session_metrics import model_name, update_claude_metrics
from app.models.schemas import AgentResult, CliClient

CLI_CLIENTS = get_args(CliClient)
ERROR_MESSAGES = (
    (('auth_failed', 'authentication', 'unauthorized', 'not logged in', 'invalid api key', 'token_expired'),
     '인증에 실패했습니다. 설정의 CLI 연결에서 계정을 확인하고 다시 로그인하세요.'),
    (('rate limit', 'rate_limit', 'quota', 'usage limit'),
     '사용 한도에 도달했습니다. 계정의 사용량을 확인하고 한도가 풀린 뒤 다시 시도하세요.'),
    (('connection refused', 'connection reset', 'failed to connect', 'network', 'timed out', 'timeout'),
     '서버에 연결하지 못했거나 응답 시간이 초과됐습니다. 네트워크를 확인하고 다시 시도하세요.'))


class CliExecutionError(RuntimeError):
    def __init__(self, client, detail, message=None):
        self.detail = detail
        if message is None:
            raw = detail.casefold()
            message = PROVIDERS[client].name + ': ' + next(
                (text for tokens, text in ERROR_MESSAGES if any(token in raw for token in tokens)),
                '실행을 완료하지 못했습니다. 설정의 CLI 연결 상태를 확인하고 다시 시도하세요.')
        super().__init__(message + ' 실행 과정을 펼치면 오류 상세 로그를 확인할 수 있습니다.')


def json_events(stdout):
    """The JSON objects among the output lines; anything else a CLI prints is ignored."""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event


class Provider:
    """Defaults shared by the clients; each subclass states what differs and adds
    auth, arguments, is_progress, metrics, show and parse."""
    id = name = subscription_label = cli_label = command = install_command = ''
    aliases = ()
    # native_threads, mcp_injection, ultracode, task_plan, workspace_temp_delivery
    capabilities = frozenset()
    event_key = 'type'
    # False when a run asked not to persist its session cannot be resumed afterwards.
    always_resumable = True

    def install_locations(self):
        """Windows folders the installer uses, besides PATH and ~/.local/bin."""
        return ()

    def choose(self, candidates):
        return candidates[0]

    def login_argv(self, path):
        return [path, 'login']

    def prompt(self, text):
        return text

    def plan_event(self, run, event):
        """A confirmed change of the agent's own task list, if this event is one."""
        return None

    def failure_message(self, output):
        """A specific explanation for a known failure; None keeps the general one."""
        return None


class CodexProvider(Provider):
    id = command = 'codex'
    name = 'Codex'
    subscription_label, cli_label = 'ChatGPT 구독', 'Codex CLI'
    install_command = 'irm https://chatgpt.com/codex/install.ps1 | iex'
    capabilities = frozenset({'native_threads', 'mcp_injection', 'workspace_temp_delivery'})

    def install_locations(self):
        local = os.environ.get('LOCALAPPDATA')
        folder = Path(local) / 'OpenAI' / 'Codex' / 'bin' if local else None
        if folder and folder.is_dir():
            yield from sorted(folder.glob('*/codex.exe'), key=lambda p: p.stat().st_mtime, reverse=True)

    async def auth(self, run):
        status, _, _ = await run('login', 'status')
        return 'ready' if status == 0 else 'check_required'

    def arguments(self, run, mode, session, mcp_args):
        # Global config applies to both new and resumed exec sessions.
        args = [run.path, '-c', 'approval_policy="never"', '-c', f'sandbox_mode="{mode}"']
        if run.reasoning_effort:
            args += ['-c', f'model_reasoning_effort="{run.reasoning_effort}"']
        args += (mcp_args or []) + ['exec']
        if session:
            args += ['resume', session]
        if run.model:
            args += ['--model', run.model]
        return args + ['--json', '--skip-git-repo-check', '-']

    def is_progress(self, event):
        kind = event['type']
        return kind in ('thread.started', 'turn.started', 'turn.completed', 'turn.failed') or (
            kind in ('item.started', 'item.updated', 'item.completed') and isinstance(event.get('item'), dict))

    def metrics(self, run, event):
        if event['type'] == 'thread.started' and event.get('thread_id'):
            return {'session_id': event['thread_id']}
        return None

    def show(self, run, event, line):
        kind, item = event['type'], event.get('item') or {}
        if not isinstance(item, dict):
            return
        category = item.get('type')
        if kind in ('thread.started', 'turn.started'):
            run.on_event('status', kind)
        elif kind in ('error', 'turn.failed'):
            run.on_event('warning', line)
        elif kind.startswith('item.') and category in ('agent_message', 'command_execution'):
            self._show_growing(run, kind, item)
        elif kind == 'item.completed' and category == 'file_change':
            run.on_event('file', json.dumps(item.get('changes', []), ensure_ascii=False))
        elif kind in ('item.started', 'item.completed') and category in ('mcp_tool_call', 'web_search'):
            run.on_event('tool', json.dumps(item, ensure_ascii=False))

    @staticmethod
    def _show_growing(run, kind, item):
        """Each update repeats the whole text so far; show only what was added."""
        command = item['type'] == 'command_execution'
        key = (item.get('id'), item['type'])
        value = item.get('aggregated_output' if command else 'text', '')
        if command and key not in run.seen_text:
            run.on_event('tool', item.get('command', '명령 실행'))
        previous = run.seen_text.get(key, '')
        if value and value != previous:
            run.on_event('output' if command else 'assistant',
                         value[len(previous):] if value.startswith(previous) else value)
        run.seen_text[key] = value
        if command and kind == 'item.completed':
            run.on_event('status', f"명령 종료, 코드 {item.get('exit_code', '?')}")

    def failure_message(self, output):
        if 'thread-store conflict:' in output and 'already has an active writer' in output:
            return ('다른 Codex 앱이나 CLI가 이 대화를 사용 중이어서 이어갈 수 없습니다. '
                    '응답이 끝났어도 앱에서 대화를 열어 둔 동안 발생할 수 있습니다. '
                    '다른 실행을 종료한 뒤 기존 대화 불러오기로 새 채팅에 다시 연결하세요. '
                    '실패한 연결은 해제했으며 자동으로 재실행하지 않습니다.')
        return None

    def parse(self, stdout):
        messages, session, usage, completed = [], None, None, False
        for event in json_events(stdout):
            kind, item = event.get('type'), event.get('item')
            if kind == 'thread.started':
                session = event.get('thread_id')
            elif kind == 'item.completed' and isinstance(item, dict) and item.get('type') == 'agent_message':
                messages.append(self._message_text(item))
            elif kind == 'turn.completed':
                usage, completed = event.get('usage'), True
            elif kind == 'turn.failed':
                raise CliExecutionError(self.id, json.dumps(event, ensure_ascii=False))
        if not completed or not messages:
            raise ValueError('Codex의 완료 결과를 확인하지 못했습니다.')
        return AgentResult(adapter=self.id, output='\n\n'.join(messages), final_output=messages[-1], session_id=session, usage=usage)

    @staticmethod
    def _message_text(item):
        text = item.get('text', '')
        if not isinstance(text, str):
            raise ValueError('잘못된 응답 텍스트: ' + repr(text))
        return text


class ClaudeProvider(Provider):
    id = command = 'claude'
    name = 'Claude'
    subscription_label, cli_label = 'Claude 구독', 'Claude Code'
    install_command = 'irm https://claude.ai/install.ps1 | iex'
    capabilities = frozenset({'native_threads', 'mcp_injection', 'ultracode', 'task_plan'})
    always_resumable = False

    def install_locations(self):
        roaming = os.environ.get('APPDATA')
        folder = Path(roaming) / 'Claude' / 'claude-code' if roaming else None
        if folder and folder.is_dir():
            yield from sorted(folder.glob('*/*/claude.exe'))

    def choose(self, candidates):
        """The desktop app and the native installer update separately; run the newest that starts."""
        path = candidates[0]
        if os.name == 'nt' and len(candidates) > 1:
            newest = (0, 0, 0)
            for candidate in candidates:
                try:
                    version = claude_version(str(candidate))
                except ValueError:
                    continue
                if version and (number := tuple(map(int, version.split('.')))) > newest:
                    path, newest = candidate, number
        return path

    def login_argv(self, path):
        return [path, 'auth', 'login']

    async def auth(self, run):
        status, output, _ = await run('auth', 'status', '--json')
        try:
            payload = json.loads(output)
        except ValueError:
            return 'unknown'
        logged_in = payload.get('loggedIn') if isinstance(payload, dict) else None
        if logged_in is False:
            return 'check_required'
        return 'ready' if logged_in is True and status == 0 else 'unknown'

    def arguments(self, run, mode, session, mcp_args):
        args = [run.path, '-p', '--output-format', 'stream-json', '--verbose', '--include-partial-messages', '--permission-mode',
                'plan' if mode == 'read-only' else 'acceptEdits']
        mcp_args = list(mcp_args or [])
        read_rules = [self._read_rule(original) for original in run.original_paths]
        if read_rules and '--allowedTools' in mcp_args:
            position = mcp_args.index('--allowedTools') + 1
            mcp_args[position:position] = read_rules
        elif read_rules:
            args += ['--allowedTools', *read_rules]
        if session:
            args += ['--resume', session]
        if not run.persist_session:
            args.append('--no-session-persistence')
        if run.model:
            args += ['--model', run.model]
        if run.reasoning_effort:
            args += ['--effort', run.reasoning_effort]
        return args + mcp_args + ['--settings', json.dumps({'ultracode': run.ultracode is True})]

    @staticmethod
    def _read_rule(original):
        path = Path(original).as_posix()
        # Claude normalizes C:/... to /c/...; only grant reading this selected file.
        if len(path) > 2 and path[1] == ':':
            path = '/' + path[0].lower() + path[2:]
        return 'Read(/' + ''.join('\\' + c if c in '*?[]!\\' else c for c in path) + ')'

    def is_progress(self, event):
        kind = event['type']
        if kind == 'stream_event':
            nested = event.get('event')
            return isinstance(nested, dict) and nested.get('type') in (
                'message_start', 'message_delta', 'message_stop',
                'content_block_start', 'content_block_delta', 'content_block_stop')
        return kind in ('assistant', 'user', 'result') or (
            kind == 'system' and event.get('subtype') in ('init', 'compact_boundary'))

    def metrics(self, run, event):
        update_claude_metrics(run.metrics, event)
        return run.metrics if event['type'] in ('system', 'assistant', 'result') else None

    def show(self, run, event, line):
        kind = event['type']
        if kind == 'stream_event':
            delta = (event.get('event') or {}).get('delta') or {}
            if delta.get('type') == 'text_delta':
                run.on_event('assistant', delta.get('text', ''))
        elif kind == 'system':
            run.on_event('status', 'Claude, '+event.get('subtype', 'system'))
        elif kind in ('assistant', 'user'):
            self._show_blocks(run, kind, (event.get('message') or {}).get('content', []))

    @staticmethod
    def _show_blocks(run, kind, blocks):
        for block in blocks:
            category = block.get('type') if isinstance(block, dict) else None
            if kind == 'assistant' and category == 'tool_use':
                run.on_event('tool', block.get('name', '')+' '+json.dumps(block.get('input', {}), ensure_ascii=False))
            elif kind == 'user' and category == 'tool_result':
                run.on_event('output', str(block.get('content', '')))

    def plan_event(self, run, event):
        """Turn a confirmed task tool result into one plan change; anything malformed changes nothing."""
        session, message = event.get('session_id'), event.get('message')
        blocks = message.get('content') if isinstance(message, dict) else None
        if not isinstance(session, str) or not session or not isinstance(blocks, list):
            return None
        blocks = [block for block in blocks if isinstance(block, dict)]
        if event['type'] == 'assistant' and not event.get('parent_tool_use_id'):
            self._remember_task_calls(run, session, blocks)
        if event['type'] != 'user':
            return None
        call = self._confirmed_call(run, session, event, [block for block in blocks if block.get('type') == 'tool_result'])
        plan = self._plan_change(call, event['tool_use_result'], session) if call else None
        return plan if plan and self._valid_plan(plan) else None

    @staticmethod
    def _remember_task_calls(run, session, blocks):
        for block in blocks:
            if (block.get('type') == 'tool_use' and block.get('name') in ('TaskCreate', 'TaskUpdate', 'TaskList')
                    and isinstance(block.get('id'), str) and isinstance(block.get('input'), dict)):
                run.task_calls[(session, block['id'])] = block

    @staticmethod
    def _confirmed_call(run, session, event, results):
        calls = [run.task_calls.pop((session, block['tool_use_id']), None)
                 if isinstance(block.get('tool_use_id'), str) else None for block in results]
        data = event.get('tool_use_result')
        if len(results) != 1 or results[0].get('is_error') or event.get('parent_tool_use_id'):
            return None
        return calls[0] if isinstance(data, dict) and data.get('success') is not False else None

    def _plan_change(self, call, data, session):
        fields = {name: call['input'][name] for name in ('subject', 'activeForm') if name in call['input']}
        if any(not isinstance(value, str) and not (name == 'activeForm' and value is None)
               for name, value in fields.items()):
            return None
        fields = {name: value[:200] if isinstance(value, str) else None for name, value in fields.items()}
        if call['name'] == 'TaskCreate':
            return self._created_task(data.get('task'), fields, session)
        if call['name'] == 'TaskUpdate':
            plan = {'op': 'update', 'session': session, 'id': data.get('taskId'), **fields}
            change = data.get('statusChange')
            return {**plan, 'status': change['to']} if isinstance(change, dict) and 'to' in change else plan
        return self._listed_tasks(data.get('tasks'), session)

    @staticmethod
    def _created_task(task, fields, session):
        if not isinstance(task, dict) or 'subject' not in fields:
            return None
        return {'op': 'create', 'session': session, 'id': task.get('id'), 'activeForm': None, **fields, 'status': 'pending'}

    @staticmethod
    def _listed_tasks(tasks, session):
        if not isinstance(tasks, list) or any(not isinstance(task, dict) or not isinstance(task.get('subject'), str) for task in tasks):
            return None
        return {'op': 'snapshot', 'session': session, 'tasks': [
            {'id': task.get('id'), 'subject': task['subject'][:200], 'status': task.get('status')} for task in tasks]}

    @staticmethod
    def _valid_plan(plan):
        statuses = ('pending', 'in_progress', 'completed') + (('deleted',) if plan['op'] == 'update' else ())
        for task in plan['tasks'] if plan['op'] == 'snapshot' else [plan]:
            identity = task.get('id')
            if not isinstance(identity, str) or not identity.isascii() or not identity.isdecimal():
                return False
            if 'status' in task and task['status'] not in statuses:
                return False
        return True

    def parse(self, stdout):
        try:
            data = json.loads(stdout)
            events = [data] if isinstance(data, dict) else []
        except json.JSONDecodeError:
            events = list(json_events(stdout))
            data = next((event for event in reversed(events) if event.get('type') == 'result'), None)
        metrics = {}
        for event in events:
            update_claude_metrics(metrics, event)
        if not isinstance(data, dict):
            raise ValueError('Claude의 최종 응답 형식을 확인하지 못했습니다.')
        if data.get('is_error') or data.get('subtype', 'success') != 'success':
            raise CliExecutionError(self.id, stdout)
        result = data.get('result')
        if not isinstance(result, str):
            raise ValueError('Claude 최종 결과가 없습니다.')
        return AgentResult(adapter=self.id, output=result, session_id=data.get('session_id'), usage=data.get('usage'),
                           execution_model=metrics.get('execution_model'), context_usage=metrics.get('context_usage'))


class AntigravityProvider(Provider):
    """Follows the published CLI reference (1.6.7, 2026-12-31); not yet measured against an installed agy."""
    id = 'antigravity'
    name = 'Antigravity'
    command = 'agy'
    aliases = ('agy',)
    subscription_label, cli_label = 'Gemini 구독', 'Antigravity CLI'
    install_command = 'irm https://antigravity.google/cli/install.ps1 | iex'
    capabilities = frozenset({'workspace_temp_delivery'})
    event_key = 'event'

    def install_locations(self):
        local = os.environ.get('LOCALAPPDATA')
        if local:
            yield Path(local) / 'agy' / 'bin' / 'agy.exe'

    async def auth(self, run):
        # Documented exit codes: 0 signed in, 1 signed out. An older CLI without this command may return others.
        status, _, _ = await run('login', '--status')
        return {0: 'ready', 1: 'check_required'}.get(status, 'unknown')

    def arguments(self, run, mode, session, mcp_args):
        # The request goes through stdin: a full context exceeds the Windows command line and would show in process lists.
        args = [run.path, '--input-format', 'stream-json', '--output-format', 'stream-json',
                '--mode', 'plan' if mode == 'read-only' else 'accept-edits']
        for flag, value in (('--conversation', session), ('--model', run.model), ('--effort', run.reasoning_effort)):
            if value:
                args += [flag, value]
        return args

    def prompt(self, text):
        return json.dumps({'event': 'user', 'message': {'content': text}}, ensure_ascii=False) + '\n'

    def is_progress(self, event):
        kind = event['event']
        return kind in ('init', 'step_update', 'result') and isinstance(event.get(kind), dict)

    def metrics(self, run, event):
        if event['event'] != 'init':
            return None
        found = {'session_id': self._conversation(event, 'init'), 'execution_model': self._model(event)}
        return {key: value for key, value in found.items() if value}

    def show(self, run, event, line):
        step = event.get('step_update')
        if event['event'] == 'init':
            run.on_event('status', 'Antigravity, init')
        elif event['event'] == 'step_update' and isinstance(step, dict):
            if step.get('step_type') == 'agent_response' and step.get('text_delta'):
                run.on_event('assistant', str(step['text_delta']))
            elif step.get('step_type') == 'tool' and step.get('tool_name'):
                self._show_tool(run, step)

    @staticmethod
    def _show_tool(run, step):
        """A tool step is reported while it runs and again with its output."""
        name, info = str(step['tool_name']), step.get('tool_info')
        info = info if isinstance(info, dict) else {}
        key = ('tool', step.get('step_index'))
        if key not in run.seen_text:
            run.seen_text[key] = name
            run.on_event('tool', name+' '+json.dumps(info.get('parameters', {}), ensure_ascii=False))
        if info.get('output'):
            run.on_event('output', str(info['output']))
        error = info.get('error')
        if error:
            run.on_event('warning', name+': '+str(error.get('message', '') if isinstance(error, dict) else error))

    @staticmethod
    def _conversation(event, key):
        payload = event.get(key)
        found = event.get('conversation_id') or (payload.get('conversation_id') if isinstance(payload, dict) else None)
        return found if isinstance(found, str) else None

    @staticmethod
    def _model(event):
        return model_name(event['init'].get('model')) if isinstance(event.get('init'), dict) else None

    def parse(self, stdout):
        model, last = None, {}
        for event in json_events(stdout):
            if event.get('event') == 'init':
                model = self._model(event)
            elif event.get('event') == 'result':
                last = event
        data = last.get('result')
        if not isinstance(data, dict):
            raise ValueError('Antigravity의 완료 결과를 확인하지 못했습니다.')
        if data.get('status') != 'SUCCESS':
            raise CliExecutionError(self.id, stdout)
        response = data.get('response')
        if not isinstance(response, str) or not response.strip():
            raise ValueError('Antigravity 최종 결과가 없습니다.')
        usage = data.get('usage')
        return AgentResult(adapter=self.id, output=response, session_id=self._conversation(last, 'result'),
                           usage=usage if isinstance(usage, dict) else None, execution_model=model)


PROVIDERS = {provider.id: provider for provider in (CodexProvider(), ClaudeProvider(), AntigravityProvider())}
