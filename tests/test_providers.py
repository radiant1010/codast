"""One registry says how each subscription CLI is found, started, read and logged in."""
import asyncio
import json
import os
from pathlib import Path
import sys

import pytest

from app.llm import cli
from app.llm.cli import CliAdapter, ProcessRunner, probe
from app.llm.providers import CLI_CLIENTS, PROVIDERS


def test_registry_is_the_only_list_of_clients():
    assert CLI_CLIENTS == ('codex', 'claude', 'antigravity') == tuple(PROVIDERS)
    for client, provider in PROVIDERS.items():
        assert provider.id == client
        assert all((provider.name, provider.subscription_label, provider.cli_label, provider.install_command))
    assert len({name for provider in PROVIDERS.values() for name in (provider.id, *provider.aliases)}) == 4


def test_antigravity_lacks_what_only_the_other_clients_support():
    shared = {'native_threads', 'mcp_injection'}
    assert shared <= PROVIDERS['codex'].capabilities and shared <= PROVIDERS['claude'].capabilities
    assert PROVIDERS['antigravity'].capabilities == {'workspace_temp_delivery'}
    assert 'workspace_temp_delivery' in PROVIDERS['codex'].capabilities
    assert 'workspace_temp_delivery' not in PROVIDERS['claude'].capabilities


@pytest.mark.parametrize('client,arguments', [
    ('codex', ['login']), ('claude', ['auth', 'login']), ('antigravity', ['login'])])
def test_login_command_is_the_native_one(client, arguments):
    assert PROVIDERS[client].login_argv('native.exe') == ['native.exe', *arguments]


# Claude stabilisation -----------------------------------------------------------

@pytest.mark.parametrize('persist,session,expected', [(True, None, False), (True, 'saved', False), (False, None, True)])
def test_only_disposable_claude_runs_skip_their_native_session(persist, session, expected):
    adapter = CliAdapter('claude', 'claude.exe')
    adapter.persist_session = persist
    args = adapter.arguments('read-only', session)
    assert ('--no-session-persistence' in args) is expected
    assert ('--resume' in args) is bool(session)


@pytest.mark.parametrize('client', ['codex', 'antigravity'])
def test_disposable_runs_leave_other_clients_unchanged(client):
    kept, disposable = CliAdapter(client, 'cli.exe'), CliAdapter(client, 'cli.exe')
    disposable.persist_session = False
    assert kept.arguments('read-only') == disposable.arguments('read-only')


# The real probe; tests/conftest.py replaces the module attribute before each test.
REAL_TOOL_PROBE = cli.claude_builtin_tools

FAKE_CLAUDE = r'''
import json, os, sys
with open(os.environ['CODAST_FAKE_LOG'], 'a', encoding='utf-8') as log: log.write(json.dumps(sys.argv[1:]) + '\n')
mode = os.environ['CODAST_FAKE_MODE']
if mode == 'broken' or (mode == 'old' and '--strict-mcp-config' in sys.argv):
    print("error: unknown option '--strict-mcp-config'", file=sys.stderr)
    sys.exit(1)
sys.stdin.read()
print(json.dumps({'type': 'system', 'subtype': 'init', 'tools': ['Read', 'Bash', 'mcp__own__tool']}), flush=True)
'''


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    script, log = tmp_path/'claude.py', tmp_path/'calls.log'
    script.write_text(FAKE_CLAUDE, encoding='utf-8')
    monkeypatch.setenv('CODAST_FAKE_LOG', str(log))
    monkeypatch.setattr(cli, 'CLAUDE_TOOLS_CACHE', {})
    monkeypatch.setattr(cli, 'claude_version', lambda path: '2.1.300')
    popen = cli.subprocess.Popen
    def start(argv, **kwargs):
        process = popen([sys.executable, str(script), *argv[1:]], **kwargs)
        if os.environ['CODAST_FAKE_MODE'] != 'current' and '--strict-mcp-config' in argv:
            process.wait(10)  # A CLI that refuses a flag is often gone before it is sent anything.
        return process
    monkeypatch.setattr(cli.subprocess, 'Popen', start)
    def probe_tools(mode):
        monkeypatch.setenv('CODAST_FAKE_MODE', mode)
        tools = REAL_TOOL_PROBE('claude.exe')
        return tools, [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()]
    return probe_tools


