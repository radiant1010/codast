from tests.schema_helpers import remove_work_item_schema
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.core.data_guard import GuardOptions, Part, guard
from app.core.storage import Storage
from app.main import create_app
from app.models.schemas import AgentResult
from tests.test_pseudonyms import numbering


@pytest.mark.parametrize('mode', ['replace', 'partial', 'raw'])
def test_privacy_modes_are_independent_from_secret_protection(mode):
    options = GuardOptions(privacy_mode=mode)
    result = guard([Part('A1', 'qwerty', '아이디'), Part('A2', 'password=dummy-pass'),
                    Part('A3', '900101-1234567')], options, b'test-only-key', numbering())
    values = [p['text'] for p in result['parts']]
    if mode == 'replace': assert values[0] == '[ID_01]' and values[2] == '[식별번호_01]'
    elif mode == 'partial': assert values[0] == 'qwe***' and values[2] == '900101-1******'
    else: assert values[0] == 'qwerty' and values[2] == '900101-1234567'
    assert values[1] == 'password=[비밀값]'
    private = guard([Part('A1', '-----BEGIN PRIVATE KEY-----')], options, b'test-only-key', numbering())
    assert private['status'] == 'blocked' and private['parts'] == []
    assert 'qwerty' not in json.dumps(result['findings'])


def test_partial_short_values_and_overlapping_secret_take_precedence():
    parts = [Part(str(i), value, '이름') for i, value in enumerate(['a', 'ab', 'abc', 'abcdef'])]
    result = guard(parts, GuardOptions(privacy_mode='partial'))
    assert [p['text'] for p in result['parts']] == ['***', 'a***', 'a***', 'a***']
    result = guard([Part('A1', 'password=dummy-pass', '이름')], GuardOptions(privacy_mode='raw'))
    assert result['parts'][0]['text'] == '[비밀값]'


# Text as written -> text with 'partial', so each line shows the format of one kind.
PARTIAL = [
    ('고객 900101-1234567 확인', '고객 900101-1****** 확인'), ('고객 9001011234567 확인', '고객 9001011****** 확인'), ('외국인 900101 5234567', '외국인 900101 5******'),
    ('카드 4000-0012-3456-7899 승인', '카드 4000-****-****-7899 승인'), ('카드 4000 0012 3456 7899', '카드 4000 **** **** 7899'), ('카드 4000001234567899', '카드 4000********7899'),
    ('카드번호: 1234-5678-9012-3456', '카드번호: 1234-****-****-3456'), ('카드 3782-822463-10005', '카드 3782-******-*0005'), ('카드번호: 3056-930902-5904', '카드번호: 3056-******-5904'),
    ('입금계좌: 110-123-456789', '입금계좌: 110-***-***789'), ('입금계좌: 110123456789', '입금계좌: 110******789'), ('신한 1002-123-456789', '신한 100*-***-***789'),
    ('계좌: 1234567', '계좌: 123****'), ('운전면허번호: 11-12-345678-90', '운전면허번호: 11-1*-******-**'), ('여권번호: M123A4567', '여권번호: M12******'),
    ('메일 dev.kim@example.co.kr 회신', '메일 dev***@example.co.kr 회신'), ('메일 ab@x.co', '메일 a***@x.co'), ('메일 a@x.co', '메일 a***@x.co'), ('메일 abcd@x.co', '메일 ab***@x.co'),
    ('이름: 홍길동', '이름: 홍*동'), ('이름: 남궁민수', '이름: 남**수'), ('이름: 김철', '이름: 김*'), ('이름: Hong Gildong', '이름: H*** G***'), ('이름: 홍길동 / 김철', '이름: 홍*동 / 김*'),
    ('문의 010-1234-5678', '문의 010-****-5678'), ('문의 01012345678', '문의 010-****-5678'), ('문의 010 / 1234 / 5678', '문의 010-****-5678'), ('문의 02-123-5678', '문의 02-****-5678'),
    ('문의 (031) 1234-5678', '문의 031-****-5678'), ('문의 0507-1234-5678', '문의 0507-****-5678'), ('문의 +82 10-1234-5678', '문의 +82-10-****-5678'), ('문의 +82-(0)2-1234-5678', '문의 +82-2-****-5678'),
    ('연락처: 1588-1234', '연락처: 158*-****'), ('아이디: hong_gd', '아이디: hon***'), ('비밀번호: abcd1234!', '비밀번호: [비밀값]'),
]


@pytest.mark.parametrize('text,expected', PARTIAL)
def test_partial_keeps_the_format_of_each_kind(text, expected):
    assert guard([Part('L1', text)], GuardOptions(privacy_mode='partial'))['parts'][0]['text'] == expected


@pytest.mark.parametrize('field,value,expected', [
    ('아이디', 'ab', 'a***'), ('아이디', 'a', '***'), ('이름', '김', '*'), ('이름', '홍 길 동', '* * *'), ('이름', '홍_동', '*_*'), ('이름', '-', '-'), ('여권번호', 'A1', 'A*'), ('여권번호', '7', '*'),
    # A cell of the wrong shape must not show what follows the part it keeps.
    ('이메일', 'kim@내부 홍길동', 'kim@** ***'), ('이메일', 'kim.dev', 'kim.***'), ('계좌번호', '신한 110123456789 홍길동', '신한 1*********** ***'), ('연락처', '내선 12', '내선 **'),
])
def test_partial_always_hides_part_of_short_or_unusual_values(field, value, expected):
    assert guard([Part('A1', value, field)], GuardOptions(privacy_mode='partial'))['parts'][0]['text'] == expected


