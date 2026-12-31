import io
import json
import re
import socket
import zipfile
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.models.schemas import AgentResult
from app.core.data_guard import guard, Part, GuardOptions, FieldRule
from app.core.material_extract import extract, MAX_BYTES


def test_local_detectors_and_audit_do_not_keep_secrets(monkeypatch):
    def forbidden(*args, **kwargs): raise AssertionError('Network is forbidden')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    values=['AKIA'+'A'*16, 'ghp_'+'B'*36, 'example-password-987', 'dbuser:example-pass']
    parts=[Part('L1',values[0]),Part('L2',values[1]),Part('L3','password='+values[2]),Part('L4','postgres://'+values[3]+'@localhost/demo')]
    report=guard(parts,GuardOptions())
    serialized=json.dumps(report)
    assert all(value not in serialized for value in values)
    assert len(report['findings'])>=4
    assert report['status']=='ready'


TOKEN='aB3dE5gH7jK9mN1pQ3sT5vX7zA9cD1fG3hJ5kL7n'
CREDENTIALS={'aws':'AKIA'+'QWERTYUIOPASDFGH','github':'ghp_'+TOKEN[:36],'gitlab':'glpat-'+TOKEN[:20],'jwt':'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.'+TOKEN,
             'openai':'sk-'+TOKEN[:20]+'T3BlbkFJ'+TOKEN[:20],'slack':'xoxb-123456789012-'+TOKEN[:24].lower(),'stripe':'sk_live_'+TOKEN[:24],
             'postgres':'postgres://dbuser:dummy-pass@db','redis':'redis://:dummy-pass@cache',
             'phone':'010-1234-5678','identity':'900101-1234567'}


@pytest.mark.parametrize('kind',CREDENTIALS)
@pytest.mark.parametrize('text',['{}','{} 확인','접속{}','{}으로 접속','접속{}으로','접속({})입니다','접속은 {}.'])
def test_values_are_found_directly_beside_korean_text(kind,text):
    # Python counts Korean letters as word characters, which can hide a value from ASCII-minded boundaries.
    value=CREDENTIALS[kind]
    result=guard([Part('L1',text.format(value))],GuardOptions())['parts'][0]['text']
    assert not any(secret in result for secret in ('dbuser','dummy-pass',value))
    assert result.startswith(text.partition('{}')[0]) and result.endswith(text.partition('{}')[2])


@pytest.mark.parametrize('level',['strong','medium','low','allow'])
def test_strengths_and_korean_fields(level):
    parts=[Part('R2C1','홍길동','이름'),Part('R2C2','010-1234-2324','휴대폰'),
           Part('R2C3','dkwm12345','아이디'),Part('R2C4','900101-1234567'),Part('L1','password=dummy-pass')]
    report=guard(parts,GuardOptions(level=level))
    text='\n'.join(p['text'] for p in report['parts'])
    if level=='medium': assert all(value in text for value in ['홍*동','010-****-2324','dkwm*****'])
    if level=='strong': assert '홍길동' not in text and '2324' not in text
    if level in ('low','allow'): assert '홍길동' in text and '010-1234-2324' in text
    assert ('dummy-pass' in text)==(level=='allow')
    assert ('900101-1234567' in text)==(level=='allow')
    assert 'dummy-pass' not in json.dumps(report['findings'])


def test_custom_fields_labeled_text_and_whole_private_key_block():
    result=guard([Part('L1','담당자: 홍길동')],GuardOptions(level='medium',fields=[FieldRule(field='담당자',kind='name')]))
    assert result['parts'][0]['text']=='담당자: 홍*동'
    parts=[Part('L1','-----BEGIN OPENSSH PRIVATE KEY-----'),Part('L2','dummy payload')]
    for level in ('strong','medium','low'):
        report=guard(parts,GuardOptions(level=level))
        assert report['status']=='blocked' and report['parts']==[]
    assert guard(parts,GuardOptions(level='allow'))['parts'][1]['text']=='dummy payload'


