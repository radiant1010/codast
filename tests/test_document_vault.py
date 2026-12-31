import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import document_vault
from app.core.document_vault import DocumentVault, vault_lock
from app.main import create_app
from tests.test_code_view import make_link


@pytest.fixture
def vault(tmp_path):
    app = create_app(tmp_path / 'projects', db_path=tmp_path / 'runtime.sqlite3')
    with TestClient(app) as client:
        assert client.post('/api/projects', json={'name': 'sample'}).status_code == 201
        base = '/api/projects/sample/document-vault'
        root = tmp_path / 'artifacts' / '.codast-documents'
        response = client.put(base, json={'path': str(root), 'mode': 'create'})
        assert response.status_code == 200, response.text
        identity = response.json()['binding']['connection_id']
        yield client, app, base, root, identity


def create(client, base, identity, text='초안'):
    response = client.post(base + '/documents', json={'connection_id': identity, 'title': '요구사항', 'content': text})
    assert response.status_code == 201, response.text
    return response.json()


def submit(client, base, identity, doc):
    response = client.post(base + '/documents/' + doc['id'] + '/reviews', json={
        'connection_id': identity, 'expected_revision': doc['revision'], 'reason': '기준 확인'})
    assert response.status_code == 201, response.text
    return response.json()


def decide(client, base, identity, doc, decision='approved'):
    response = client.post(base + f"/documents/{doc['id']}/reviews/{doc['pending']}/decision", json={
        'connection_id': identity, 'expected_revision': doc['revision'], 'decision': decision, 'comment': '검토 완료'})
    assert response.status_code == 200, response.text
    return response.json()


def save(client, base, identity, doc, text):
    return client.put(base + '/documents/' + doc['id'], json={
        'connection_id': identity, 'expected_revision': doc['revision'], 'title': doc['title'], 'content': text})


def test_first_review_marks_the_entire_snapshot_as_added(vault):
    c, app, base, root, identity = vault
    text = ' \t<script>sample & text</script>\r\n\r\n끝  '
    doc = submit(c, base, identity, create(c, base, identity, text))
    review = c.get(base + f"/documents/{doc['id']}/reviews/1?connection_id={identity}").json()
    assert review['diff'] == [{'kind': 'insert', 'before': '', 'after': '요구사항\n\n' + text}]
    assert review['diff_coarse'] is False


@pytest.mark.parametrize(('before', 'after', 'changes'), [
    ('앞\n뒤\n', '앞\n추가\n뒤\n', [
        {'kind': 'equal', 'before': '요구사항\n\n앞\n', 'after': '요구사항\n\n앞\n'},
        {'kind': 'insert', 'before': '', 'after': '추가\n'},
        {'kind': 'equal', 'before': '뒤\n', 'after': '뒤\n'},
    ]),
    ('앞\n삭제\n뒤\n', '앞\n뒤\n', [
        {'kind': 'equal', 'before': '요구사항\n\n앞\n', 'after': '요구사항\n\n앞\n'},
        {'kind': 'delete', 'before': '삭제\n', 'after': ''},
        {'kind': 'equal', 'before': '뒤\n', 'after': '뒤\n'},
    ]),
    ('앞\r\n \t<&>\r\n뒤  ', '앞\r\n \t<바뀜 &>\r\n뒤  ', [
        {'kind': 'equal', 'before': '요구사항\n\n앞\r\n', 'after': '요구사항\n\n앞\r\n'},
        {'kind': 'replace', 'before': ' \t<&>\r\n', 'after': ' \t<바뀜 &>\r\n'},
        {'kind': 'equal', 'before': '뒤  ', 'after': '뒤  '},
    ]),
    ('한 줄\n', '한 줄', [
        {'kind': 'equal', 'before': '요구사항\n\n', 'after': '요구사항\n\n'},
        {'kind': 'replace', 'before': '한 줄\n', 'after': '한 줄'},
    ]),
    ('삭제할 본문', '', [
        {'kind': 'equal', 'before': '요구사항\n\n', 'after': '요구사항\n\n'},
        {'kind': 'delete', 'before': '삭제할 본문', 'after': ''},
    ]),
])
def test_review_diff_preserves_line_changes_and_original_text(vault, before, after, changes):
    c, app, base, root, identity = vault
    doc = decide(c, base, identity, submit(c, base, identity, create(c, base, identity, before)))
    doc = submit(c, base, identity, save(c, base, identity, doc, after).json())
    review = c.get(base + f"/documents/{doc['id']}/reviews/2?connection_id={identity}").json()
    assert review['diff'] == changes
    assert review['diff_coarse'] is False
    assert ''.join(part['before'] for part in review['diff']) == '요구사항\n\n' + before
    assert ''.join(part['after'] for part in review['diff']) == '요구사항\n\n' + after


