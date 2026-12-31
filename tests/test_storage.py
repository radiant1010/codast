import asyncio
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.core.storage import ExistingRun, Storage
from app.models.schemas import Command


def test_restart_restores_settings_and_history(tmp_path):
    root = tmp_path / 'workspaces'
    with TestClient(create_app(root)) as client:
        client.post('/api/projects', json={'name': 'one'})
        client.post('/api/projects', json={'name': 'two'})
        client.put('/api/projects/one/file', json={'path': 'source/a.py', 'content': 'print(1)'})
        settings = {'cwd': 'source', 'context_paths': ['source/a.py'], 'client': 'mock', 'mode': 'read-only', 'model': 'test-model', 'reasoning_effort': None, 'ultracode': None}
        assert client.put('/api/projects/one/settings', json=settings).status_code == 200
        result = client.post('/api/projects/one/commands', json={'text': "it's a task; DROP TABLE runs;", **settings})
        assert result.status_code == 200
        run_id = result.json()['run_id']
    with TestClient(create_app(root)) as client:
        assert client.get('/api/projects/one/settings').json() == {**settings, 'timeout_seconds': 600}
        assert client.get('/api/projects/two/settings').json() == {'cwd': '.', 'context_paths': [], 'client': 'mock', 'mode': 'read-only', 'model': None, 'reasoning_effort': None, 'ultracode': None, 'timeout_seconds': 600}
        records = client.get('/api/projects/one/runs').json()['runs']
        assert len(records) == 1
        assert records[0]['id'] == run_id
        assert records[0]['status'] == 'completed'
        assert records[0]['finished_at']
        assert records[0]['command']['text'] == "it's a task; DROP TABLE runs;"
        assert records[0]['output'] == result.json()['output']
        assert client.get('/api/projects/two/runs').json() == {'runs': []}
        assert client.get('/api/projects').json()['projects'] == ['one', 'two']
        assert client.get('/api/projects/missing/runs').status_code == 404
        assert client.get('/api/projects/one/runs?limit=101').status_code == 422
        assert client.get('/api/projects/one/runs?offset=-1').status_code == 422


def test_failure_and_cancellation_are_recorded(tmp_path):
    class BrokenAgent:
        async def run(self, context):
            raise ValueError('adapter failed')

    app = create_app(tmp_path / 'workspaces', BrokenAgent())
    with TestClient(app) as client:
        client.post('/api/projects', json={'name': 'sample'})
        assert client.post('/api/projects/sample/commands', json={'text': 'run'}).status_code == 400
        run = client.get('/api/projects/sample/runs').json()['runs'][0]
        assert run['status'] == 'failed'
        assert run['error'] == 'adapter failed'

    class CancelledAgent:
        async def run(self, context):
            raise asyncio.CancelledError()

    app.state.harness.agent = CancelledAgent()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(app.state.harness.execute('sample', Command(text='cancel')))
    assert app.state.harness.storage.runs('sample', 1, 0)[0]['status'] == 'interrupted'


def test_settings_validate_paths_and_origin(tmp_path):
    with TestClient(create_app(tmp_path / 'workspaces')) as client:
        client.post('/api/projects', json={'name': 'sample'})
        for settings in ({'cwd': '../outside'}, {'context_paths': ['.env']}, {'context_paths': ['.harness/harness.sqlite3']}):
            assert client.put('/api/projects/sample/settings', json=settings).status_code == 403
        assert client.put('/api/projects/sample/settings', json={'cwd': 'missing'}).status_code == 404
        assert client.put('/api/projects/sample/settings', json={'cwd': '.'}, headers={'Origin': 'https://evil.example'}).status_code == 403
        assert client.get('/api/projects/sample/settings').json() == {'cwd': '.', 'context_paths': [], 'client': 'mock', 'mode': 'read-only', 'model': None, 'reasoning_effort': None, 'ultracode': None, 'timeout_seconds': 600}


def test_concurrent_writes_and_pagination(tmp_path):
    storage = Storage(tmp_path / 'db.sqlite3')

    def run(index):
        run_id = storage.start_run('sample', Command(text=str(index)), 'mock')
        storage.finish_run(run_id, 'completed', output=str(index))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(run, range(12)))
    records = storage.runs('sample', 20, 0)
    assert len(records) == 12
    assert all(r['status'] == 'completed' for r in records)
    assert storage.runs('sample', 5, 5) == records[5:10]
    # Opening storage again must never relabel a live worker's running task.
    live = storage.start_run('sample', Command(text='live'), 'mock')
    reopened = Storage(storage.path)
    assert reopened.runs('sample', 1, 0)[0]['id'] == live
    assert reopened.runs('sample', 1, 0)[0]['status'] == 'running'


