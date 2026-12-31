"""Pictures inside documents: masked with the text's labels, stored apart, linked, delivered and cleaned up."""
import asyncio
import io
import json
from pathlib import Path
import re

import pytest
from PIL import Image

from app.core import material_image_guard as image_guard
from app.core.data_guard import GuardOptions
from app.core.materials import Materials
from app.core.storage import Storage
from tests.test_image_guard import drawn, encoded, needs_model, seen
from tests.test_office_extraction import saved, workbook

PHONE, PERSON, MAIL, NUMBER = '010-1234-5678', '홍길동', 'user@example.com', '900101-1234567'


def scripted(lines, size=30, kind='PNG'):
    """A picture that carries its own text for the stand-in worker, so these tests need no OCR model."""
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text('ocr', json.dumps([[[40, 20+n*size*2, 700, 20+n*size*2+size], line, True] for n, line in enumerate(lines)]))
    return encoded(drawn(lines, size), kind, pnginfo=info)


def scripted_worker(pipe, model):
    pipe.send(('ready', None))
    while True:
        try: action, content, detail = pipe.recv()
        except EOFError: return
        try:
            if action == 'read':
                source = Image.open(io.BytesIO(content))
                if 'fail' in source.text: raise image_guard.ImageFailure(source.text['fail'])
                pipe.send(('ok', (source.size, [(tuple(box), text, ok) for box, text, ok in json.loads(source.text['ocr'])], 0)))
            else:
                pipe.send(('ok', image_guard._paint(image_guard._open(content, detail[0]), detail[2])))
        except image_guard.ImageFailure as exc: pipe.send((exc.reason, None))


def failing(reason):
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo(); info.add_text('fail', reason)
    return encoded(drawn([PHONE]), pnginfo=info)


@pytest.fixture
def scripted_ocr(monkeypatch):
    monkeypatch.setattr(image_guard, '_worker', scripted_worker)


@pytest.fixture
def store(tmp_path):
    store = Materials(Storage(tmp_path/'runtime'/'data.sqlite3'))
    store.configure('one', GuardOptions(privacy_mode='replace'))
    return store


def xlsx(*pictures, rows=(('항목', '연락처'), ('요청', PHONE)), chart=False):
    from openpyxl.chart import BarChart, Reference
    from openpyxl.drawing.image import Image as Picture
    book = workbook([['표지']], [list(row) for row in rows])
    sheet = book.worksheets[1]
    for number, content in enumerate(pictures):
        sheet.add_image(Picture(io.BytesIO(content)), f'D{2+number*20}')
    if chart:
        bars = BarChart(); bars.add_data(Reference(sheet, min_col=1, min_row=1, max_row=2)); sheet.add_chart(bars, 'H2')
    return saved(book)


def docx(*pictures):
    from docx import Document
    document = Document()
    document.add_paragraph('연락처: '+PHONE)
    for content in pictures: document.add_picture(io.BytesIO(content))
    document.add_paragraph('마지막 문단')
    return saved(document)


def pptx(*pictures):
    from pptx import Presentation
    from pptx.util import Inches
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(0, Inches(6), Inches(5), Inches(1)).text = '아래 글'
    for content in pictures: slide.shapes.add_picture(io.BytesIO(content), 0, Inches(2))
    slide.shapes.add_textbox(0, 0, Inches(5), Inches(1)).text = '연락처: '+PHONE
    return saved(deck)


OFFICE = {'x.xlsx': xlsx, 'x.docx': docx, 'x.pptx': pptx}


def files(store):
    return [path for path in store.storage.path.parent.rglob('*') if path.is_file() and '.codast-attachments' in path.parts]


def database(store):
    """Everything stored except random IDs, digests and microseconds, which match any four digits in about 4% of runs."""
    with store.storage.connect() as db:
        return re.sub(r'[0-9a-fA-F]{32,}|\.\d{6}(?=\+)', '', '\n'.join(db.iterdump()))


# Masking and linking --------------------------------------------------------

