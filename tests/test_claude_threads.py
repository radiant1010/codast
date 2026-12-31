import json
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.core import claude_threads


def test_claude_preview_attach_and_project_boundary(tmp_path, monkeypatch):
    home = tmp_path/'claude'
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home))
    folder = home/'projects'/'test'
    folder.mkdir(parents=True)
    app = create_app(tmp_path/'ws')
    with TestClient(app) as c:
        c.post('/api/projects', json={'name':'one'})
        c.post('/api/projects', json={'name':'two'})
        root = app.state.harness.projects.select('one')
        identity = str(uuid4())
        rows = [{'type':'user','cwd':str(root),'sessionId':identity,'message':{'content':'hello'}},
                {'type':'assistant','cwd':str(root),'sessionId':identity,'message':{'content':[
                    {'type':'thinking','thinking':'private reasoning'}, {'type':'text','text':'answer'},
                    {'type':'tool_use','name':'private tool'}]}}]
        (folder/(identity+'.jsonl')).write_text('\n'.join(map(json.dumps,rows)), encoding='utf-8')
        base='/api/projects/one/native-threads/claude'
        assert c.get(base).json()['threads'][0]['id']==identity
        preview=c.get(base+'/'+identity).json()
        assert preview['messages']==[{'role':'user','text':'hello'},{'role':'assistant','text':'answer'}]
        assert 'private' not in json.dumps(preview)
        assert c.get('/api/projects/two/native-threads/claude').json()['threads']==[]
        assert c.get('/api/projects/two/native-threads/claude/'+identity).status_code==404
        assert c.post(base+'/'+identity+'/attach',json={'task':'imported'}).json()['client']=='claude'
        assert app.state.harness.storage.session('one','imported','claude',str(root),'read-only')==identity
        assert c.post(base+'/'+identity+'/attach',json={'task':'imported'}).status_code==409
        assert c.get('/api/projects/one/native-threads/unknown').status_code==400


def test_foreign_large_transcript_does_not_block_project_listing(tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path/'claude'))
    folder = claude_threads.transcript_root()/'fixture'
    folder.mkdir(parents=True)
    selected, foreign = str(uuid4()), str(uuid4())
    for identity, root in ((selected, tmp_path), (foreign, tmp_path/'other')):
        path = folder/(identity+'.jsonl')
        path.write_text(json.dumps({'type':'user', 'cwd':str(root), 'sessionId':identity, 'message':{'content':'hello'}})+'\n', encoding='utf-8')
        if identity == foreign:
            with path.open('ab') as stream:
                stream.truncate(16 * 1024 * 1024 + 1)
    assert [row['id'] for row in claude_threads.list_threads(tmp_path)['threads']] == [selected]
    with pytest.raises(FileNotFoundError):
        claude_threads.read_thread(tmp_path, foreign)
    with pytest.raises(ValueError, match='16 MiB'):
        claude_threads.read_thread(tmp_path/'other', foreign)


def test_large_transcript_without_project_metadata_still_has_read_limit(tmp_path):
    path = tmp_path/(str(uuid4())+'.jsonl')
    with path.open('wb') as stream:
        stream.truncate(16 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match='16 MiB'):
        claude_threads.read_file(path, tmp_path)


def transcript(folder, identity, *rows):
    path = folder/'projects/workspace'/(identity+'.jsonl')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(row if isinstance(row, str) else json.dumps(row) for row in rows), encoding='utf-8')
    return path


IDENTITY = '00000000-0000-4000-8000-000000000001'


def test_unreadable_lines_side_work_and_foreign_sessions_are_left_out(tmp_path):
    from app.core.claude_threads import read_file
    def said(text, **extra): return {'type': 'user', 'cwd': str(tmp_path), 'message': {'content': [{'type': 'text', 'text': text}, 'raw']}, **extra}
    path = transcript(tmp_path, IDENTITY, 'not json', '[]', said('곁가지', isSidechain=True), {'type': 'summary'}, said('본문'), said(''))
    assert [message['text'] for message in read_file(path, tmp_path)['messages']] == ['본문']
    assert read_file(transcript(tmp_path, IDENTITY, said('본문', sessionId='another')), tmp_path) is None
    assert read_file(transcript(tmp_path, IDENTITY, {'type': 'user', 'message': {'content': '경로 없음'}}), tmp_path) is None


def test_session_store_lookups_are_bounded(tmp_path, monkeypatch):
    from app.core import claude_threads
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path))
    transcript(tmp_path, 'notes', {}); transcript(tmp_path, IDENTITY, {'type': 'user', 'cwd': str(tmp_path), 'message': {'content': '본문'}})
    assert [path.stem for path in claude_threads.candidates()] == [IDENTITY]
    assert 'messages' not in claude_threads.read_thread(tmp_path, IDENTITY, include_turns=False)
    with pytest.raises(ValueError, match='1000개'): claude_threads.candidates(limit=0)
    for cursor in ('-1', '1001'):
        with pytest.raises(ValueError, match='목록 위치'): claude_threads.list_threads(tmp_path, cursor=cursor)
    with pytest.raises(FileNotFoundError): claude_threads.read_thread(tmp_path/'other', IDENTITY)


def test_linked_session_folders_are_not_followed(tmp_path, monkeypatch):
    from app.core import claude_threads
    from tests.test_code_view import make_link
    path = transcript(tmp_path/'real', IDENTITY, {'type': 'user', 'cwd': str(tmp_path), 'message': {'content': '본문'}})
    (tmp_path/'linked').mkdir(); make_link(tmp_path/'linked/projects', tmp_path/'real/projects')
    make_link(tmp_path/'real/projects/alias', path.parent)
    assert claude_threads.read_file(tmp_path/'real/projects/alias'/path.name, tmp_path) is None
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path/'linked'))
    with pytest.raises(PermissionError, match='링크'): claude_threads.candidates()