def test_review_diff_includes_title_changes(vault):
    c, app, base, root, identity = vault
    doc = decide(c, base, identity, submit(c, base, identity, create(c, base, identity, '본문\n')))
    doc['title'] = '변경한 제목'
    doc = submit(c, base, identity, save(c, base, identity, doc, '본문\n').json())
    review = c.get(base + f"/documents/{doc['id']}/reviews/2?connection_id={identity}").json()
    assert review['diff'] == [
        {'kind': 'replace', 'before': '요구사항\n', 'after': '변경한 제목\n'},
        {'kind': 'equal', 'before': '\n본문\n', 'after': '\n본문\n'},
    ]


def test_review_diff_keeps_repeated_lines_around_one_change(vault):
    c, app, base, root, identity = vault
    repeated = '줄\n' * 40_000
    doc = decide(c, base, identity, submit(c, base, identity, create(c, base, identity, repeated + '이전\n' + repeated)))
    doc = submit(c, base, identity, save(c, base, identity, doc, repeated + '이후\n' + repeated).json())
    review = c.get(base + f"/documents/{doc['id']}/reviews/2?connection_id={identity}").json()
    assert [part['kind'] for part in review['diff']] == ['equal', 'replace', 'equal']
    assert review['diff'][1] == {'kind': 'replace', 'before': '이전\n', 'after': '이후\n'}
    assert review['diff_coarse'] is False
    assert ''.join(part['after'] for part in review['diff']) == '요구사항\n\n' + repeated + '이후\n' + repeated


def test_large_changed_region_is_bounded_and_preserves_text(vault):
    c, app, base, root, identity = vault
    before = '앞\n' + '기존\n' * 10_000 + '끝\n'
    after = '앞\n' + '수정\n' * 10_000 + '끝\n'
    doc = decide(c, base, identity, submit(c, base, identity, create(c, base, identity, before)))
    doc = submit(c, base, identity, save(c, base, identity, doc, after).json())
    review = c.get(base + f"/documents/{doc['id']}/reviews/2?connection_id={identity}").json()
    assert review['diff_coarse'] is True
    assert [part['kind'] for part in review['diff']] == ['equal', 'replace', 'equal']
    assert ''.join(part['before'] for part in review['diff']) == '요구사항\n\n' + before
    assert ''.join(part['after'] for part in review['diff']) == '요구사항\n\n' + after


def test_repeated_unchanged_middle_is_not_marked_as_modified(vault):
    c, app, base, root, identity = vault
    repeated = '공통\n' * 500
    doc = decide(c, base, identity, submit(c, base, identity, create(c, base, identity, '이전 시작\n' + repeated + '이전 끝')))
    doc = submit(c, base, identity, save(c, base, identity, doc, '수정 시작\n' + repeated + '수정 끝').json())
    review = c.get(base + f"/documents/{doc['id']}/reviews/2?connection_id={identity}").json()
    assert [part['kind'] for part in review['diff']] == ['equal', 'replace', 'equal', 'replace']
    assert review['diff'][2] == {'kind': 'equal', 'before': repeated, 'after': repeated}
    assert review['diff_coarse'] is False


