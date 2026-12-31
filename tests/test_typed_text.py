"""Text typed into the app passes the project's protection settings before it is stored or sent."""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.data_guard import GuardOptions, Part, guard
from app.main import create_app
from tests.test_data_guard import CAUGHT, KEPT, covered

PHONE, KEY = '010-1234-5678', '-----BEGIN RSA PRIVATE KEY-----'
# Seen in code and everyday requests: a field name in front of something that is no value.
ORDINARY = ['def login(password: str, token: str = None):', 'const token = getToken(user.id)', 'api_key=os.environ["API_KEY"]', 'password: string;', '담당자: 개발팀', 'password: 필수 입력입니다',
            '{ id: string, password: string }', 'username: form.username', 'token = tokens[0]', 'secret=${DB_SECRET_1}', 'password = get_password1(user)', '연락처: 고객센터로 안내', '이메일: 필수, 비밀번호: 선택',
            'if token != previous: raise', '이 함수 왜 느린지 봐줘', '이름: 필드를 추가해줘']


def typed(text, **options):
    serials = {}
    report = guard([Part('본문', text)], GuardOptions(privacy_mode='replace', **options), b'key', lambda kind, digest: serials.setdefault((kind, digest), len(serials)+1), typed=True)
    return report['parts'][0]['text'], [item['kind'] for item in report['findings']]


@pytest.mark.parametrize('text', [text for texts in CAUGHT.values() for text in texts])
def test_typed_text_is_covered_like_an_attachment(text):
    assert typed(text) == covered(text)


@pytest.mark.parametrize('text', KEPT + ORDINARY)
def test_code_and_ordinary_requests_are_not_held(text):
    assert typed(text) == (text, [])


@pytest.mark.parametrize('text,expected', [
    ('password = "test1234" 이 부분 바꿔줘', 'password = "[비밀값]" 이 부분 바꿔줘'),
    ('login(password=abcd1234)', 'login(password=[비밀값])'),
    ('담당자: 홍길동 에게 전달', '담당자: [인물_01] 에게 전달'),
    ('계좌: 110-123-456789 로 송금 안내문 써줘', '계좌: [식별번호_01] 로 송금 안내문 써줘'),
    ('여권번호: M123A4567 확인', '여권번호: [식별번호_01] 확인'),
])
def test_only_the_value_is_replaced_and_the_request_stays_readable(text, expected):
    assert typed(text)[0] == expected


def test_registered_words_are_covered_in_typed_text():
    assert typed('가나다상사 담당 화면 고쳐줘', custom_terms=['가나다상사'])[0] == '[인물_01] 담당 화면 고쳐줘'


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path/'workspaces')) as client:
        client.post('/api/projects', json={'name': 'one'})
        client.put('/api/projects/one/guard', json={'privacy_mode': 'replace'})
        yield client


def stored(tmp_path):
    return b''.join(path.read_bytes() for path in Path(tmp_path).rglob('*sqlite3*') if path.is_file())


def chat(client, text, choice=None):
    return client.post('/api/projects/one/chat', json={'text': text, 'action': 'run', 'client': 'mock', 'task': '환불'},
                       headers={'X-Sensitive-Text': choice} if choice else {})


def test_a_chat_with_a_phone_number_is_held_before_it_is_stored_or_sent(client, tmp_path):
    response = chat(client, '고객 '+PHONE+' 환불 문구 써줘')
    assert response.status_code == 403
    assert response.json()['sensitive'] == {'findings': [{'kind': 'phone', 'count': 1}], 'text': {'text': '고객 [전화_01] 환불 문구 써줘'}, 'blocked': False}
    assert client.get('/api/projects/one/runs').json()['runs'] == []
    assert client.get('/api/projects/one/messages').json()['messages'] == []
    assert PHONE not in response.text and PHONE.encode() not in stored(tmp_path)


def test_the_masked_text_is_what_gets_stored_and_sent(client, tmp_path):
    run = chat(client, '고객 '+PHONE+' 환불 문구 써줘', 'mask').json()['run_id']
    while (record := client.get('/api/projects/one/runs/'+run).json())['status'] == 'running': pass
    assert 'Task: 고객 [전화_01] 환불 문구 써줘' in record['output']
    assert client.get('/api/projects/one/messages').json()['messages'][0]['text'] == '고객 [전화_01] 환불 문구 써줘'
    assert PHONE.encode() not in stored(tmp_path)


def test_the_person_may_send_it_unchanged_except_for_a_private_key(client):
    assert chat(client, PHONE+' 형식 검사 추가', 'send').status_code == 200
    for choice in (None, 'mask', 'send'):
        response = chat(client, KEY+' 이 키로 접속해줘', choice)
        assert response.status_code == 403 and response.json()['sensitive']['blocked'] and response.json()['sensitive']['text'] == {}


def test_an_agent_prefix_and_ordinary_text_pass_through(client):
    assert chat(client, '로그인 화면 고쳐줘').status_code == 200
    assert chat(client, '@codex '+PHONE).json()['sensitive']['text'] == {'text': '@codex [전화_01]'}


def test_settings_that_leave_information_alone_also_apply_to_typed_text(client):
    client.put('/api/projects/one/guard', json={'privacy_mode': 'raw'})
    assert chat(client, PHONE).status_code == 200
    assert chat(client, '비밀번호: Hello@3135').status_code == 403
    client.put('/api/projects/one/guard', json={'privacy_mode': 'raw', 'level': 'allow'})
    assert chat(client, '비밀번호: Hello@3135').status_code == 200


def test_masking_that_no_longer_fits_and_a_failing_check_send_nothing(client, monkeypatch):
    response = chat(client, 'a@b.co '*1140, 'mask')
    assert response.status_code == 400 and '한도' in response.json()['detail']
    monkeypatch.setattr('app.core.materials.guard', lambda *args, **kwargs: 1/0)
    response = chat(client, '로그인 화면 고쳐줘')
    assert response.status_code == 400 and '보내지 않았습니다' in response.json()['detail']
    assert client.get('/api/projects/one/runs').json()['runs'] == []


ID = 'a'*32
@pytest.mark.parametrize('path,body,fields', [
    ('messages', {}, ['text']),
    ('commands', {}, ['text']),
    ('runs/'+ID+'/reply', {'request_id': 'r'}, ['answer']),
    ('work-items', {'title': '환불'}, ['title', 'goal', 'done_criteria']),
    ('work-items/'+ID+'/runs', {'expected_revision': 1, 'request_id': 'r'}, ['text']),
    ('workflows/'+ID, {'connection_id': ID, 'expected_revision': 1, 'action': 'run'}, ['instruction', 'comment']),
    ('workflows/'+ID+'/parallel', {'connection_id': ID, 'expected_revision': 1, 'action': 'retry', 'role': 0}, ['comment']),
])
def test_every_place_that_accepts_typed_text_is_checked(client, path, body, fields):
    response = client.post('/api/projects/one/'+path, json={**body, **{field: '고객 '+PHONE for field in fields}})
    assert response.status_code == 403
    assert response.json()['sensitive']['text'] == dict.fromkeys(fields, '고객 [전화_01]')
    assert response.json()['sensitive']['findings'] == [{'kind': 'phone', 'count': len(fields)}]