@pytest.mark.parametrize('suffix',['.csv','.xlsx','.docx','.pptx'])
def test_office_tables_use_headers_without_original_file_names(suffix):
    stream=io.BytesIO()
    if suffix=='.csv': stream.write('이름,휴대폰\n홍길동,010-1234-2324'.encode())
    elif suffix=='.xlsx':
        from openpyxl import Workbook
        book=Workbook();sheet=book.active;sheet.append(['이름','휴대폰']);sheet.append(['홍길동','010-1234-2324']);sheet.append(['=1+1',None]);book.save(stream)
    elif suffix=='.docx':
        from docx import Document
        doc=Document();table=doc.add_table(rows=2,cols=2)
        for row,values in zip(table.rows,[['이름','휴대폰'],['홍길동','010-1234-2324']]):
            for cell,value in zip(row.cells,values): cell.text=value
        doc.save(stream)
    else:
        from pptx import Presentation
        from pptx.util import Inches
        deck=Presentation();slide=deck.slides.add_slide(deck.slide_layouts[6]);table=slide.shapes.add_table(2,2,0,0, Inches(5),Inches(2)).table
        for r,values in enumerate([['이름','휴대폰'],['홍길동','010-1234-2324']]):
            for c,value in enumerate(values): table.cell(r,c).text=value
        deck.save(stream)
    parts,omissions=extract('홍길동'+suffix,stream.getvalue())
    report=guard(parts,GuardOptions(level='medium'))
    text=json.dumps(report,ensure_ascii=False)
    assert '홍*동' in text and '010-****-2324' in text and '홍길동' not in text
    if suffix!='.csv': assert omissions


def test_extract_fails_closed_for_unsupported_malformed_and_entities():
    for name,content in [('a.pdf',b'abc'),('a.txt',b'\xff'),('a.docx',b'not zip'),('a.txt',b'x'*(MAX_BYTES+1))]:
        with pytest.raises(ValueError): extract(name,content)
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive: archive.writestr('document.xml',b'<!DOCTYPE fake>')
    with pytest.raises(ValueError): extract('a.docx',stream.getvalue())


@pytest.mark.parametrize('encoding,bom', [('utf-16-le', b'\xff\xfe'), ('utf-16-be', b'\xfe\xff')])
@pytest.mark.parametrize('declaration', ['', '<!DOCTYPE metadata>', '<!ENTITY secret "value">'])
def test_utf16_office_xml_preserves_text_and_still_rejects_entities(encoding, bom, declaration):
    from openpyxl import Workbook
    book = Workbook()
    book.active.append(['Item', 'Value'])
    book.active.append(['Aurora', 17])
    stream = io.BytesIO()
    book.save(stream)
    xml = '<?xml version="1.0" encoding="UTF-16"?>'+declaration+'<metadata>한글</metadata>'
    with zipfile.ZipFile(stream, 'a') as archive:
        archive.writestr('customXml/item1.xml', bom+xml.encode(encoding))
    if declaration:
        with pytest.raises(ValueError):
            extract('fixture.xlsx', stream.getvalue())
    else:
        parts, _ = extract('fixture.xlsx', stream.getvalue())
        assert [p.text for p in parts] == ['Item', 'Value', 'Aurora', '17']


class Recorder:
    def __init__(self): self.contexts=[]
    async def run(self, context):
        self.contexts.append(context)
        return AgentResult(adapter='mock',output='done')