@needs_model
@pytest.mark.parametrize('name', OFFICE)
def test_picture_text_is_masked_with_the_labels_used_in_the_document(store, name):
    source = OFFICE[name](encoded(drawn(['주민번호 '+NUMBER, '전화번호 '+PHONE, MAIL, '배송 요청 안내'])))
    report = store.import_file('one', name, source)
    content = store.read('one', report['id'])['content']
    assert '[전화_01]' in content and PHONE not in content
    asset, = report['assets']
    assert content.count(f'](asset:{asset["id"]}.png)') == 1
    text = ' '.join(seen(files(store)[0].read_bytes()))
    # Reading the stored picture again finds the same label and none of the original values.
    assert '[전화_01]' in text and '[식별번호_01]' in text and '[이메일_01]' in text and '배송 요청 안내' in text
    assert not any(value in text for value in (NUMBER, PHONE, MAIL)) and not re.search(r'\d{4}-?\d{4}|@', text)
    assert not any(value in database(store) for value in (NUMBER, PHONE, MAIL))
    assert {(item['kind'], item['count']) for item in report['ocr_findings']} == {('identity', 1), ('phone', 1), ('email', 1)}


@needs_model
@pytest.mark.parametrize('name', ['x.docx', 'x.pdf'])
def test_address_on_the_same_line_as_korean_text_never_survives_in_the_picture(store, name):
    mail = 'kim.dev@example.co.kr'
    lines = [f'이메일 {mail}', f'{mail}으로 연락주세요', f'담당자({mail})입니다', f'회신은 {mail}.', f'문의: {mail}, lee@example.com', '배송 요청 안내']
    if name == 'x.docx':
        from docx import Document
        document = Document(); document.add_paragraph(f'본문 이메일{mail}으로 회신'); document.add_picture(io.BytesIO(encoded(drawn(lines))))
        source = saved(document)
    else:
        from tests.test_pdf_pages import joined, scanned, text_page
        source = joined(text_page(b'Mail '+mail.encode()+b' first'), scanned(*lines))
    report = store.import_file('one', name, source)
    content, (asset,) = store.read('one', report['id'])['content'], report['assets']
    text = ' '.join(seen(store.asset('one', report['id'], asset['id'])[1]))
    assert '[이메일_01]' in content and '[이메일_01]' in text and '[이메일_02]' in text and '배송 요청 안내' in text
    assert not any(value in content+text+database(store) for value in ('@example', 'kim.dev', 'lee@', 'example.co')) and '@' not in text
    # Five sightings of one address and one other address need exactly two numbers.
    assert [(item['kind'], item['count']) for item in report['ocr_findings']] == [('email', 6)]
    with store.storage.connect() as db:
        assert db.execute("SELECT count(*) FROM guard_pseudonym_map WHERE kind='email'").fetchone()[0] == 2


@needs_model
@pytest.mark.parametrize('look,kind', [({}, 'PNG'), ({'ink': '#d4d4d4', 'paper': '#1e1e1e', 'size': 16}, 'PNG'), ({'ink': '#d4d4d4', 'paper': '#1e1e1e', 'size': 18}, 'JPEG'),
                                       ({'size': 12, 'width': 520}, 'PNG'), ({'size': 14, 'paper': '#e5e7eb'}, 'JPEG')], ids=['light', 'dark', 'dark-jpeg', 'small', 'gray-jpeg'])
def test_no_value_can_be_read_again_from_saved_screens(store, look, kind):
    from docx import Document
    lines = ['성명: 홍길동, 주민번호: 900101-1234567', '아이디: hong_gd / 비밀번호: Summer$4609', '이름 홍길동 연락처 010-9876-5432', '고객명 홍길동 | 전화번호 010-9876-5432 | 지역 서울',
             '부서: 영업팀 / 직급: 과장', '회신은 kim.dev@example.co.kr으로 부탁드립니다', '주문번호 20261231-000123']
    options = {'quality': 75} if kind == 'JPEG' else {}
    document = Document(); document.add_paragraph('첨부 화면'); document.add_picture(io.BytesIO(encoded(drawn(lines, **look), kind, **options)))
    report = store.import_file('one', 'x.docx', saved(document))
    text = ''.join(' '.join(seen(store.asset('one', report['id'], report['assets'][0]['id'])[1])).split())
    assert not any(value in text+database(store) for value in ('홍길동', '900101', '1234567', 'hong', 'Summer', '4609', '9876', '5432', 'kim.dev', '@example')) and '@' not in text
    assert all(value in text for value in ('영업팀', '과장', '지역:서울', '20261231-000123')) and report['assets'][0]['unreadable'] == 0
    assert {(item['kind'], item['count']) for item in report['ocr_findings']} == {('name', 3), ('identity', 1), ('user_id', 1), ('secret', 1), ('phone', 2), ('email', 1)}


