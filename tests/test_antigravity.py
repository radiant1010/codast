"""Antigravity runs end to end against a stand-in agy process that follows its published protocol."""
import json
from pathlib import Path
import sqlite3
import sys
import time

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.core.commands import parse_command
from app.core.storage import Storage
from app.llm.cli import ProcessRunner
from app.main import create_app
from app.models.schemas import Command, OnboardingSelection
from tests.test_protected_assets import docx, linked, scripted, scripted_ocr  # noqa: F401

FAKE_AGY = r'''
import json, os, re, sys, time
from pathlib import Path
def emit(event, **values): print(json.dumps({'event': event, **values}, ensure_ascii=False), flush=True)
sys.stdin.reconfigure(encoding='utf-8'); sys.stdout.reconfigure(encoding='utf-8')
mode, request = os.environ['FAKE_AGY_MODE'], json.loads(sys.stdin.read())
text = request['message']['content']
copies = sorted(str(path) for path in Path('.codast-attachments').glob('*/*'))
with open(os.environ['FAKE_AGY_LOG'], 'a', encoding='utf-8') as log:
    log.write(json.dumps({'argv': sys.argv[1:], 'event': request['event'], 'text': text, 'copies': copies}) + '\n')
if mode == 'signed-out':
    print('Error: authentication required. Run agy login.', file=sys.stderr); sys.exit(1)
emit('init', conversation_id='conversation-1', init={'cwd': os.getcwd(), 'tools': [], 'permission_mode': 'plan', 'model': 'gemini-test'})
if mode == 'hang': time.sleep(60)
def step(index, kind, state='DONE', **values):
    emit('step_update', step_update={'conversation_id': 'conversation-1', 'step_index': index, 'state': state, 'step_type': kind, **values})
step(0, 'tool', tool_name='list_dir', tool_info={'name': 'list_dir', 'parameters': {'path': '.'}, 'output': 'README.md'})
step(1, 'agent_response', 'ACTIVE', text_delta='확인'); step(1, 'agent_response', text_delta='했습니다.')
status = 'ERROR' if mode == 'error' else 'SUCCESS'
emit('result', result={'conversation_id': 'conversation-1', 'status': status, 'response': '확인했습니다.',
                       'error': 'model unavailable' if mode == 'error' else None, 'usage': {'input_tokens': 11, 'output_tokens': 4, 'total_tokens': 15}})
'''
BASE = '/api/projects/one'


@pytest.fixture
def agy(tmp_path, monkeypatch, request):
    """The app with one project whose Antigravity runs start the stand-in; `calls()` is what it received."""
    script, log = tmp_path/'agy.py', tmp_path/'agy.log'
    script.write_text(FAKE_AGY, encoding='utf-8')
    monkeypatch.setenv('FAKE_AGY_LOG', str(log))
    monkeypatch.setenv('FAKE_AGY_MODE', 'normal')
    monkeypatch.setattr('app.core.orchestrator.executable', lambda *args: 'agy.exe')
    monkeypatch.setattr('app.core.toolchain.Toolchain.configuration', lambda *args: pytest.fail('Antigravity takes no injected MCP servers'))
    native = ProcessRunner.run
    monkeypatch.setattr(ProcessRunner, 'run', lambda self, argv, *args, **options: native(self, [sys.executable, str(script), *argv[1:]], *args, **options))
    app = create_app(tmp_path/'ws')
    with TestClient(app) as client:
        client.post('/api/projects', json={'name': 'one'})
        client.calls = lambda: [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()]
        client.set_mode = lambda mode: monkeypatch.setenv('FAKE_AGY_MODE', mode)
        client.harness = app.state.harness
        yield client


def send(client, text='/agy 확인해 줘', **options):
    reply = client.post(BASE+'/chat', json={'text': text, 'task': '작업', 'action': 'run', **options})
    assert reply.status_code == 200, reply.text
    return reply.json()['run_id']


def wait(client, run_id, done=lambda run: run['status'] != 'running'):
    for _ in range(600):
        run = client.get(BASE+'/runs/'+run_id).json()
        if done(run):
            return run
        time.sleep(.02)
    raise AssertionError('the run did not finish: '+json.dumps(run, ensure_ascii=False))


def test_commands_name_antigravity_by_either_word():
    assert parse_command('/agy 요청') == parse_command(' /antigravity\n요청 ') == ('antigravity', '요청')
    with pytest.raises(ValueError, match='/antigravity'): parse_command('/gemini 요청')
    with pytest.raises(ValueError, match='/agy 뒤에'): parse_command('/agy')


def test_settings_accept_antigravity_with_its_own_efforts():
    assert OnboardingSelection(client='antigravity').client == 'antigravity'
    assert Command(text='요청', client='antigravity', reasoning_effort='max').reasoning_effort == 'max'
    for options in ({'reasoning_effort': 'ultra'}, {'reasoning_effort': 'none'}, {'ultracode': False}):
        with pytest.raises(ValidationError): Command(text='요청', client='antigravity', **options)