def test_approval_rejection_and_restore_with_new_database(vault, tmp_path):
    c, app, base, root, identity = vault
    doc = decide(c, base, identity, submit(c, base, identity, create(c, base, identity, '전체 10MB')))
    assert doc['approved'] == 1
    doc = save(c, base, identity, doc, '파일당 10MB').json()
    assert doc['approved'] == 1 and len(doc['reviews']) == 1
    doc = submit(c, base, identity, doc)
    review = c.get(base + f"/documents/{doc['id']}/reviews/2?connection_id={identity}").json()
    assert review['before']['content'] == '전체 10MB'
    assert review['after']['content'] == '파일당 10MB'
    assert save(c, base, identity, doc, '몰래 수정').status_code == 409
    doc = decide(c, base, identity, doc, 'rejected')
    assert doc['approved'] == 1
    doc = save(c, base, identity, doc, '파일당 8MB').json()
    doc = decide(c, base, identity, submit(c, base, identity, doc))
    assert doc['approved'] == 3 and doc['reviews'][1]['decision'] == 'rejected'
    review = c.get(base + f"/documents/{doc['id']}/reviews/3?connection_id={identity}").json()
    assert review['review']['base'] == 1
    assert review['diff'][-1] == {'kind': 'replace', 'before': '전체 10MB', 'after': '파일당 8MB'}
    previous = c.get(base + f"/documents/{doc['id']}/reviews/2?connection_id={identity}").json()
    assert previous['diff'][-1] == {'kind': 'replace', 'before': '전체 10MB', 'after': '파일당 10MB'}
    # A new app, project registry and database know nothing about the original runtime.
    with TestClient(create_app(tmp_path / 'fresh-projects', db_path=tmp_path / 'fresh.sqlite3')) as recovered:
        recovered.post('/api/projects', json={'name': 'recovered'})
        new_base = '/api/projects/recovered/document-vault'
        connection = recovered.put(new_base, json={'path': str(root), 'mode': 'connect'})
        assert connection.status_code == 200
        identity = connection.json()['binding']['connection_id']
        restored = recovered.get(new_base + f"/documents/{doc['id']}?connection_id={identity}").json()
        assert restored == doc
        assert recovered.get(new_base + f'/documents?connection_id={identity}').json()['issues'] == []
        assert recovered.get(new_base + f"/documents/{doc['id']}/reviews/1?connection_id={identity}").json()['after']['content'] == '전체 10MB'


def test_atomic_failure_keeps_old_catalog_and_ignores_orphan(vault, monkeypatch):
    c, app, base, root, identity = vault
    doc = create(c, base, identity)
    before = (root / 'catalog.json').read_bytes()
    from app.core import document_vault as module
    original = module.os.replace
    def fail_catalog(source, destination):
        if Path(destination).name == 'catalog.json':
            raise OSError('simulated interrupted publish')
        original(source, destination)
    monkeypatch.setattr(module.os, 'replace', fail_catalog)
    with pytest.raises(ValueError, match='저장에 실패'):
        app.state.document_vault.change('sample', identity, doc['id'], doc['revision'], 'submitted', reason='review')
    assert (root / 'catalog.json').read_bytes() == before
    assert not list(root.glob('.pending-*'))
    assert app.state.document_vault.read('sample', identity, doc['id']) == doc
    monkeypatch.setattr(module.os, 'replace', original)
    assert submit(c, base, identity, doc)['pending'] == 1


def test_stale_save_and_decision_are_rejected(vault):
    c, app, base, root, identity = vault
    old = create(c, base, identity)
    current = save(c, base, identity, old, '수정').json()
    assert save(c, base, identity, old, '뒤늦은 수정').status_code == 409
    current = submit(c, base, identity, current)
    result = decide(c, base, identity, current)
    endpoint = base + f"/documents/{current['id']}/reviews/1/decision"
    assert c.post(endpoint, json={'connection_id': identity, 'expected_revision': current['revision'], 'decision': 'rejected', 'comment': '늦은 반려'}).status_code == 409
    assert c.get(base + f"/documents/{old['id']}?connection_id={identity}").json() == result


def test_concurrent_saves_have_one_winner(vault):
    c, app, base, root, identity = vault
    doc = create(c, base, identity)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda text: save(c, base, identity, doc, text).status_code, ['one', 'two']))
    assert sorted(results) == [200, 409]