@pytest.mark.usefixtures('scripted_ocr')
@pytest.mark.parametrize('name,label', [('x.xlsx', '엑셀 시트 2 이미지 1 (D2)'), ('x.docx', '워드 문서 이미지 1'), ('x.pptx', 'PPT 슬라이드 1 이미지 1')])
def test_pictures_are_linked_at_their_place(store, name, label):
    report = store.import_file('one', name, OFFICE[name](scripted(['담당 '+PERSON, '전화 '+PHONE])))
    content, asset = store.read('one', report['id'])['content'], report['assets'][0]
    link = f'![{label}](asset:{asset["id"]}.png)'
    assert link in content
    if name != 'x.xlsx':
        assert content.index('[전화_01]') < content.index(link) < content.index('마지막 문단' if name == 'x.docx' else '아래 글')
    assert asset['label'] == label and re.fullmatch('[a-f0-9]{32}', asset['id']) and asset['bytes'] == files(store)[0].stat().st_size
    assert '이미지 1건' in report['notices'][0] and '패턴 B' in report['notices'][0]
    assert report['ocr_findings'] == [{'location': report['ocr_findings'][0]['location'], 'kind': 'phone', 'action': 'pseudonymized', 'count': 1}]
    assert all(item['location'] != report['ocr_findings'][0]['location'] for item in report['findings'])


@pytest.mark.usefixtures('scripted_ocr')
def test_a_repeated_picture_is_checked_and_stored_once(store):
    logo = scripted(['가나다상사'])
    report = store.import_file('one', 'x.pptx', pptx(logo, logo))
    asset, = report['assets']
    assert store.read('one', report['id'])['content'].count(asset['id']) == 2 and len(files(store)) == 1


@pytest.mark.usefixtures('scripted_ocr')
def test_cropped_away_areas_never_reach_the_worker_or_the_file(store):
    from pptx import Presentation
    deck = Presentation(io.BytesIO(pptx(scripted(['공개', PHONE]))))
    picture = next(shape for shape in deck.slides[0].shapes if hasattr(shape, 'image'))
    picture.crop_bottom = .5
    report = store.import_file('one', 'x.pptx', saved(deck))
    asset = report['assets'][0]
    assert asset['height'] == drawn(['a', 'b']).height // 2


@pytest.mark.usefixtures('scripted_ocr')
def test_private_key_picture_blocks_the_whole_attachment(store):
    report = store.import_file('one', 'x.docx', docx(scripted(['안내']), scripted(['-----BEGIN PRIVATE KEY-----'])))
    assert report['status'] == 'blocked' and report['assets'] == [] and files(store) == []
    assert store.read('one', report['id'])['content'] == ''
    with pytest.raises(ValueError, match='차단'):
        store.selected('one', [report['id']])


@needs_model
def test_private_key_picture_is_blocked_by_real_ocr(store):
    report = store.import_file('one', 'x.xlsx', xlsx(encoded(drawn(['-----BEGIN PRIVATE KEY-----', 'MIIEvQIBADANBg']))))
    assert report['status'] == 'blocked' and files(store) == []


@pytest.mark.usefixtures('scripted_ocr')
@pytest.mark.parametrize('reason,words', [('time', '시간'), ('ocr', '실패'), ('format', '손상'), ('model', '모델')])
def test_failed_pictures_are_left_out_and_named(store, reason, words):
    report = store.import_file('one', 'x.xlsx', xlsx(failing(reason), scripted(['안내'])))
    content = store.read('one', report['id'])['content']
    assert len(report['assets']) == len(files(store)) == 1
    notice = next(text for text in report['notices'] if '제외' in text)
    assert words in notice and '엑셀 시트 2 이미지 1 (D2)' in notice and '1건' in notice
    assert '[엑셀 시트 2 이미지 1 (D2): ' in content and '제외' in content
    assert PHONE not in content+database(store)