def test_upload_run_audit_restart_policy_change_and_project_scope(tmp_path):
    agent=Recorder();root=tmp_path/'workspaces'
    with TestClient(create_app(root,agent)) as client:
        for name in ('one','two'): client.post('/api/projects',json={'name':name})
        base='/api/projects/one'
        client.put(base+'/guard',json={'level':'medium'})
        response=client.post(base+'/materials',params={'filename':'홍길동.csv','test_data':True},content='이름,비밀번호\n홍길동,dummy-pass'.encode())
        assert response.status_code==201,response.text
        material=response.json();identity=material['id']
        assert material['test_data'] and 'dummy-pass' not in response.text and '홍길동' not in response.text
        assert client.get('/api/projects/two/materials/'+identity).status_code==404
        result=client.post(base+'/commands',json={'text':'요약','task':'검증','material_ids':[identity]})
        assert result.status_code==200,result.text
        assert '홍*동' in agent.contexts[-1].files[0].content
        assert 'dummy-pass' not in agent.contexts[-1].model_dump_json()
        run_id=result.json()['run_id'];audit=client.get(base+'/runs/'+run_id).json()['metadata']['guard']
        assert audit['state']=='dispatch_attempted' and audit['materials'][0]['id']==identity
        client.put(base+'/guard',json={'level':'strong'})
        assert client.get(base+'/materials').json()['materials'][0]['stale']
        assert client.post(base+'/commands',json={'text':'again','material_ids':[identity]}).status_code==400
        private=client.post(base+'/materials?filename=key.txt',content=b'-----BEGIN PRIVATE KEY-----\nfake').json()
        assert private['status']=='blocked'
        assert client.post(base+'/commands',json={'text':'again','material_ids':[private['id']]}).status_code==400
        client.put(base+'/guard',json={'level':'allow'})
        raw=client.post(base+'/materials?filename=test.txt',content=b'password=dummy-pass').json()
        assert raw['findings'][0]['action']=='raw'
        assert 'dummy-pass' in client.get(base+'/materials/'+raw['id']).json()['content']
        result=client.post(base+'/commands',json={'text':'allow','material_ids':[raw['id']]})
        assert result.status_code==200 and 'dummy-pass' in agent.contexts[-1].files[0].content
        assert client.post(base+'/materials?filename=x.txt',content=b'x'*(MAX_BYTES+1)).status_code==400
    with TestClient(create_app(root)) as client:
        assert client.get(base+'/guard').json()['level']=='allow'
        assert client.get(base+'/runs/'+run_id).json()['metadata']['guard']==audit
        client.delete(base+'/materials/'+identity)
        assert client.get(base+'/materials/'+identity).status_code==404


@pytest.mark.parametrize('client_name',['codex','claude'])
def test_both_native_adapters_receive_only_guarded_attachment(tmp_path,monkeypatch,client_name):
    from app.llm.cli import CliAdapter
    monkeypatch.setattr('app.core.orchestrator.executable',lambda *args:'unused')
    received=[]
    async def execute(self,prompt,*args):
        received.append(prompt);return AgentResult(adapter=client_name,output='done')
    monkeypatch.setattr(CliAdapter,'execute',execute)
    with TestClient(create_app(tmp_path/'workspaces')) as client:
        client.post('/api/projects',json={'name':'one'})
        base='/api/projects/one'
        identity=client.post(base+'/materials?filename=x.txt',content=b'password=dummy-pass').json()['id']
        response=client.post(base+'/commands',json={'text':'test','client':client_name,'material_ids':[identity]})
        assert response.status_code==200,response.text
        assert 'dummy-pass' not in received[0] and '[비밀값]' in received[0]


@pytest.mark.parametrize('prefix,separator', [('', ': '), ('\t  ', ' = '), ('\n\n  ', ':\n'), (' ' * 4000, ': '), ('\r\n  ', ':\r\n')])
def test_labeled_private_values_keep_masking_with_whitespace(prefix, separator):
    text = prefix + '담당자' + separator + '홍길동'
    options = GuardOptions(level='medium', fields=[FieldRule(field='담당자', kind='name')])
    result = guard([Part('L1', text)], options)
    assert result['parts'][0]['text'] == prefix + '담당자' + separator + '홍*동'