def test_tool_probe_ignores_personal_mcp_servers(fake_claude):
    tools, calls = fake_claude('current')
    assert tools == ['Read', 'Bash'] and len(calls) == 1
    assert '--strict-mcp-config' in calls[0]
    assert json.loads(calls[0][calls[0].index('--mcp-config') + 1]) == {'mcpServers': {}}


def test_tool_probe_retries_once_without_flags_an_old_cli_rejects(fake_claude):
    tools, calls = fake_claude('old')
    assert tools == ['Read', 'Bash'] and len(calls) == 2
    assert '--strict-mcp-config' in calls[0]
    assert '--strict-mcp-config' not in calls[1] and '--mcp-config' not in calls[1]
    assert '--no-session-persistence' in calls[1]


def test_tool_probe_gives_up_after_one_retry(fake_claude):
    tools, calls = fake_claude('broken')
    assert tools is None and len(calls) == 2


# Antigravity: found, probed and read --------------------------------------------

def test_a_missing_antigravity_is_reported_with_its_installer(monkeypatch):
    monkeypatch.setattr(cli, 'discovery_candidates', lambda client: iter(()))
    row = asyncio.run(probe('antigravity'))
    assert (row['client'], row['state'], row['path']) == ('antigravity', 'missing', '')
    assert row['install_command'] == 'irm https://antigravity.google/cli/install.ps1 | iex'
    assert 'Antigravity' in row['detail']


@pytest.mark.skipif(os.name != 'nt', reason='Windows default install locations')
def test_antigravity_is_found_in_its_windows_install_folder(tmp_path, monkeypatch):
    installed = tmp_path/'agy'/'bin'/'agy.exe'; installed.parent.mkdir(parents=True); installed.touch()
    searched = []
    monkeypatch.setattr('app.llm.cli.shutil.which', searched.append)
    monkeypatch.setattr(Path, 'home', lambda: tmp_path/'home')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    assert cli.executable('antigravity') == str(installed.resolve())
    assert searched == ['agy']
    wrapper = tmp_path/'agy.cmd'; wrapper.touch()
    with pytest.raises(ValueError, match='셸 래퍼'): cli.executable('antigravity', str(wrapper))


@pytest.mark.parametrize('status,auth,action', [(0, 'ready', None), (1, 'check_required', 'login'), (2, 'unknown', 'check_auth')])
def test_antigravity_login_status_comes_from_its_exit_code(monkeypatch, status, auth, action):
    calls = []
    async def answer(self, argv, cwd, **kwargs):
        calls.append(argv[1:])
        return (0, 'agy 1.6.7', '') if '--version' in argv else (status, 'private@example.com', '')
    monkeypatch.setattr(ProcessRunner, 'run', answer)
    monkeypatch.setattr(cli, 'executable', lambda *args: sys.executable)
    row = asyncio.run(probe('antigravity'))
    assert (row['state'], row['version'], row['auth'], row['next_action']) == ('installed', 'agy 1.6.7', auth, action)
    assert calls == [['--version'], ['login', '--status']] and 'private' not in json.dumps(row)


@pytest.mark.parametrize('mode,native', [('read-only', 'plan'), ('workspace-write', 'accept-edits')])
def test_antigravity_arguments_pin_the_permission_and_keep_the_request_off_the_command_line(mode, native):
    adapter = CliAdapter('antigravity', 'agy.exe')
    args = adapter.arguments(mode)
    assert args[args.index('--mode') + 1] == native
    assert args[args.index('--input-format') + 1] == args[args.index('--output-format') + 1] == 'stream-json'
    assert not {'-p', '--conversation', '--model', '--effort', '--dangerously-skip-permissions'} & set(args)
    adapter.model, adapter.reasoning_effort = 'gemini-test', 'high'
    args = adapter.arguments(mode, 'saved-conversation')
    assert args[args.index('--conversation') + 1] == 'saved-conversation'
    assert args[args.index('--model') + 1] == 'gemini-test' and args[args.index('--effort') + 1] == 'high'