@pytest.mark.usefixtures('scripted_ocr')
def test_document_with_only_failed_pictures_is_refused(store):
    from docx import Document
    document = Document(); document.add_picture(io.BytesIO(failing('ocr')))
    with pytest.raises(ValueError, match='이미지 처리에 실패해'):
        store.import_file('one', 'x.docx', saved(document))
    assert store.list('one') == [] and files(store) == []


@pytest.mark.usefixtures('scripted_ocr')
def test_a_mostly_unreadable_key_still_blocks_the_file(store):
    from PIL.PngImagePlugin import PngInfo
    from tests.test_image_guard import KEY_ROWS
    info = PngInfo()
    info.add_text('ocr', json.dumps([[[0, n*20, 400, n*20+15], text, False] for n, text in enumerate(['안내', "--NL F5A FFVATE K'SY.--", *KEY_ROWS, '---Y3AS1--'])]))
    assert store.import_file('one', 'x.docx', docx(encoded(drawn(['안내']), pnginfo=info)))['status'] == 'blocked'


@pytest.mark.usefixtures('scripted_ocr')
def test_a_mostly_unreadable_picture_is_left_out(store):
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text('ocr', json.dumps([[[0, n*20, 90, n*20+15], '흐린 글자', n < 2] for n in range(6)]))
    report = store.import_file('one', 'x.docx', docx(encoded(drawn(['안내']), pnginfo=info), scripted(['안내'])))
    assert len(report['assets']) == 1 and any('흐려' in notice for notice in report['notices'])
    assert '흐려' in store.read('one', report['id'])['content']


@pytest.mark.usefixtures('scripted_ocr')
def test_unreadable_areas_are_covered_and_announced(store):
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo(); info.add_text('ocr', json.dumps([[[40, 20, 700, 50], '위이위', False]]))
    report = store.import_file('one', 'x.xlsx', xlsx(encoded(drawn([PHONE]), pnginfo=info)))
    assert report['assets'][0]['unreadable'] == 1 and any('읽지 못한' in text and '1곳' in text for text in report['notices'])
    pixels = Image.open(files(store)[0]).crop((40, 20, 60, 50))
    assert pixels.getcolors() == [(600, (0, 0, 0))]


@pytest.mark.usefixtures('scripted_ocr')
def test_chart_and_unsupported_pictures_are_not_dropped_silently(store):
    report = store.import_file('one', 'x.xlsx', xlsx(scripted(['안내']), chart=True))
    chart = next(text for text in report['notices'] if '차트' in text)
    assert '시트 2에 차트 1건' in chart and 'PDF' in chart


@pytest.mark.usefixtures('scripted_ocr')
def test_column_selection_keeps_other_columns_out_of_pictures(store):
    store.configure('one', GuardOptions(privacy_mode='replace', excel_sheets=[{'sheet': 2, 'columns': [1]}]))
    report = store.import_file('one', 'x.xlsx', xlsx(scripted(['안내'])))
    assert report['assets'] == [] and files(store) == [] and any('열을 선택한 시트' in text for text in report['notices'])
    store.configure('one', GuardOptions(privacy_mode='replace', excel_sheets=[{'sheet': 1}]))
    report = store.import_file('one', 'x.xlsx', xlsx(scripted(['안내'])))
    assert report['assets'] == report['notices'] == []


@pytest.mark.usefixtures('scripted_ocr')
def test_custom_terms_and_table_headers_protect_picture_text(store):
    store.configure('one', GuardOptions(privacy_mode='replace', custom_terms=['가나다상사']))
    report = store.import_file('one', 'x.docx', docx(scripted(['가나다상사 방문', '이름', PERSON])))
    assert {(item['kind'], item['count']) for item in report['ocr_findings']} == {('name', 2)}
    assert '가나다상사' not in database(store).replace(json.dumps(['가나다상사'], ensure_ascii=False)[1:-1], '')