@pytest.mark.parametrize('damage', ['missing', 'modified'])
def test_missing_or_modified_snapshot_is_visible_and_blocks_approval(vault, damage):
    c, app, base, root, identity = vault
    doc = submit(c, base, identity, create(c, base, identity))
    snapshot = root / 'objects' / (doc['reviews'][0]['snapshot'] + '.json')
    if damage == 'missing': snapshot.unlink()
    else: snapshot.write_text('{"title":"changed","content":"changed"}', encoding='utf-8')
    listing = c.get(base + f'/documents?connection_id={identity}').json()
    assert len(listing['issues']) == 1 and listing['documents'] == []
    assert c.post(base + f"/documents/{doc['id']}/reviews/1/decision", json={'connection_id': identity, 'expected_revision': doc['revision'], 'decision': 'approved', 'comment': 'test'}).status_code == 400


def test_corrupt_catalog_is_not_silently_rebuilt(vault):
    c, app, base, root, identity = vault
    (root / 'catalog.json').write_text('{broken', encoding='utf-8')
    assert c.get(base + f'/documents?connection_id={identity}').status_code == 400
    assert c.put(base, json={'path': str(root), 'mode': 'create', 'expected_connection_id': identity}).status_code == 409
    assert (root / 'catalog.json').read_text(encoding='utf-8') == '{broken'


def test_project_boundary_and_changed_binding(vault, tmp_path):
    c, app, base, root, identity = vault
    doc = create(c, base, identity)
    c.post('/api/projects', json={'name': 'other'})
    assert c.put('/api/projects/other/document-vault', json={'path': str(root), 'mode': 'connect'}).status_code == 409
    assert c.get('/api/projects/other/document-vault/documents?connection_id=' + identity).status_code == 400
    second = tmp_path / 'second' / '.codast-documents'
    assert c.put(base, json={'path': str(second), 'mode': 'create'}).status_code == 409
    result = c.put(base, json={'path': str(second), 'mode': 'create', 'expected_connection_id': identity})
    assert result.status_code == 200
    assert save(c, base, identity, doc, 'stale').status_code == 409
    assert (root / 'catalog.json').exists()
    assert c.get(base + f'/documents?connection_id={identity}').status_code == 409


def test_input_origin_and_path_validation(vault, tmp_path):
    c, app, base, root, identity = vault
    assert c.post(base + '/documents', json={'connection_id': identity, 'title': '  ', 'content': ''}).status_code == 400
    assert c.post(base + '/documents', json={'connection_id': identity, 'title': 'x', 'content': 'x' * 200001}).status_code == 422
    assert c.post(base + '/documents', json={'connection_id': identity, 'title': 'x', 'content': ''}, headers={'origin': 'https://elsewhere.test'}).status_code == 403
    for path in ['relative/.codast-documents', str(tmp_path / 'not-dedicated')]:
        assert c.put(base, json={'path': path, 'mode': 'create', 'expected_connection_id': identity}).status_code == 400
    assert c.get(base + '/documents/not-an-id?connection_id=' + identity).status_code == 404
    assert c.get(base + '/documents?connection_id=' + '0' * 32).status_code == 409


def test_same_content_is_not_a_new_review(vault):
    c, app, base, root, identity = vault
    doc = decide(c, base, identity, submit(c, base, identity, create(c, base, identity)))
    assert c.post(base + f"/documents/{doc['id']}/reviews", json={'connection_id': identity, 'expected_revision': doc['revision'], 'reason': 'same'}).status_code == 400
    assert save(c, base, identity, doc, doc['content']).json()['revision'] == doc['revision']


def test_reconnecting_copied_vault_invalidates_previous_connection(vault, tmp_path):
    c, app, base, root, identity = vault
    doc = create(c, base, identity)
    copied = tmp_path / 'restored-copy' / '.codast-documents'
    shutil.copytree(root, copied)
    connected = c.put(base, json={'path': str(copied), 'mode': 'connect', 'expected_connection_id': identity})
    assert connected.status_code == 200
    assert connected.json()['binding']['connection_id'] != identity
    assert save(c, base, identity, doc, 'late request').status_code == 409


def test_ordinary_file_api_cannot_read_vault(tmp_path):
    from app.core.policy_engine import PolicyEngine
    from app.tools.filesystem import FileSystemTool
    folder = tmp_path / '.codast-documents'
    folder.mkdir()
    (folder / 'catalog.json').write_text('{}', encoding='utf-8')
    with pytest.raises(PermissionError):
        PolicyEngine().file_path(tmp_path, '.codast-documents/catalog.json')
    assert list(FileSystemTool().list_candidates(tmp_path)) == []


