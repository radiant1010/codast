"""Short consistent labels: one number per value and project, without storing the value."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.data_guard import GuardOptions, Part, RULE_VERSION, guard
from app.core.materials import fingerprint
from app.core.storage import Storage
from app.main import create_app

REPLACE = GuardOptions(privacy_mode='replace')


def numbering():
    issued = {}
    return lambda kind, digest: issued.setdefault((kind, digest), 1+sum(k == kind for k, _ in issued))


def labels(parts, options=REPLACE, resolver=None):
    return [part['text'] for part in guard(parts, options, b'test-only-key', resolver or numbering())['parts']]


def issue(storage, project, kind, digest):
    with storage.guard_pseudonyms(project) as serial:
        return serial(kind, digest)


def store_at(root):
    harness = create_app(root).state.harness
    harness.projects.create('one')
    harness.materials.configure('one', REPLACE)
    return harness.materials


def test_serials_are_stable_per_value_and_separate_by_project_and_kind(tmp_path):
    storage = Storage(tmp_path/'test.sqlite3')
    assert [issue(storage, 'one', 'phone', digest) for digest in (b'a', b'b', b'a')] == [1, 2, 1]
    assert issue(storage, 'one', 'name', b'a') == 1 and issue(storage, 'two', 'phone', b'b') == 1
    assert issue(Storage(tmp_path/'test.sqlite3'), 'one', 'phone', b'b') == 2


def test_concurrent_requests_never_share_or_repeat_a_serial(tmp_path):
    storage = Storage(tmp_path/'test.sqlite3')
    digests = [bytes([n % 12]) for n in range(48)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        serials = list(pool.map(lambda digest: issue(storage, 'one', 'name', digest), digests))
    assert len({(digest, serial) for digest, serial in zip(digests, serials)}) == 12
    assert sorted(set(serials)) == list(range(1, 13))


def test_v13_database_gains_the_map_and_keeps_its_data(tmp_path):
    path = tmp_path/'test.sqlite3'
    storage = Storage(path)
    key = storage.guard_pseudonym_key('one')
    with storage.connect() as db:
        db.execute('DROP TABLE guard_pseudonym_map')
        db.execute('PRAGMA user_version=13')
    storage = Storage(path)
    assert storage.guard_pseudonym_key('one') == key
    assert issue(storage, 'one', 'phone', b'a') == 1
    with storage.connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 14


def test_each_kind_has_a_short_readable_label():
    parts = [Part('A1', '홍길동', '이름'), Part('A2', '010-1234-5678'), Part('A3', 'user@example.com'),
             Part('A4', '900101-1234567'), Part('A5', 'qwerty', '아이디'), Part('A6', '김철수', '이름')]
    assert labels(parts) == ['[인물_01]', '[전화_01]', '[이메일_01]', '[식별번호_01]', '[ID_01]', '[인물_02]']


@pytest.mark.parametrize('field,values', [
    ('', ['010-1234-5678', '010 1234 5678', '01012345678', '+82 10-1234-5678', '+82-10-1234-5678']),
    ('', ['User@Example.com', 'user@example.com']),
    ('이름', ['홍 길동', ' 홍  길동 ']),
    ('아이디', ['ab 12', 'ab  12']),
    ('', ['900101-1234567', '9001011234567']),
])
def test_equivalent_spellings_share_one_label(field, values):
    assert len({text.strip() for text in labels([Part(str(n), value, field) for n, value in enumerate(values)])}) == 1


@pytest.mark.parametrize('text', [
    '이메일{}', '{}으로 연락주세요', '이메일{}으로 연락주세요', '담당자({})입니다', '이메일 {} 확인', '회신은 {}.', '{}, 010-1234-5678', '{}-담당', '"{}"', '메일은 {}입니다. 감사합니다.'])
def test_email_beside_korean_text_or_punctuation_shares_one_label(text):
    mail = 'kim.dev@example.co.kr'
    alone, sentence = labels([Part('L1', mail), Part('L2', text.format(mail))])
    assert (alone, sentence.replace('010-1234-5678', '[전화_01]')) == ('[이메일_01]', text.format('[이메일_01]').replace('010-1234-5678', '[전화_01]'))
    # Every way of hiding the value finds it, not only numbered labels.
    assert guard([Part('L1', text.format(mail))], GuardOptions())['parts'][0]['text'].startswith(text.format('[이메일]')[:6])


@pytest.mark.parametrize('text', ['kim.dev@example.com9', 'kim.dev@example.com_x', 'pkg@1.2.0-rc.1', '아이콘icon@2x으로', '가격@문의', 'kim@example'])
def test_text_that_only_resembles_an_address_is_kept(text):
    assert labels([Part('L1', text)]) == [text]


def test_labels_are_numbered_in_reading_order():
    assert labels([Part('L1', '010-1111-2222 다음 010-3333-4444')]) == ['[전화_01] 다음 [전화_02]']


def test_replace_fails_closed_without_a_key_or_numbering():
    for arguments in [(), (b'test-only-key',), (None, numbering())]:
        with pytest.raises(ValueError):
            guard([Part('A1', '홍길동', '이름')], REPLACE, *arguments)


def test_two_files_share_labels_and_the_database_never_holds_the_values(tmp_path):
    store = store_at(tmp_path/'ws')
    first = store.import_file('one', 'a.csv', '이름,전화번호\n홍길동,010-1234-5678'.encode())
    second = store.import_file('one', 'b.txt', '이름: 홍길동\n연락은 01012345678 번호로'.encode())
    assert '| [인물_01] | [전화_01] |' in store.read('one', first['id'])['content']
    assert store.read('one', second['id'])['content'] == '이름: [인물_01]\n연락은 [전화_01] 번호로'
    with store.storage.connect() as db:
        dump = '\n'.join(db.iterdump())
        stored = b''.join(bytes(row[0]) for row in db.execute('SELECT digest FROM guard_pseudonym_map'))
    for value in ['홍길동', '010-1234-5678', '01012345678']:
        assert value not in dump and value.encode() not in stored
        assert hashlib.sha256(value.encode()).hexdigest() not in dump


def test_custom_terms_are_hidden_in_ordinary_sentences_longest_first():
    options = GuardOptions(privacy_mode='replace', custom_terms=['가나다', '가나다상사', '김담당'])
    text = '김담당 님이 가나다상사와 가나다 지점을 방문했습니다.'
    assert labels([Part('L1', text)], options) == ['[인물_01] 님이 [인물_02]와 [인물_03] 지점을 방문했습니다.']
    named = [Part('L1', '김담당 확인'), Part('A1', '김담당', '이름')]
    assert labels(named, options) == ['[인물_01] 확인', '[인물_01]']


def test_custom_terms_follow_the_selected_privacy_mode_and_never_enter_reports():
    parts = [Part('L1', '고객 가나다상사 방문')]
    for options, expected in [({'privacy_mode': 'partial'}, '고객 가***사 방문'), ({'privacy_mode': 'raw'}, parts[0].text),
                              ({}, '고객 [이름] 방문')]:
        result = guard(parts, GuardOptions(custom_terms=['가나다상사'], **options))
        assert result['parts'][0]['text'] == expected
        assert '가나다상사' not in json.dumps(result['findings'], ensure_ascii=False)


def test_custom_terms_are_literal_text_and_ignore_letter_case_and_spacing():
    options = GuardOptions(custom_terms=['A.C (주)', 'Acme Korea'])
    result = guard([Part('L1', 'AxC (주) / A.C (주) / ACME  korea')], options)
    assert result['parts'][0]['text'] == 'AxC (주) / [이름] / [이름]'


def test_custom_terms_are_normalized_and_bounded():
    assert GuardOptions(custom_terms=[' 나 ', '가  다', '나']).custom_terms == ['가 다', '나']
    for invalid in [['   '], ['가'*61], ['가', ''], [str(n) for n in range(101)]]:
        with pytest.raises(ValidationError):
            GuardOptions(custom_terms=invalid)


def test_unused_terms_keep_the_fingerprint_and_changed_terms_invalidate_it():
    legacy = {'level': 'medium', 'fields': []}
    expected = hashlib.sha256((RULE_VERSION+json.dumps(legacy, separators=(',', ':'))).encode()).hexdigest()
    assert fingerprint(GuardOptions(**legacy)) == expected == fingerprint(GuardOptions(**legacy, custom_terms=[]))
    assert fingerprint(GuardOptions(custom_terms=['가', '나'])) == fingerprint(GuardOptions(custom_terms=['나', '가']))
    assert fingerprint(GuardOptions(custom_terms=['가'])) != fingerprint(GuardOptions())


def test_terms_persist_as_settings_and_changing_them_requires_reattachment(tmp_path):
    base = '/api/projects/one'
    with TestClient(create_app(tmp_path/'ws')) as client:
        client.post('/api/projects', json={'name': 'one'})
        saved = {'privacy_mode': 'replace', 'custom_terms': ['김담당']}
        assert client.put(base+'/guard', json=saved).status_code == 200
        identity = client.post(base+'/materials?filename=a.txt', content='김담당 확인'.encode()).json()['id']
        assert client.get(base+'/materials/'+identity).json()['content'] == '[인물_01] 확인'
        assert client.put(base+'/guard', json={'custom_terms': ['가'*61]}).status_code == 422
    with TestClient(create_app(tmp_path/'ws')) as client:
        assert client.get(base+'/guard').json()['custom_terms'] == ['김담당']
        assert not client.get(base+'/materials').json()['materials'][0]['stale']
        client.put(base+'/guard', json={'privacy_mode': 'replace', 'custom_terms': ['김담당', '가나다상사']})
        assert client.get(base+'/materials').json()['materials'][0]['stale']
        assert client.get(base+'/materials/'+identity).status_code == 200
        assert client.post(base+'/commands', json={'text': 'x', 'material_ids': [identity]}).status_code == 400