@pytest.mark.parametrize('limit,value', [('MAX_IMAGES', 1), ('MAX_TOTAL', 1)])
@pytest.mark.usefixtures('scripted_ocr')
def test_picture_limits_leave_out_the_rest_with_a_notice(store, monkeypatch, limit, value):
    monkeypatch.setattr(image_guard, limit, value)
    report = store.import_file('one', 'x.docx', docx(scripted(['하나']), scripted(['둘'])))
    assert len(report['assets']) == (1 if limit == 'MAX_IMAGES' else 0)
    assert any('한도' in text for text in report['notices'])


# Storage --------------------------------------------------------------------

@pytest.fixture
def report(store, scripted_ocr):
    return store.import_file('one', 'x.docx', docx(scripted(['안내 '+PHONE]), scripted(['둘째'])))


def test_masked_files_live_in_the_material_folder_and_leave_with_it(store, report):
    from hashlib import sha256
    folder = store.originals.root/'protected'/sha256(b'one').hexdigest()/report['id']
    assert sorted(path.name for path in folder.iterdir()) == sorted(asset['id']+'.png' for asset in report['assets'])
    other = store.import_file('one', 'x.docx', docx(scripted(['남는 자료'])))
    store.delete('two', report['id'])
    assert folder.is_dir()
    store.delete('one', report['id'])
    assert not folder.exists() and len(files(store)) == 1 and store.list('one')[0]['id'] == other['id']
    with store.storage.connect() as db:
        assert not db.execute('SELECT count(*) FROM material_chunks WHERE material=?', (report['id'],)).fetchone()[0]


def test_changed_linked_or_missing_files_are_refused(store, report, tmp_path):
    asset = report['assets'][0]
    path, data = store.asset('one', report['id'], asset['id'])
    assert data == path.read_bytes()
    with pytest.raises(FileNotFoundError): store.asset('two', report['id'], asset['id'])
    for unknown in ('0'*32, '../../data.sqlite3'):
        with pytest.raises(FileNotFoundError): store.asset('one', report['id'], unknown)
    path.write_bytes(data[:-1]+b'x')
    with pytest.raises(ValueError, match='마스킹 이미지 파일이 변경'): store.asset('one', report['id'], asset['id'])
    target = tmp_path/'outside.png'; target.write_bytes(data); path.unlink(); path.hardlink_to(target)
    for operation in (lambda: store.asset('one', report['id'], asset['id']), lambda: store.delete('one', report['id'])):
        with pytest.raises(PermissionError, match='^첨부 파일에 하드 링크'): operation()
    assert target.exists()
    path.unlink()
    with pytest.raises(FileNotFoundError, match='마스킹 이미지 파일을'): store.asset('one', report['id'], asset['id'])
    store.delete('one', report['id'])
    assert store.list('one') == []


def test_reparse_folder_is_refused_before_anything_is_written(store, scripted_ocr, monkeypatch):
    from types import SimpleNamespace
    lstat = Path.lstat
    monkeypatch.setattr(Path, 'lstat', lambda path: SimpleNamespace(st_mode=0, st_file_attributes=0x400) if path.name == 'protected' else lstat(path))
    with pytest.raises(PermissionError):
        store.import_file('one', 'x.docx', docx(scripted(['안내'])))
    assert store.list('one') == []
    monkeypatch.undo()
    assert files(store) == []


def test_failed_commit_removes_new_pictures(store, scripted_ocr, monkeypatch):
    from contextlib import contextmanager
    connect = store.storage.connect
    prepared = store.prepare('one', 'x.docx', docx(scripted(['안내'])))
    assert files(store) == []
    @contextmanager
    def fail():
        with connect() as db:
            yield db
            raise ValueError('commit failed')
    monkeypatch.setattr(store.storage, 'connect', fail)
    with pytest.raises(ValueError, match='commit failed'): store.persist('one', prepared)
    assert files(store) == []


# Delivery -------------------------------------------------------------------