def test_linked_folder_is_rejected(vault, tmp_path):
    c, app, base, root, identity = vault
    link = tmp_path / 'linked'
    make_link(link, root)
    assert c.put(base, json={'path': str(link / '.codast-documents'), 'mode': 'create', 'expected_connection_id': identity}).status_code == 403


def test_project_folders_share_base_and_preserve_legacy(vault, tmp_path):
    c, app, base, old_root, cid = vault
    original = create(c, base, cid, '기존 문서 보존')
    shared = tmp_path / 'shared-artifacts'
    result = c.put(base, json={'path': str(shared), 'layout': 'project', 'mode': 'create', 'expected_connection_id': cid})
    assert result.status_code == 200, result.text
    binding = result.json()['binding']
    assert Path(binding['path']) == shared / 'sample' / '.codast-documents'
    assert Path(binding['exports_path']).is_dir()
    assert (old_root / 'catalog.json').exists()
    c.post('/api/projects', json={'name': 'other'})
    second = c.put('/api/projects/other/document-vault', json={'path': str(shared), 'layout': 'project', 'mode': 'create'})
    assert second.status_code == 200, second.text
    assert Path(second.json()['binding']['path']) == shared / 'other' / '.codast-documents'
    assert binding['vault_id'] != second.json()['binding']['vault_id']
    connected = c.put(base, json={'path': str(shared), 'layout': 'project', 'mode': 'connect', 'expected_connection_id': binding['connection_id']})
    assert connected.status_code == 200
    restored = c.put(base, json={'path': str(old_root), 'layout': 'project', 'mode': 'connect', 'expected_connection_id': connected.json()['binding']['connection_id']})
    assert restored.status_code == 200
    doc = c.get(base+'/documents/'+original['id'], params={'connection_id': restored.json()['binding']['connection_id']})
    assert doc.json()['content'] == '기존 문서 보존'


def test_grouped_exports_file_blocks_connection(vault, tmp_path):
    c, app, base, old_root, cid = vault
    shared = tmp_path / 'shared'
    (shared / 'sample').mkdir(parents=True)
    (shared / 'sample' / 'exports').write_text('keep', encoding='utf-8')
    result = c.put(base, json={'path': str(shared), 'layout': 'project', 'mode': 'create', 'expected_connection_id': cid})
    assert result.status_code == 400
    assert c.get(base).json()['binding']['connection_id'] == cid
    assert not (shared / 'sample' / '.codast-documents').exists()


@pytest.mark.parametrize('optimization', [0, 1])
def test_document_integrity_checks_survive_python_optimization(optimization):
    import copy
    import app.core.document_vault as module

    source = Path(module.__file__)
    namespace = {'__file__': str(source), '__name__': 'vault_validation_fixture'}
    exec(compile(source.read_text(encoding='utf-8'), str(source), 'exec', optimize=optimization), namespace)
    store = namespace['DocumentVault'](None)
    valid = {
        'id': 'document', 'revision': 1, 'title': 'Fixture', 'content': 'text',
        'history': [], 'updated_at': 'now', 'pending': 1, 'approved': None,
        'reviews': [{'number': 1, 'decision': 'pending', 'reason': '', 'submitted_at': 'now',
                     'snapshot': 'a' * 64, 'base': None, 'comment': '', 'decided_at': None}],
    }
    catalog = {'documents': {'document': 'fixture-digest'}}
    state = copy.deepcopy(valid)
    store.get_object = lambda root, digest: state
    assert store.document(None, catalog, 'document') == valid
    damages = [
        (('id',), 'other'), (('revision',), 0), (('revision',), True),
        (('title',), None), (('content',), None), (('reviews',), {}),
        (('history',), None), (('updated_at',), None), (('pending',), 2),
        (('approved',), 2), (('pending',), None), (('approved',), 1),
        (('reviews', 0, 'number'), 2), (('reviews', 0, 'decision'), 'unknown'),
        (('reviews', 0, 'reason'), None), (('reviews', 0, 'submitted_at'), None),
        (('reviews', 0, 'snapshot'), 'bad'), (('reviews', 0, 'base'), 1),
        (('reviews', 0, 'comment'), None), (('reviews', 0, 'decided_at'), 1),
    ]
    for path, value in damages:
        state = copy.deepcopy(valid)
        target = state
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        with pytest.raises(ValueError, match='문서 상태가 손상되었습니다'):
            store.document(None, catalog, 'document')