@pytest.mark.parametrize('text,expected', [
    ('담당자: 홍길동 / 이메일: kim@example.com / 연락처: 010-1234-5678', '담당자: [인물_01] / 이메일: [이메일_01] / 연락처: [전화_01]'),
    ('성명: 홍길동, 주민번호: 900101-1234567', '성명: [인물_01], 주민번호: [식별번호_01]'),
    ('이름: 홍길동  부서: 개발팀  직급: 과장', '이름: [인물_01]  부서: 개발팀  직급: 과장'),
    ('이름: 홍길동 부서: 개발팀', '이름: [인물_01] 부서: 개발팀'), ('부서: 영업팀 / 이름: 홍길동', '부서: 영업팀 / 이름: [인물_01]'),
    ('부서 영업팀 이름: 홍길동', '부서 영업팀 이름: [인물_01]'), ('1. 성명: 홍길동 (직급: 과장)', '1. 성명: [인물_01] (직급: 과장)'),
    ('담당자: 홍길동 / 010-1234-5678', '담당자: [인물_01] / [전화_01]'), ('이름: 홍길동(kim@example.com)', '이름: [인물_01]([이메일_01])'),
    ('아이디: hong_01 / 비밀번호: Qwer!1234', '아이디: [ID_01] / 비밀번호: [비밀값]'), ('주민번호: 900101-1234567 확인', '주민번호: [식별번호_01] 확인'),
    # Uncertain rests stay covered: an unknown word is no proof that the private value ended.
    ('이름: 홍 길동', '이름: [인물_01]'), ('비밀번호: ab, cd/ef gh', '비밀번호: [비밀값]'), ('주민번호: 900101-1234567 홍길동', '주민번호: [식별번호_01] [식별번호_02]'),
    ('postgres://app:dummy-pass@db.example.com:5432/main', 'postgres://[비밀값]@db.example.com:5432/main'),
])
def test_each_labeled_value_in_a_line_is_replaced_on_its_own(text, expected):
    serials = {}
    number = lambda kind, digest: serials.setdefault((kind, digest), 1+sum(k == kind for k, _ in serials))
    assert guard([Part('L1', text)], GuardOptions(privacy_mode='replace'), b'test-only-key', number)['parts'][0]['text'] == expected


@pytest.mark.parametrize('text', ['파일 이름: 보고서 최종본', '제품 이름: 무선 키보드', '파일이름: report', '담당자 확인 후 회신', '이름 표기 규칙', 'The host name: server-1'])
def test_words_that_only_contain_a_label_are_kept(text):
    assert guard([Part('L1', text)], GuardOptions())['parts'][0]['text'] == text


def test_whitespace_without_a_label_separator_finishes_promptly():
    import subprocess
    import sys

    script = (
        'from app.core.data_guard import guard, Part, GuardOptions\n'
        'text = " " * 16000 + "X"\n'
        'result = guard([Part("L1", text)], GuardOptions())\n'
        'if result["parts"][0]["text"] != text: raise RuntimeError("Unexpected masking")\n'
    )
    result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr


def test_csv_cell_with_leading_carriage_return_keeps_private_label_masking():
    parts, _ = extract('fixture.csv', 'description\n"\r이름: 홍길동"\n'.encode('utf-8'))
    result = guard(parts, GuardOptions())
    assert result['parts'][-1]['text'] == '\r이름: [이름]'