# Guards around runs and chats ---------------------------------------------------

@pytest.fixture
def storage(tmp_path):
    return Storage(tmp_path/'data.sqlite3')


def test_a_database_from_a_newer_app_is_not_opened(storage):
    with storage.connect() as db: db.execute('PRAGMA user_version=15')
    with pytest.raises(ValueError, match='새로운 DB'): Storage(storage.path)


def test_a_repeated_request_returns_its_run_and_never_runs_other_content(storage):
    command = Command(text='질문', task='작업')
    run = storage.start_run('one', command, 'mock', request_id='a')
    with pytest.raises(ExistingRun) as repeated: storage.start_run('one', command, 'mock', request_id='a')
    assert repeated.value.args[0] == run
    # Older records did not store the chat or the newer options.
    with storage.connect() as db: db.execute("UPDATE runs SET command=json_remove(command,'$.chat_id','$.material_ids','$.ultracode')")
    with pytest.raises(ExistingRun): storage.start_run('one', command, 'mock', request_id='a')
    with pytest.raises(FileExistsError, match='같은 요청'): storage.start_run('one', command.model_copy(update={'text': '다른 질문'}), 'mock', request_id='a')


def test_unknown_chats_goals_and_questions_start_nothing(storage):
    command = Command(text='질문', task='작업')
    with pytest.raises(FileNotFoundError, match='채팅'): storage.start_run('one', command.model_copy(update={'chat_id': 'none'}), 'mock')
    with pytest.raises(FileNotFoundError, match='목표'): storage.start_run('one', command, 'mock', work_item_id='none')
    with pytest.raises(FileNotFoundError, match='질문'): storage.start_run('one', command, 'mock', reply_to='none')
    with pytest.raises(FileNotFoundError, match='채팅'): storage.add_message('one', '글', '작업', chat_id='none')
    with pytest.raises(FileNotFoundError, match='채팅'): storage.update_task('one', '작업', chat_id='none')
    with pytest.raises(FileNotFoundError, match='작업'): storage.update_task('one', '없는 작업')
    with pytest.raises(FileNotFoundError, match='메시지'): storage.move_message('one', 'none', '작업')
    with pytest.raises(ValueError, match='에이전트'): storage.attach_native_thread('one', '작업', '.', 'id', 'other')
    with pytest.raises(ValueError, match='이름'): storage.create_task('one', ' ')
    assert storage.runs('one', 10, 0) == [] and storage.notifications([], 5) == {'events': [], 'cursor': 5, 'has_more': False}


def test_parallel_roles_are_new_read_only_codex_sessions(storage):
    command = Command(text='질문', task='작업', client='codex', mode='read-only', fresh=True)
    start = lambda role, adapter='codex', group='g', **change: storage.start_run('one', command.model_copy(update={'task': f'작업 {role}', **change}), adapter,
                                                                               exclusive=True, parallel_scope=(group, role), initial_metadata={'parallel_group': group, 'parallel_role': role})
    for wrong in ({'adapter': 'claude'}, {'mode': 'workspace-write'}, {'fresh': False}, {'role': 2}):
        with pytest.raises(ValueError, match='읽기 전용 Codex'): start(**{'role': 0, **wrong})
    start(0)
    for role, group in ((0, 'g'), (1, 'other')):
        with pytest.raises(FileExistsError, match='다른 실행'): start(role, group=group)
    start(1)
    with pytest.raises(FileExistsError, match='실행 중'): storage.start_run('one', command, 'codex', exclusive=True)
    with pytest.raises(FileExistsError, match='끝난 뒤'): storage.update_task('one', '작업 0', status='done')
    with pytest.raises(FileExistsError, match='실행 중'): storage.attach_native_thread('one', '새 채팅', '.', 'id')


def test_only_the_latest_open_question_can_be_answered(storage):
    ask = Command(text='질문', task='작업')
    first = storage.start_run('one', ask, 'mock')
    with pytest.raises(FileExistsError, match='답변할 수 없는'): storage.start_run('one', ask, 'mock', reply_to=first)
    storage.finish_run(first, 'completed', output='?', metadata={'question': {'text': '형식은?'}})
    other = storage.start_run('one', ask.model_copy(update={'text': '다음'}), 'mock')
    storage.finish_run(other, 'completed', output='답')
    with pytest.raises(FileExistsError): storage.start_run('one', ask, 'mock', reply_to=first)