def test_replace_requires_key_and_same_value_is_stable_within_a_type():
    options = GuardOptions(privacy_mode='replace')
    parts = [Part('A1', 'qwerty', '아이디'), Part('B1', 'qwerty', '이름'), Part('C1', 'another', '이름'),
             Part('D1', 'qwerty', '이름')]
    with pytest.raises(ValueError): guard(parts, options)
    resolver = numbering()
    first = guard(parts, options, b'project-one-key', resolver)
    assert [p['text'] for p in first['parts']] == ['[ID_01]', '[인물_01]', '[인물_02]', '[인물_01]']
    assert first == guard(parts, options, b'project-one-key', resolver)
    # Another project's key maps the same value to an unrelated digest.
    assert guard(parts[:1], options, b'project-two-key', resolver)['parts'][0]['text'] == '[ID_02]'
    # Allowing secrets never overrides the explicitly selected privacy mode.
    allowed = guard(parts, GuardOptions(level='allow', privacy_mode='partial'))
    assert allowed['parts'][0]['text'] == 'qwe***'


class Recorder:
    def __init__(self): self.inputs = []
    async def run(self, context):
        self.inputs.append(context.model_dump_json())
        return AgentResult(adapter='mock', output='ok')


def test_restart_project_isolation_delivery_stale_and_private_key_not_exposed(tmp_path):
    root = tmp_path/'workspaces'
    agent = Recorder()
    base = '/api/projects/one'
    with TestClient(create_app(root, agent)) as client:
        outputs = []
        for name in ['one', 'two']:
            client.post('/api/projects', json={'name': name})
            endpoint = '/api/projects/'+name
            assert client.put(endpoint+'/guard', json={'privacy_mode': 'replace'}).status_code == 200
            response = client.post(endpoint+'/materials?filename=test.txt', content='아이디: qwerty'.encode())
            identity = response.json()['id']
            outputs.append(client.get(endpoint+'/materials/'+identity).json()['content'])
            if name == 'one': saved_id = identity
        # Numbers restart per project; only keyed digests tell the values apart.
        assert outputs == ['아이디: [ID_01]'] * 2
        with client.app.state.harness.storage.connect() as db:
            digests = {bytes(row[0]) for row in db.execute('SELECT digest FROM guard_pseudonym_map')}
        assert len(digests) == 2
        result = client.post(base+'/commands', json={'text': 'test', 'material_ids': [saved_id]})
        assert result.status_code == 200
        run_id = result.json()['run_id']
        assert 'qwerty' not in agent.inputs[0] and '[ID_01]' in agent.inputs[0]
    with TestClient(create_app(root, agent)) as client:
        response = client.post(base+'/materials?filename=second.txt', content='아이디: qwerty'.encode())
        assert client.get(base+'/materials/'+response.json()['id']).json()['content'] == outputs[0]
        storage = client.app.state.harness.storage
        key = storage.guard_pseudonym_key('one')
        public = client.get(base+'/guard').text + client.get(base+'/materials').text + client.get(base+'/runs/'+run_id).text
        assert key.hex() not in public and 'qwerty' not in public
        with storage.connect() as db:
            # No original-to-pseudonym mapping or unmasked value is persisted in this mode.
            dump = '\n'.join(db.iterdump())
            assert 'qwerty' not in dump
        assert client.put(base+'/guard', json={'privacy_mode': 'partial'}).status_code == 200
        assert client.post(base+'/commands', json={'text': 'test', 'material_ids': [saved_id]}).status_code == 400
        assert client.put(base+'/guard', json={'privacy_mode': 'unsupported'}).status_code == 422


def test_v9_migration_and_concurrent_key_creation(tmp_path):
    path = tmp_path/'test.sqlite3'
    storage = Storage(path)
    with storage.connect() as db:
        db.execute('DROP TABLE guard_pseudonym_keys')
        remove_work_item_schema(db)
        db.execute('PRAGMA user_version=9')
        db.execute('INSERT INTO guard_options VALUES (?,?)', ('one', '{"level":"medium","fields":[]}'))
    storage = Storage(path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        keys = list(pool.map(lambda _: storage.guard_pseudonym_key('one'), range(8)))
    assert len(set(keys)) == 1 and len(keys[0]) == 32
    with storage.connect() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 14
        assert json.loads(db.execute('SELECT options FROM guard_options').fetchone()[0])['level'] == 'medium'
        assert db.execute('SELECT COUNT(*) FROM guard_pseudonym_keys').fetchone()[0] == 1


def test_test_data_preference_persists_without_invalidating_materials(tmp_path):
    root = tmp_path/'workspaces'
    base = '/api/projects/one'
    with TestClient(create_app(root)) as client:
        client.post('/api/projects', json={'name': 'one'})
        client.put(base+'/guard', json={'privacy_mode': 'partial'})
        response = client.post(base+'/materials?filename=test.txt', content=b'password=dummy-pass')
        identity = response.json()['id']
        client.put(base+'/guard', json={'privacy_mode': 'partial', 'test_data': True})
        assert not client.get(base+'/materials').json()['materials'][0]['stale']
        assert not client.get(base+'/materials').json()['materials'][0]['test_data']
    with TestClient(create_app(root)) as client:
        assert client.get(base+'/guard').json()['test_data'] is True
        assert client.get(base+'/materials/'+identity).status_code == 200