# When a real miss or a wrongly covered text turns up, add it here first and then one word or pattern in data_guard.
CAUGHT = {
    'phone': ['010.1234.5678', '010 - 1234 - 5678', '010/1234/5678', '010·1234·5678', '010_1234_5678', '010 -- 1234 -- 5678', '010 ..... 1234 ..... 5678', '010,1234,5678', '010|1234|5678', '010-123-4567', '01012345678', '(010) 1234-5678', '(02) 123-4567', '031)123-4567', '070-1234-5678', '+82-10-1234-5678', '+82 (0)10-1234-5678',
              '2024-01-02 010-1234-5678', '2024.01.02 070 1234 5678', '접속(010-1234-5678)입니다', '1. 010-1234-5678 2건'],
    'identity': ['900101 - 1234567', '900101.1234567', '900101/1234567', '계좌: 110-123-456789', '입금계좌: 110-123-456789', '급여계좌 : 3333-01-1234567', '환불 계좌번호는 1002-123-456789 입니다',
                 '계좌번호 110-123-456789', '증권계좌 1234-5678', '계좌 123-45-67890', '국민은행 110-123-456789', '카카오뱅크 3333-01-1234567',
                 '신한 110-123-456789', '우리 1002-123-456789', '국민 123456-01-123456', '농협 301-1234-5678-91', '하나 123-456789-12345', '기업 123-456789-01-234', '카카오 3333-01-1234567',
                 '카드번호: 1234567890123456', '법인카드 1234 5678 9012 3456', '카드번호는 1234.5678.9012.3456 입니다', '신용카드 : 3782-822463-10005', '4111111111111111 결제', '5555 5555 5555 4444', '378282246310005 승인'],
    'secret': ['비번: Hello@3135', '패스워드: Hello@3135', 'PW: Hello@3135', 'pw=Hello@3135', 'DB_PW=ora#cle1', 'Wi-Fi PW : guest2024!', '비밀번호 Hello@3135', '비밀번호는 Hello@3135 입니다', '초기 비번은 abcd1234!', '초기 비번은abcd1234!', '비밀번호Hello@3135',
               '임시 패스워드 Qwer1234', 'password is Hello@3135', '관리자 비밀번호=Hello@3135'],
    'user_id': ['아이디 hong_gd', '아이디hong_gd', '로그인 ID: hong_gd', '사용자 ID hong_gd', '계정: admin', '관리자 계정 admin01로 접속', '서버 접속 계정은 deploy_user 입니다'],
}
KEPT = ['주문번호 20261231-000123', '접수번호 2024-12-000123', '사업자번호 123-45-67890', '항목 010, 011, 012', 'ISBN 978-89-1234-567-8', '은행 20240102 방문', '계좌 1000000원 이체', '계좌 3개', '카드 결제 3건 120,000원', '카드 2024-12-31 10:30 승인', '카드뉴스 20241231', '연도 2021 2022 2023 2024', '매출 4500 4700 5100 5300', '추적번호 4111111111111112', '비율 0.4111111111111111', '송장 1234-5678-9012', '서버 192.168.0.10', '금액 010,000,000원', '합계 1,900,101,123원', '2024-01-02 09:00~18:00', '버전 10.0.26300', '기간 24.01.02~24.12.31 3회', '| 02 | 1234 | 5678 |',
        '비밀번호 변경 안내', 'passwordField2 추가', '아이디SSO 통합', '비밀번호는 8자 이상 입력하세요', '비밀번호 8~16자리', '비밀번호는 90일마다 변경', '패스워드 정책 v2.1 배포', '암호 AES-256 적용', 'password required', '계좌 이체 한도 5,000,000원',
        '계좌 개설일 2024-01-02', '은행 2024-01-02 10:00 방문', '은행 2024-01-02 2024-03-04 거래', '작업 ID: CODAST-WF-01', 'ID 중복 확인', 'id: str', 'User ID is required', '아이디는 SSO로 통합', '아이디 찾기 메뉴',
        '계정과목: ABC100', '사용자 계정 3개', '계정 관리자 문의', '입력 token 1234', 'user guide 2024']


def covered(text, field=''):
    serials = {}
    report = guard([Part('본문', text, field)], GuardOptions(privacy_mode='replace'), b'key', lambda kind, digest: serials.setdefault((kind, digest), len(serials)+1))
    return report['parts'][0]['text'], [item['kind'] for item in report['findings']]


@pytest.mark.parametrize('kind,text', [(kind, text) for kind, texts in CAUGHT.items() for text in texts])
def test_values_are_found_by_their_shape_or_the_word_before_them(kind, text):
    guarded, kinds = covered(text)
    assert kinds == [kind] and not re.search(r'\d{4}|Hello|hong|admin0|deploy|ora#', re.sub(r'2024.01.02', '', guarded))


@pytest.mark.parametrize('text', KEPT)
def test_text_that_only_resembles_a_value_is_kept(text):
    assert covered(text) == (text, [])


@pytest.mark.parametrize('text', ['신한 11012345678901', '신한은행11012345678901', '국민) 12345601123456', '우리: 1002123456789', '하나(12345678901234)', '토스 1000-1234-5678', '토스뱅크 | 100012345678', 'NH투자증권 12345678901',
    '11012345678901 신한은행', '110123456789(농협)', '새마을금고 1234567890123', '우체국 12345678901234', 'SC제일 12345678901', 'K뱅크 100123456789', '부산은행 1234567890123', 'IBK 12345678901234', 'iM뱅크 12345678901'])