# Damaged folders are named, never repaired or trusted -------------------------

@pytest.fixture
def opened(vault):
    """The vault behind the API, for states that no request can produce."""
    client, app, base, root, identity = vault
    return DocumentVault(app.state.harness.projects), root, identity


def edit_catalog(root, **values):
    path = root/'catalog.json'
    path.write_text(json.dumps({**json.loads(path.read_text(encoding='utf-8')), **values}), encoding='utf-8')


@pytest.mark.parametrize('values,message', [
    ({'schema': 2}, '지원하지 않거나'), ({'vault_id': 'x'}, '지원하지 않거나'), ({'workflows': []}, '워크플로 목록'), ({'workflows': {'x': 'y'}}, '워크플로 목록'),
    ({'documents': []}, '문서 목록'), ({'documents': {'other': 'x'}}, '문서 목록'), ({'next_number': 0}, '문서 번호 정보'), ({'next_number': True}, '문서 번호 정보'),
    ({'documents': {'CDS-DOC-007': 'x'}, 'next_number': 7}, '충돌'), ({'documents': {'CDS-DOC-001': 7}, 'next_number': 2}, '참조')])
def test_damaged_catalogs_are_refused_with_the_reason(opened, values, message):
    store, root, identity = opened
    edit_catalog(root, **values)
    with pytest.raises(ValueError, match=message): store.read('sample', identity, 'CDS-DOC-001')


@pytest.mark.parametrize('change', [
    {'revision': 0}, {'title': 7}, {'reviews': {}}, {'history': None}, {'pending': 1}, {'approved': 5}, {'id': 'CDS-DOC-999'},
    {'reviews': [{'number': 1}]}])
def test_damaged_documents_are_listed_as_issues_and_cannot_be_opened(opened, change):
    store, root, identity = opened
    state = store.create('sample', identity, '요구사항', '초안')
    with store.opened('sample', identity) as (folder, catalog):
        catalog['documents'][state['id']] = store.put_object(folder, {**state, **change})
        edit_catalog(folder, documents=catalog['documents'])
    listed = store.list('sample', identity)
    assert listed['documents'] == [] and [issue['id'] for issue in listed['issues']] == [state['id']]
    with pytest.raises(ValueError, match='문서 상태'): store.read('sample', identity, state['id'])