@pytest.mark.parametrize('mode,native', [('read-only', 'plan'), ('workspace-write', 'accept-edits')])
def test_a_chat_streams_the_answer_and_continues_its_conversation(agy, mode, native):
    run = wait(agy, send(agy, mode=mode))
    assert (run['status'], run['adapter'], run['output']) == ('completed', 'antigravity', '확인했습니다.')
    metadata = run['metadata']
    assert (metadata['session_id'], metadata['execution_model'], metadata['usage']['total_tokens']) == ('conversation-1', 'gemini-test', 15)
    assert metadata['last_progress_at']
    events = [(row['kind'], row['text']) for row in agy.harness.storage.events('one', run['id'])]
    assert events[1:-1] == [('status', 'Antigravity, init'), ('tool', 'list_dir {"path": "."}'), ('output', 'README.md'),
                            ('assistant', '확인'), ('assistant', '했습니다.')]
    wait(agy, send(agy, '/antigravity 이어서', mode=mode))
    first, second = agy.calls()
    assert first['argv'][first['argv'].index('--mode')+1] == native and '--conversation' not in first['argv']
    assert second['argv'][second['argv'].index('--conversation')+1] == 'conversation-1'
    assert first['event'] == 'user' and '확인해 줘' in first['text'] and 'codast-question' in first['text']
    assert '확인해 줘' not in ' '.join(first['argv']) and 'mcp' not in ' '.join(first['argv'])


@pytest.mark.parametrize('mode,message', [('signed-out', 'Antigravity: 인증에 실패'), ('error', 'Antigravity: 실행을 완료하지 못했습니다')])
def test_a_failed_run_says_why_and_forgets_its_conversation(agy, mode, message):
    agy.set_mode(mode)
    run = wait(agy, send(agy))
    assert run['status'] == 'failed' and run['error'].startswith(message)
    assert ('authentication required' if mode == 'signed-out' else 'model unavailable') in run['metadata']['error_detail']
    agy.set_mode('normal')
    wait(agy, send(agy))
    assert '--conversation' not in agy.calls()[1]['argv']


def attachments(client, scripted_ocr):
    materials = client.harness.materials
    original = materials.import_file('one', 'sample.txt', b'hello', mode='original')
    masked = materials.import_file('one', 'x.docx', docx(scripted(['하나'])))
    return materials, [original['id'], masked['id']]


@pytest.mark.parametrize('ending', ['normal', 'error', 'cancelled', 'timeout'])
def test_attachments_are_lent_to_the_run_and_taken_back(agy, scripted_ocr, ending):  # noqa: F811
    materials, selected = attachments(agy, scripted_ocr)
    agy.set_mode({'cancelled': 'hang', 'timeout': 'hang'}.get(ending, ending))
    if ending == 'timeout':
        settings = agy.get(BASE+'/settings').json()
        assert agy.put(BASE+'/settings', json={**settings, 'timeout_seconds': 1}).status_code == 200
    run_id = send(agy, material_ids=selected)
    if ending == 'cancelled':
        wait(agy, run_id, lambda run: run['metadata'].get('session_id'))
        assert agy.post(BASE+'/runs/'+run_id+'/cancel').status_code == 200
    run = wait(agy, run_id)
    assert run['status'] == {'normal': 'completed', 'cancelled': 'interrupted'}.get(ending, 'failed')
    call, = agy.calls()
    assert {Path(path).suffix for path in call['copies']} == {'.txt', '.png'}
    context = json.loads(call['text'][call['text'].index('{"task"'):])
    lent = [Path(json.loads(context['files'][0]['content'])['path']), *linked(context['files'][1]['content'])]
    root = agy.harness.projects.select('one')/'.codast-attachments'
    assert len(lent) == 2 and all(path.parent.parent == root and not path.exists() for path in lent)
    assert not [path for path in root.glob('*') if path.is_dir()]
    assert materials.original('one', selected[0])[0].read_bytes() == b'hello'


def test_features_antigravity_lacks_are_refused_and_the_rest_accept_it(agy, monkeypatch):
    for path in ('/native-threads/antigravity', '/native-threads/antigravity/id'):
        assert agy.get(BASE+path).status_code == 400
    monkeypatch.setattr('app.llm.cli.discovery_candidates', lambda client: iter(()))
    rows = {row['client']: row for row in agy.get('/api/clients').json()['clients']}
    assert list(rows) == ['codex', 'claude', 'antigravity']
    assert rows['antigravity']['state'] == 'missing' and rows['antigravity']['install_command'].endswith('antigravity.google/cli/install.ps1 | iex')
    assert agy.put('/api/clients/antigravity', json={'path': ''}).json() == {'client': 'antigravity', 'path': ''}
    agy.app.state.client_login.start = lambda client, path: {'state': 'checking', 'client': client}
    assert agy.post('/api/clients/antigravity/login').json()['client'] == 'antigravity'
    assert agy.put('/api/onboarding', json={'client': 'antigravity'}).json()['client'] == 'antigravity'