def long_deck():
    from pptx import Presentation
    from pptx.util import Inches
    deck = Presentation()
    for word, picture in (('납품', scripted(['첫 그림'])), ('일정', None), ('보증', scripted(['셋째 그림']))):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(0, 0, Inches(5), Inches(1)).text = f'{word}기간 안내입니다. '+f'{word} 상세 문장. '*400
        if picture: slide.shapes.add_picture(io.BytesIO(picture), 0, Inches(2))
    return saved(deck)


def linked(text):
    return [Path(path) for path in re.findall(r'\]\(([^)]*\.png)\)', text)]


def test_selection_links_checked_files_and_explains_them(store, report):
    original = store.import_file('one', 'x.txt', b'original', mode='original')
    parts, audit = store.selected('one', [report['id'], original['id']])
    paths = [store.asset('one', report['id'], asset['id'])[0] for asset in report['assets']]
    assert linked(parts[0].content) == paths and 'asset:' not in parts[0].content
    assert '이미지 2개' in parts[0].content.splitlines()[0] and PHONE not in parts[0].content
    delivery = audit['materials'][0]['delivery']
    assert delivery['mode'] == 'full' and delivery['assets'] == [asset['id'] for asset in report['assets']]
    # A run may read exactly the files its own text links to.
    assert store.original_paths('one', [report['id'], original['id']], parts) == [*map(str, paths), str(store.original('one', original['id'])[0])]
    assert store.original_paths('one', [report['id']]) == []
    # Saved text keeps the neutral reference; local paths exist only in the delivered copy.
    assert 'asset:' in store.read('one', report['id'])['content'] and str(paths[0].parent.as_posix()) not in database(store)


def test_excerpt_carries_only_its_own_pictures(store, scripted_ocr):
    report = store.import_file('one', 'x.pptx', long_deck())
    first, third = report['assets']
    parts, audit = store.selected('one', [report['id']], query='보증기간 알려줘', budget=24000)
    delivery = audit['materials'][0]['delivery']
    assert delivery['mode'] == 'excerpt' and delivery['assets'] == [third['id']]
    assert [path.stem for path in linked(parts[0].content)] == [third['id']] and first['id'] not in parts[0].content
    assert '이미지 1개는 이 발췌에 없습니다' in parts[0].content
    assert [Path(path).stem for path in store.original_paths('one', [report['id']], parts)] == [third['id']]


def test_text_without_pictures_is_delivered_unchanged(store):
    report = store.import_file('one', 'x.txt', '안내'.encode())
    parts, audit = store.selected('one', [report['id']])
    assert parts[0].content == store.read('one', report['id'])['content'] and 'assets' not in audit['materials'][0]['delivery']


@pytest.fixture
def harness(tmp_path, monkeypatch, scripted_ocr):
    import sys
    from app.main import create_app
    harness = create_app(tmp_path/'ws').state.harness
    harness.projects.create('one')
    monkeypatch.setattr('app.core.orchestrator.executable', lambda *args: sys.executable)
    monkeypatch.setattr('app.llm.cli.claude_builtin_tools', lambda *args: ['Read'])
    return harness


