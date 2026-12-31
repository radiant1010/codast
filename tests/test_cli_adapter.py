"""Native CLI processes and their event streams: limits, cleanup, discovery, and what the chat is shown."""
import asyncio
import json
import os
import sys
import time

import pytest

from app.llm import cli
from app.llm.cli import CliAdapter, CliExecutionError, ProcessRunner, probe


def run(tmp_path, script, **kwargs):
    return asyncio.run(ProcessRunner().run([sys.executable, '-X', 'utf8', '-u', '-c', script], str(tmp_path), **kwargs))


# Processes ------------------------------------------------------------------

def test_prompt_reaches_the_process_and_both_outputs_come_back_by_line(tmp_path):
    lines = []
    code, out, err = run(tmp_path, "import sys; text=sys.stdin.read(); print(text); print('끝', end=''); print('경고', file=sys.stderr); sys.exit(3)",
                         prompt='한글 요청', on_line=lambda channel, line: lines.append((channel, line.strip())))
    assert (code, out.split(), err.strip()) == (3, ['한글', '요청', '끝'], '경고')
    assert sorted(lines) == [('stderr', '경고'), ('stdout', '끝'), ('stdout', '한글 요청')]


@pytest.mark.parametrize('script,timeout,error,message', [
    ("import time; time.sleep(30)", .3, TimeoutError, '제한 시간'),
    ("import sys, time; sys.stdout.write('x'*200000); sys.stdout.flush(); time.sleep(30)", 20, ValueError, '한도'),
    ("print('x'*200000)", 20, ValueError, '한도')])
def test_runaway_processes_are_stopped_with_a_reason(tmp_path, monkeypatch, script, timeout, error, message):
    monkeypatch.setattr(ProcessRunner, 'limit', 100000)
    started = time.monotonic()
    with pytest.raises(error, match=message): run(tmp_path, script, timeout=timeout)
    assert time.monotonic()-started < 15


@pytest.mark.parametrize('script', ["import time; print('x'); time.sleep(30)", "print('x')"])
def test_a_failing_line_handler_stops_the_run(tmp_path, script):
    def broken(channel, line): raise RuntimeError('handler')
    with pytest.raises(RuntimeError, match='handler'): run(tmp_path, script, on_line=broken)


def test_a_process_that_never_reads_a_long_prompt_still_finishes(tmp_path):
    assert run(tmp_path, "print('done')", prompt='x'*3000000)[:2] == (0, 'done'+os.linesep)


# What the chat is shown -------------------------------------------------------

def shown(client, *events, channel='stdout'):
    adapter, seen = CliAdapter(client, 'unused'), []
    adapter.on_event = lambda kind, text: seen.append((kind, text))
    for event in events: adapter.stream_line(channel, event if isinstance(event, str) else json.dumps(event, ensure_ascii=False))
    return seen


def test_codex_events_show_commands_output_files_and_warnings():
    command = {'id': '1', 'type': 'command_execution', 'command': 'pytest'}
    failed = {'type': 'turn.failed', 'error': {'message': 'x'}}
    assert shown('codex', {'type': 'turn.started'}, {'type': 'item.started', 'item': command},
                 {'type': 'item.updated', 'item': {**command, 'aggregated_output': '1 '}},
                 {'type': 'item.completed', 'item': {**command, 'aggregated_output': '1 passed', 'exit_code': 0}},
                 {'type': 'item.completed', 'item': {'type': 'file_change', 'changes': [{'path': 'a.py'}]}},
                 {'type': 'item.started', 'item': {'type': 'web_search', 'query': '문서'}}, failed) == [
        ('status', 'turn.started'), ('tool', 'pytest'), ('output', '1 '), ('output', 'passed'), ('status', '명령 종료, 코드 0'),
        ('file', '[{"path": "a.py"}]'), ('tool', '{"type": "web_search", "query": "문서"}'), ('warning', json.dumps(failed))]


def test_claude_events_show_text_tools_and_results():
    def message(kind, *blocks): return {'type': kind, 'message': {'content': list(blocks)}}
    assert shown('claude', {'type': 'system', 'subtype': 'init'},
                 {'type': 'stream_event', 'event': {'delta': {'type': 'text_delta', 'text': '안녕'}}}, {'type': 'stream_event', 'event': {}},
                 message('assistant', {'type': 'text', 'text': '중복'}, {'type': 'tool_use', 'name': 'Read', 'input': {'file': 'a.py'}}),
                 message('user', 'plain', {'type': 'tool_result', 'content': '결과'})) == [
        ('status', 'Claude, init'), ('assistant', '안녕'), ('tool', 'Read {"file": "a.py"}'), ('output', '결과')]