def test_workflow_steps_may_choose_antigravity():
    from app.api.workflows import Change, Step
    assert Step(title='검토', instruction='검토', client='antigravity').client == 'antigravity'
    assert Change(connection_id='a'*32, expected_revision=1, action='run', client='antigravity').client == 'antigravity'


@pytest.mark.parametrize('row', [('completed', 'one', 'claude', 'complete'), ('in_progress', None, None, 'client'), None])
def test_an_existing_connection_choice_survives_the_wider_client_list(tmp_path, row):
    path = tmp_path/'db.sqlite3'
    storage = Storage(path)
    storage.save_client_path('claude', 'kept')
    with storage.connect() as db:
        db.executescript("""DROP TABLE onboarding_state;
            CREATE TABLE onboarding_state (id INTEGER PRIMARY KEY CHECK(id=1),
                status TEXT NOT NULL CHECK(status IN ('in_progress','deferred','completed')), project TEXT,
                client TEXT CHECK(client IN ('codex','claude')),
                step TEXT NOT NULL CHECK(step IN ('project','client','authentication','complete')), updated_at TEXT NOT NULL);
            PRAGMA user_version=14;""")
        if row:
            db.execute('INSERT INTO onboarding_state VALUES (1,?,?,?,?,?)', (*row, '2026-12-31T00:00:00+00:00'))
    migrated = Storage(path)
    if row:
        status, project, client, step = row
        assert migrated.onboarding() == {'status': status, 'project': project, 'client': client, 'step': step, 'updated_at': '2026-12-31T00:00:00+00:00'}
    else:
        assert migrated.onboarding()['status'] == 'pending'
    assert migrated.client_path('claude') == 'kept'
    assert migrated.save_onboarding('in_progress', 'one', 'antigravity', 'authentication')['client'] == 'antigravity'
    with pytest.raises(sqlite3.IntegrityError): migrated.save_onboarding('in_progress', 'one', 'other', 'client')
    with Storage(path).connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 15
        assert [name for name, in db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'onboarding%'")] == ['onboarding_state']


def test_antigravity_options_parses_cli_models_and_handles_failures(agy, monkeypatch):
    import subprocess
    from app.llm.antigravity_options import antigravity_options, parse_models

    sample = 'gemini-4-neon-high\tGemini Neon (High)\nignored-line\ngemini-4-neon-high\tDuplicate\nclaude-opus\t\n'
    parsed = parse_models(sample)
    assert [(row['model'], row['displayName'], row['available']) for row in parsed] == [
        ('gemini-4-neon-high', 'Gemini Neon (High)', True),
        ('claude-opus', 'claude-opus', True),
    ]
    assert [row['reasoningEffort'] for row in parsed[0]['supportedReasoningEfforts']] == ['low', 'medium', 'high', 'xhigh', 'max']

    calls = []
    def fake_agy(*args, **kwargs):
        calls.append(args[0])
        return subprocess.CompletedProcess(args[0], 0, 'gemini-4-neon-high\tGemini Neon (High)\n', '')
    monkeypatch.setattr('app.llm.antigravity_options.subprocess.run', fake_agy)
    monkeypatch.setattr('app.api.routes.executable', lambda *args: 'agy.exe')
    response = agy.get('/api/clients/antigravity/options')
    assert response.status_code == 200
    assert response.json()['state'] == 'available'
    assert response.json()['models'][0]['model'] == 'gemini-4-neon-high'
    assert agy.get('/api/clients/antigravity/options').status_code == 200
    assert len(calls) == 1
    assert agy.put('/api/clients/antigravity', json={'path': ''}).status_code == 200
    assert agy.get('/api/clients/antigravity/options').status_code == 200
    assert len(calls) == 2

    monkeypatch.setattr('app.llm.antigravity_options.subprocess.run', lambda *args, **kwargs:
        subprocess.CompletedProcess(args[0], 1, '', 'Error: authentication required. Run agy login.'))
    assert antigravity_options('agy.exe') == {'state': 'unavailable', 'plan_type': 'unauthenticated', 'models': []}

    monkeypatch.setattr('app.llm.antigravity_options.subprocess.run', lambda *args, **kwargs:
        subprocess.CompletedProcess(args[0], 1, '', 'unknown failure'))
    assert antigravity_options('agy.exe') == {'state': 'unavailable', 'models': []}

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 10)
    monkeypatch.setattr('app.llm.antigravity_options.subprocess.run', boom)
    assert antigravity_options('agy.exe') == {'state': 'unavailable', 'models': []}