def test_a_long_number_beside_a_bank_name_is_an_account(text):
    guarded, kinds = covered(text)
    assert kinds == ['identity'] and not re.search(r'\d{3}', guarded.replace('식별번호_01', '')) and re.sub(r'[\d-]{10,}', '[식별번호_01]', text) == guarded


@pytest.mark.parametrize('text', ['부산 1234 5678 9012', '하나 1234567890원', '국민 1,234,567,890명', '제주 2024-12-31 10:30', '제주 202412311030', '기업 123-45-67890', '우리 12345678', '123456789012 우리 팀', '우체국택배 123456789012', '123456789012 우체국 택배', '신한 제3회 2024', '하나 10 20 30 40 50', '또하나 12345678901'])
def test_everyday_words_that_are_also_bank_names_do_not_cover_other_numbers(text):
    assert covered(text) == (text, [])


def test_a_phone_beside_a_bank_name_stays_a_phone():
    assert [covered(text)[1] for text in ('부산 051-123-4567', '국민 01012345678', '우리은행 02-1234-5678')] == [['phone']]*3


def test_every_hyphenated_form_in_the_official_account_list_is_found():
    # Main banks in the KFTC CMS account number list of 2026-12-07, with the check digit on its own and joined to the group before it.
    forms = """3-2-5-1 3-2-6 3-7-1-3 3-8-3 3-2-6-1 3-2-7 3-6-2-2-1 3-6-2-3 3-2-4-2-1 3-2-4-3 4-2-7-1 4-2-8 4-2-5-1 4-2-6 3-3-4 3-4-4 3-6-3 3-9-2 3-4-4-1-1 3-4-4-2
        6-2-5-1 6-2-6 3-4-4-2-1 3-4-4-3 4-3-6 3-2-9 3-8-1 3-3-7-1 3-3-8 3-2-7-1 3-2-8 3-3-6 2-3-4-4 3-4-3-4 4-2-7 4-2-6-1 4-8-1 5-2-5-1 5-2-6 5-2-6-1 5-2-7
        3-3-5-1 6-6-1 1-11-1 3-2-2-6-1 3-2-2-7""".split()
    for form in forms:
        digits, number = iter('3141592653589793'), []
        for size in map(int, form.split('-')):
            number.append(''.join(next(digits) for _ in range(size)))
        number = '-'.join(number)
        # Ten digits or fewer also fit business and document numbers, so those need the word.
        text = number+' 입금' if sum(map(str.isdigit, number)) > 10 else '계좌 '+number+' 입금'
        assert covered(text)[1] == ['identity'], form


def test_an_id_label_counts_only_beside_a_password():
    assert covered('ID: hong_gd / PW: Hello@3135') == ('ID: [ID_01] / PW: [비밀값]', ['user_id', 'secret'])
    assert covered('ID : hong_gd\nPW : Hello@3135')[0] == 'ID : [ID_01]\nPW : [비밀값]'
    assert covered('접속 ID/PW: hong_gd/Hello@3135')[0] == '접속 ID/PW: [비밀값]'
    assert covered('작업 ID: hong_gd\n담당 부서 확인')[1] == []


def test_columns_named_by_the_same_words_are_covered_when_the_value_fits():
    assert [covered(value, field)[1] for value, field in (('1234567890123456', '법인카드'), ('110-123-456789', '입금 계좌'), ('110-123-456789', '은행'), ('Hello@3135', 'DB PW'), ('admin01', '접속 계정'))] == [['identity'], ['identity'], ['identity'], ['secret'], ['user_id']]
    assert [covered(value, field)[1] for value, field in (('국민은행', '은행'), ('복리후생비', '계정'), ('1,234', '입력 token'))] == [[], [], []]


def test_different_separators_share_one_label():
    assert covered('010.1234.5678, 010-1234-5678')[0] == '[전화_01], [전화_01]'
    assert covered('900101-1234567, 900101.1234567')[0] == '[식별번호_01], [식별번호_01]'