@pytest.mark.parametrize('provider', ['claude', 'codex'])
@pytest.mark.parametrize('failure', [None, RuntimeError('failed'), asyncio.CancelledError()], ids=['normal', 'error', 'cancelled'])
def test_native_clients_read_only_the_linked_pictures_and_leave_no_copy(harness, monkeypatch, provider, failure):
    from app.models.schemas import Command
    materials = harness.materials
    report = materials.import_file('one', 'x.docx', docx(scripted(['하나']), scripted(['둘'])))
    unselected = materials.import_file('one', 'x.docx', docx(scripted(['선택 안 함'])))
    stored = [materials.asset('one', report['id'], asset['id'])[0] for asset in report['assets']]
    runs = []
    async def run(runner, argv, cwd, prompt, **options):
        context = json.loads(prompt[prompt.index('{"task"'):])
        paths = linked(context['files'][0]['content'])
        assert [path.read_bytes() for path in paths] == [path.read_bytes() for path in stored]
        rules = [item for item in argv if item.startswith('Read(')]
        if provider == 'claude':
            assert paths == stored and len(rules) == 2
            assert all(asset['id'] in rule for asset, rule in zip(report['assets'], rules)) and unselected['id'] not in ' '.join(argv)
        else:
            root = Path(cwd)/'.codast-attachments'
            assert all(path.parent.parent == root and path not in stored for path in paths) and rules == []
            assert sorted(root.rglob('*.png')) == sorted(paths)
        runs.append(Path(cwd))
        if failure: raise failure
        if provider == 'codex':
            events = [{'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'done'}}, {'type': 'turn.completed', 'usage': {}}]
            return 0, '\n'.join(map(json.dumps, events)), ''
        return 0, json.dumps({'type': 'result', 'subtype': 'success', 'result': 'done'}), ''
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    command = Command(text='그림을 읽어 줘', client=provider, material_ids=[report['id']])
    if failure:
        with pytest.raises(type(failure)): asyncio.run(harness.execute('one', command))
    else:
        assert 'done' in asyncio.run(harness.execute('one', command)).output
    root = runs[0]/'.codast-attachments'
    assert not list(root.rglob('*.png')) and not [path for path in root.glob('*') if path.is_dir()]
    assert all(path.is_file() for path in stored)


@pytest.mark.parametrize('provider', ['claude', 'codex', 'mock'])
def test_picture_missing_before_dispatch_stops_the_run(harness, monkeypatch, provider):
    from app.models.schemas import Command
    report = harness.materials.import_file('one', 'x.docx', docx(scripted(['하나'])))
    async def run(*args, **options): pytest.fail('dispatched without its picture')
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    prepared = harness.prepare('one', Command(text='읽기', client=provider, material_ids=[report['id']]))
    path = harness.materials.asset('one', report['id'], report['assets'][0]['id'])[0]
    path.unlink()
    with pytest.raises(FileNotFoundError, match='마스킹 이미지'):
        asyncio.run(harness.perform('one', prepared))
    assert harness.storage.run('one', prepared[0])['status'] == 'failed' and not path.exists()
    with pytest.raises(FileNotFoundError, match='마스킹 이미지'):
        harness.materials.selected('one', [report['id']])


def test_picture_deleted_while_copying_is_not_dispatched(store, report, tmp_path, monkeypatch):
    from app.models.schemas import AgentContext
    parts, _ = store.selected('one', [report['id']])
    cwd = tmp_path/'project'; cwd.mkdir()
    asset = store.asset
    def read_then_delete(*args):
        found = asset(*args)
        found[0].unlink()
        return found
    monkeypatch.setattr(store, 'asset', read_then_delete)
    with pytest.raises(FileNotFoundError):
        with store.original_delivery('one', [report['id']], AgentContext(task='x', rules=[], files=parts), cwd):
            pytest.fail('dispatched')
    assert not list(cwd.rglob('*.png'))


# API ------------------------------------------------------------------------

def test_api_summarizes_and_serves_only_masked_pictures(tmp_path, scripted_ocr):
    from fastapi.testclient import TestClient
    from app.main import create_app
    with TestClient(create_app(tmp_path/'ws')) as client:
        for name in ('one', 'two'): client.post('/api/projects', json={'name': name})
        base = '/api/projects/one'
        response = client.post(base+'/material-preparations?filename=x.docx', content=docx(scripted(['전화 '+PHONE]), scripted(['안내'])))
        prepared = response.json()
        assert response.status_code == 201 and prepared['asset_count'] == 2 and prepared['findings_count'] == 2
        assert '이미지 2건' in prepared['notices'][0] and PHONE not in response.text
        report = client.post(f'{base}/material-preparations/{prepared["token"]}/commit').json()
        url = f'{base}/materials/{report["id"]}/assets/'
        response = client.get(url+report['assets'][0]['id'])
        assert response.status_code == 200 and response.headers['content-type'] == 'image/png'
        assert response.headers['cache-control'] == 'no-store' and response.headers['x-content-type-options'] == 'nosniff'
        store = client.app.state.harness.materials
        path, data = store.asset('one', report['id'], report['assets'][0]['id'])
        assert response.content == data
        for missing in (url+'0'*32, url+'..%2F..%2Fdata.sqlite3', url.replace('/one/', '/two/')+report['assets'][0]['id']):
            assert client.get(missing).status_code == 404
        path.write_bytes(b'x'*len(data))
        response = client.get(url+report['assets'][0]['id'])
        assert response.status_code == 400 and path.name not in response.text and str(tmp_path) not in response.text
        path.unlink()
        assert client.get(url+report['assets'][0]['id']).status_code == 404


# A whole report page ---------------------------------------------------------

def report_page(note):
    """A report like the ones people attach: a chart, a flow, a two-column form and a remark box whose text size varies."""
    from PIL import ImageDraw, ImageFont
    image = Image.new('RGB', (1280, 820), 'white')
    draw = ImageDraw.Draw(image)
    write = lambda x, y, text, size=22, fill='black': draw.text((x, y), text, font=ImageFont.truetype(str(image_guard.FONT), size), fill=fill)
    draw.rectangle((0, 0, 1280, 70), fill='#1f3a5f')
    write(36, 15, '결제 API 장애 분석 보고서', 28, 'white')
    write(40, 95, '월별 평균 API 응답시간')
    for column, (height, month) in enumerate([(90, '9월'), (120, '10월'), (150, '11월'), (210, '12월')]):
        draw.rectangle((70+column*120, 380-height, 130+column*120, 380), fill='#4a7ebb')
        write(80+column*120, 390, month, 18)
    write(40, 450, '시스템 흐름도')
    for column, name in enumerate(['Client', 'Gateway', 'Payment', 'DB']):
        draw.rectangle((40+column*145, 500, 150+column*145, 560), outline='#333333', width=2)
        write(50+column*145, 515, name, 20)
    for row, cells in enumerate([('항목', '상세 내용'), ('장애 코드', 'ERR-504 Gateway Timeout'), ('담당자', '김가상'), ('전화번호', PHONE), ('이메일', 'dev.kim@example.co.kr'),
                                 ('환불 계좌', '신한 110-123-456789'), ('조치 결과', '타임아웃 30초 상향 후 복구')]):
        draw.rectangle((660, 90+row*74, 1240, 164+row*74), fill='white' if row else '#e8eef6', outline='#999999')
        draw.line((830, 90+row*74, 830, 164+row*74), fill='#999999')
        for left, text in zip((676, 846), cells): write(left, 110+row*74, text)
    draw.rectangle((40, 640, 1240, 780), fill='#fff8d6', outline='#e0c050')
    write(60, 660, '비고: 고객사 가나다상사 긴급 요청건으로 12월 31일 14:00 복구 완료.', note)
    write(60, 715, '추가 문의는 dev.kim@example.co.kr으로 회신 부탁드립니다.', note)
    return encoded(image)


@needs_model
@pytest.mark.parametrize('note', [18, 20, 22])
@pytest.mark.parametrize('mode', ['replace', 'partial'])
def test_a_report_page_hides_its_six_private_values_and_nothing_else(store, mode, note):
    store.configure('one', GuardOptions(privacy_mode=mode, custom_terms=['가나다상사']))
    report = store.import_file('one', 'x.docx', docx(report_page(note)))
    path, = [path for path in files(store) if path.suffix == '.png']
    text = ''.join(''.join(seen(path.read_bytes())).split())
    kept = ['장애코드', 'ERR-504', '담당자', '전화번호', '이메일', '환불계좌', '조치결과', '타임아웃30초상향후복구', '비고:고객사', '긴급요청건으로12월31일14:00복구완료',
            '추가문의는', '회신부탁드립니다', '월별평균API응답시간', '시스템흐름도', 'Payment']
    assert [word for word in kept if word not in text] == []
    assert [value for value in ('김가상', '1234', 'dev.kim', '123-456', '가나다상사', '가나다') if value in text] == []
    counts = {}
    for item in report['ocr_findings']: counts[item['kind']] = counts.get(item['kind'], 0)+item['count']
    assert counts == {'name': 2, 'phone': 1, 'email': 2, 'identity': 1}
    if mode == 'partial': assert all(value in text for value in ('김*상', '-****-5678', 'dev***@example.co.kr', '***789', '가***사'))