def test_heartbeats_and_malformed_lines_show_nothing():
    noise = ['not json', '[]', {'no': 'type'}, {'type': 'ping'}, {'type': 'system', 'subtype': 'keepalive'}]
    assert shown('claude', *noise) == [] and shown('codex', *noise, {'type': 'item.completed', 'item': 'text'}) == []
    assert shown('claude', ' ', '진단', channel='stderr') == [('warning', '진단')]


def test_codex_session_id_is_reported_while_running():
    adapter, metrics, progress = CliAdapter('codex', 'unused'), [], []
    adapter.on_event, adapter.on_metrics, adapter.on_progress = lambda *args: None, metrics.append, lambda: progress.append(1)
    adapter.stream_line('stdout', '{"type": "thread.started", "thread_id": "saved"}')
    adapter.stream_line('stdout', '{"type": "unknown"}')
    assert metrics == [{'session_id': 'saved'}] and progress == [1]


def test_progress_counts_only_real_model_activity():
    codex, claude = CliAdapter('codex', 'unused'), CliAdapter('claude', 'unused')
    assert codex.is_progress_event({'type': 'item.updated', 'item': {}}) and not codex.is_progress_event({'type': 'item.updated', 'item': None})
    assert claude.is_progress_event({'type': 'stream_event', 'event': {'type': 'message_start'}})
    assert claude.is_progress_event({'type': 'system', 'subtype': 'compact_boundary'})
    assert not any(claude.is_progress_event(event) for event in (
        {'type': 'stream_event', 'event': {'type': 'other'}}, {'type': 'stream_event', 'event': 'text'}, {'type': 'system', 'subtype': 'status'}))


S = {'session_id': 's'}


@pytest.mark.parametrize('name,data,answer', [
    ('TaskCreate', {'subject': 7}, {'task': {'id': '1'}}), ('TaskCreate', {}, {'task': {'id': '1'}}), ('TaskCreate', {'subject': '분석'}, {'task': 'x'}),
    ('TaskCreate', {'subject': '분석'}, {'task': {'id': 'one'}}), ('TaskUpdate', {}, {'taskId': '1', 'statusChange': {'to': 'unknown'}}),
    ('TaskList', {}, {'tasks': 'x'}), ('TaskList', {}, {'tasks': [{'id': '1'}]}), ('TaskList', {}, {'tasks': [{'id': '1', 'subject': '분석', 'status': 'deleted'}]})])
def test_malformed_task_results_make_no_plan(name, data, answer):
    adapter = CliAdapter('claude', 'unused')
    call = {'type': 'assistant', **S, 'message': {'content': [{'type': 'tool_use', 'id': 't', 'name': name, 'input': data}]}}
    result = {'type': 'user', **S, 'tool_use_result': answer, 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 't'}]}}
    assert adapter.plan_event(call) is None and adapter.plan_event(result) is None


def test_task_events_need_a_session_and_message_blocks():
    adapter = CliAdapter('claude', 'unused')
    for event in ({'type': 'user', 'message': {}}, {'type': 'user', **S}, {'type': 'user', **S, 'message': {'content': 'text'}}):
        assert adapter.plan_event(event) is None


# Final answers ----------------------------------------------------------------

@pytest.mark.parametrize('client,stdout,error', [
    ('claude', 'not json', '최종 응답'), ('claude', '{"type": "result", "result": 3}', '최종 결과'),
    ('codex', '{"type": "item.completed", "item": {"type": "agent_message", "text": 3}}', '응답 텍스트'), ('codex', 'not json\n[]', '완료 결과')])
def test_incomplete_answers_are_refused(client, stdout, error):
    with pytest.raises(ValueError, match=error): CliAdapter(client, 'unused').parse(stdout)


def test_final_answer_is_the_last_codex_message_and_the_claude_result():
    lines = [{'type': 'thread.started', 'thread_id': 's'}, *({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}} for text in ('중간', '마지막')),
             {'type': 'turn.completed', 'usage': {'input_tokens': 1}}]
    codex = CliAdapter('codex', 'unused').parse('\n'.join(map(json.dumps, lines)))
    assert (codex.output, codex.final_output, codex.session_id) == ('중간\n\n마지막', '마지막', 's')
    claude = CliAdapter('claude', 'unused').parse('noise\n{"type": "system"}\n{"type": "result", "result": "답", "session_id": "c"}')
    assert (claude.output, claude.session_id) == ('답', 'c')