def step(index, kind, state='DONE', **values):
    return {'event': 'step_update', 'step_update': {'conversation_id': 'c', 'step_index': index, 'state': state, 'step_type': kind, **values}}


def test_antigravity_events_show_text_tools_and_results():
    adapter, seen, metrics, progress = CliAdapter('antigravity', 'agy.exe'), [], [], []
    adapter.on_event = lambda kind, text: seen.append((kind, text))
    adapter.on_metrics, adapter.on_progress = metrics.append, lambda: progress.append(1)
    command = {'tool_name': 'run_command', 'tool_info': {'name': 'run_command', 'parameters': {'command': 'dir'}}}
    for event in (
            {'event': 'init', 'conversation_id': 'c', 'init': {'cwd': '.', 'tools': [], 'model': 'gemini-test'}},
            step(0, 'user_input'),
            step(1, 'agent_response', 'ACTIVE', text_delta='안'), step(1, 'agent_response', text_delta='녕'),
            step(2, 'tool', 'ACTIVE', **command),
            step(2, 'tool', tool_name='run_command', tool_info={**command['tool_info'], 'output': 'a.py'}),
            step(3, 'tool', tool_name='read_file', tool_info={'name': 'read_file', 'parameters': {}, 'error': {'type': 'denied', 'message': '권한 없음'}}),
            {'event': 'unknown'}, {'event': 'step_update', 'step_update': 'broken'}, {'type': 'other'}):
        adapter.stream_line('stdout', json.dumps(event, ensure_ascii=False))
    adapter.stream_line('stderr', '승인이 필요한 도구를 건너뛰었습니다.')
    assert seen == [('status', 'Antigravity, init'), ('assistant', '안'), ('assistant', '녕'),
                    ('tool', 'run_command {"command": "dir"}'), ('output', 'a.py'),
                    ('tool', 'read_file {}'), ('warning', 'read_file: 권한 없음'), ('warning', '승인이 필요한 도구를 건너뛰었습니다.')]
    assert metrics == [{'session_id': 'c', 'execution_model': 'gemini-test'}]
    assert len(progress) == 7


def finished(**values):
    return json.dumps({'event': 'result', 'result': {'conversation_id': 'c', 'status': 'SUCCESS', 'response': '답', 'usage': {'total_tokens': 3}, **values}})


def test_antigravity_answer_keeps_its_conversation_model_and_usage():
    init = json.dumps({'event': 'init', 'conversation_id': 'c', 'init': {'model': 'gemini-test'}})
    result = CliAdapter('antigravity', 'agy.exe').parse('\n'.join(['noise', '[]', init, finished()]))
    assert (result.adapter, result.output, result.session_id, result.execution_model) == ('antigravity', '답', 'c', 'gemini-test')
    assert result.usage == {'total_tokens': 3}


@pytest.mark.parametrize('stdout', ['', 'not json', finished(response=None), finished(response=' '), '{"event": "result", "result": 3}'])
def test_antigravity_answers_without_text_are_refused(stdout):
    with pytest.raises(ValueError, match='Antigravity'): CliAdapter('antigravity', 'agy.exe').parse(stdout)


@pytest.mark.parametrize('status', ['ERROR', 'CANCELED', 'INTERRUPTED', None])
def test_antigravity_answers_that_did_not_succeed_are_failures(status):
    with pytest.raises(cli.CliExecutionError, match='^Antigravity: .*한도') as error:
        CliAdapter('antigravity', 'agy.exe').parse(finished(status=status, error='quota exceeded'))
    assert 'quota exceeded' in error.value.detail