def test_an_edited_object_fails_its_content_check(opened):
    store, root, identity = opened
    state = store.create('sample', identity, '요구사항', '초안')
    digest = json.loads((root/'catalog.json').read_text(encoding='utf-8'))['documents'][state['id']]
    (root/'objects'/f'{digest}.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='내용 검증'): store.read('sample', identity, state['id'])


@pytest.mark.parametrize('content', [None, '{', '[]', '{"path": 1}'])
def test_damaged_or_missing_connection_details(opened, content):
    store, root, identity = opened
    path = store.binding_path('sample')
    if content is None: path.unlink()
    else: path.write_text(content, encoding='utf-8')
    with pytest.raises(ValueError): store.list('sample', identity)
    assert (root/'catalog.json').is_file()


def test_a_replaced_or_missing_folder_is_not_used(opened, tmp_path):
    store, root, identity = opened
    edit_catalog(root, vault_id='0'*32)
    with pytest.raises(FileExistsError, match='다릅니다'): store.list('sample', identity)
    root.rename(tmp_path/'moved')
    with pytest.raises(FileNotFoundError, match='문서함'): store.list('sample', identity)
    with pytest.raises(FileExistsError, match='바뀌었습니다'): store.list('sample', 'old-connection')


@pytest.mark.parametrize('path,error', [('relative', ValueError), (Path(Path.cwd().anchor), ValueError)])
def test_storage_needs_a_full_folder_path(opened, path, error):
    store, _, identity = opened
    with pytest.raises(error, match='전체 경로'): store.connect('sample', path, 'create', identity)


def test_storage_never_goes_into_credential_folders_or_an_occupied_place(opened, tmp_path):
    store, root, identity = opened
    with pytest.raises(PermissionError, match='인증'): store.connect('sample', tmp_path/'.git/.codast-documents', 'create', identity)
    with pytest.raises(ValueError, match='.codast-documents'): store.connect('sample', tmp_path/'plain', 'create', identity)
    with pytest.raises(FileExistsError, match='이미 있는'): store.connect('sample', root, 'create', identity)
    with pytest.raises(FileNotFoundError, match='기존 문서함'): store.connect('sample', tmp_path/'missing/.codast-documents', 'connect', identity)
    with pytest.raises(ValueError, match='생성 또는 연결'): store.connect('sample', tmp_path/'x/.codast-documents', 'other', identity)
    assert store.list('sample', identity)['documents'] == []


def test_another_process_holding_the_lock_is_reported(opened):
    store, root, identity = opened
    with vault_lock(root), pytest.raises(FileExistsError, match='사용 중'):
        store.list('sample', identity)
    assert store.list('sample', identity)['issues'] == []


def test_size_and_count_limits_leave_saved_documents_unchanged(opened, monkeypatch):
    store, root, identity = opened
    state = store.create('sample', identity, '요구사항', '초안')
    for title, content in ((' ', '본문'), ('제'*121, '본문'), ('제목', '가'*200001)):
        with pytest.raises(ValueError, match='제목은'): store.create('sample', identity, title, content)
    monkeypatch.setattr(document_vault, 'MAX_DOCUMENTS', 1)
    with pytest.raises(ValueError, match='100개까지'): store.create('sample', identity, '둘째', '본문')
    monkeypatch.setattr(document_vault, 'MAX_REVIEWS', 0)
    with pytest.raises(ValueError, match='검토 버전'): store.change('sample', identity, state['id'], 1, 'submitted', reason='확인')
    monkeypatch.setattr(document_vault, 'MAX_FILE', 10)
    with pytest.raises(ValueError, match='크기 한도'): document_vault.atomic_write(root/'large.json', {'text': 'x'*20})
    with pytest.raises(ValueError, match='크기 한도'): document_vault.read_json(root/'catalog.json')
    monkeypatch.undo()
    assert store.read('sample', identity, state['id'])['revision'] == 1 and not (root/'large.json').exists()


def test_review_steps_are_checked_in_order(opened):
    store, _, identity = opened
    state = store.create('sample', identity, '요구사항', '초안')
    change = lambda action, **values: store.change('sample', identity, state['id'], store.read('sample', identity, state['id'])['revision'], action, **values)
    with pytest.raises(FileNotFoundError, match='검토 버전'): store.read_review('sample', identity, state['id'], 1)
    with pytest.raises(FileNotFoundError, match='문서를'): store.read('sample', identity, 'CDS-DOC-404')
    with pytest.raises(ValueError, match='변경 이유'): change('submitted', reason=' ')
    with pytest.raises(ValueError, match='지원하지 않는'): change('published')
    change('submitted', reason='확인')
    with pytest.raises(FileExistsError, match='이미 검토'): change('submitted', reason='다시')
    with pytest.raises(FileExistsError, match='수정할 수 없습니다'): change('saved', title='새 제목', content='본문')
    with pytest.raises(FileExistsError, match='검토 중인 버전이'): change('approved', number=2, comment='확인')
    with pytest.raises(ValueError, match='검토 결과'): change('approved', number=1, comment=' ')
    assert change('rejected', number=1, comment='보완')['pending'] is None


@pytest.mark.parametrize('state,message', [
    ({'steps': [], 'source_refs': []}, '상세 참조'), ({'steps': [], 'source_refs': ['object']}, '상세 내용'),
    ({'steps': [{'attempts': [{'run_id': 'a', 'version': 1, 'payload_refs': ['text']}]}]}, '실행 참조')])
def test_damaged_workflow_details_are_refused(opened, state, message):
    store, root, _ = opened
    refs = {'object': store.put_object(root, {'other': 1}), 'text': store.put_object(root, {'text': '{"run_id": "b", "version": 1}'})}
    text = json.dumps(state)
    for name, digest in refs.items(): text = text.replace(f'"{name}"]', f'"{digest}"]')
    with pytest.raises(ValueError, match=message): store.workflow(root, store.put_object(root, json.loads(text)))