@pytest.mark.parametrize('detail,expected', [('Unauthorized', '인증'), ('quota exceeded', '한도'), ('Connection reset', '연결하지'), ('other', '완료하지')])
def test_failures_are_explained_without_the_raw_message(detail, expected):
    error = CliExecutionError('claude', detail)
    assert expected in str(error) and detail not in str(error) and error.detail == detail


def test_selected_originals_are_the_only_extra_files_claude_may_read():
    adapter = CliAdapter('claude', 'claude.exe')
    adapter.original_paths = ['C:/자료/a[1].pdf' if os.name == 'nt' else '/자료/a[1].pdf']
    rule = 'Read('+('//c' if os.name == 'nt' else '/')+'/자료/a\\[1\\].pdf)' if os.name == 'nt' else 'Read(//자료/a\\[1\\].pdf)'
    for extra in (None, ['--mcp-config', '{}', '--allowedTools', 'mcp__x']):
        args = adapter.arguments('read-only', None, extra)
        assert args[args.index('--allowedTools')+1] == rule and args.count('--allowedTools') == 1


# Installed clients --------------------------------------------------------------

def test_only_known_clients_and_native_programs_are_run(tmp_path):
    with pytest.raises(ValueError, match='클라이언트'): cli.executable('other')
    wrapper = tmp_path/'codex.cmd'; wrapper.touch()
    if os.name == 'nt':
        with pytest.raises(ValueError, match='셸 래퍼'): cli.executable('codex', str(wrapper))


@pytest.mark.parametrize('failure', [(1, '', 'private'), OSError('private')])
def test_probe_reports_a_broken_cli_without_its_output(monkeypatch, failure):
    async def answer(self, argv, cwd, **kwargs):
        if isinstance(failure, Exception): raise failure
        return failure
    monkeypatch.setattr(ProcessRunner, 'run', answer)
    monkeypatch.setattr(cli, 'executable', lambda *args: sys.executable)
    result = asyncio.run(probe('codex'))
    assert result['state'] == 'error' and result['next_action'] == 'check_cli' and 'private' not in json.dumps(result)


@pytest.mark.parametrize('client,answers,auth,action', [
    ('codex', (0, ''), 'ready', None), ('codex', (1, ''), 'check_required', 'login'), ('claude', (0, 'not json'), 'unknown', 'check_auth')])
def test_probe_tells_installed_apart_from_logged_in(monkeypatch, client, answers, auth, action):
    async def answer(self, argv, cwd, **kwargs): return (0, 'cli 1.2.3', '') if '--version' in argv else (*answers, '')
    monkeypatch.setattr(ProcessRunner, 'run', answer)
    monkeypatch.setattr(cli, 'executable', lambda *args: sys.executable)
    result = asyncio.run(probe(client))
    assert (result['state'], result['version'], result['auth'], result['next_action']) == ('installed', 'cli 1.2.3', auth, action)


def test_probe_reports_a_missing_cli(tmp_path):
    result = asyncio.run(probe('codex', str(tmp_path/'codex.exe')))
    assert result['state'] == 'missing' and '찾지 못했습니다' in result['detail']


@pytest.mark.parametrize('option,message', [({'model': 'sonnet-new'}, '이상이 필요'), ({'model': 'small', 'reasoning_effort': 'max'}, '추론 강도'),
                                            ({'ultracode': True, 'model': 'small'}, 'Extra high')])
def test_claude_choices_are_checked_before_a_run_starts(monkeypatch, option, message):
    models = [{'model': 'sonnet-new', 'available': False, 'minimumVersion': '9.9.9', 'supportedReasoningEfforts': []},
              {'model': 'small', 'available': True, 'minimumVersion': '1.0.0', 'supportedReasoningEfforts': [{'reasoningEffort': 'low'}]}]
    monkeypatch.setattr(cli, 'claude_options', lambda path: {'models': models, 'ultracode': True})
    class Never:
        async def run(self, *args, **kwargs): raise AssertionError('started')
    adapter = CliAdapter('claude', 'claude.exe', Never())
    for name, value in option.items(): setattr(adapter, name, value)
    with pytest.raises(ValueError, match=message): asyncio.run(adapter.execute('', '.', 'read-only'))
