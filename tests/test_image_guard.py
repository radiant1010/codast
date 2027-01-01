"""Local OCR masking: what the saved PNG shows, and that nothing unchecked is ever saved."""
import hashlib
import io
from pathlib import Path
import re
import time

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from app.core import material_image_guard as image_guard
from app.core.data_guard import GuardOptions, Part, guard
from app.core.material_image_guard import FONT, MODEL, ImageFailure, ImageWorker, label_fields

# Setup downloads the model once; without it the application excludes every image instead.
needs_model = pytest.mark.skipif(not MODEL.is_file(), reason='Korean OCR model is not installed')


def drawn(lines, size=30, ink='black', paper='white', width=900):
    image = Image.new('RGB', (width, 40+len(lines)*size*2), paper)
    font = ImageFont.truetype(str(FONT), size)
    for number, line in enumerate(lines):
        ImageDraw.Draw(image).text((40, 20+number*size*2), line, font=font, fill=ink)
    return image


def encoded(image, kind='PNG', **options):
    stream = io.BytesIO()
    image.save(stream, kind, **options)
    return stream.getvalue()


def seen(content):
    """Read a finished PNG the way an attacker with the same OCR would."""
    with ImageWorker() as worker:
        return [text for _, text, readable in worker.ask('read', content, None)[1] if readable]


# The worker ----------------------------------------------------------------

@needs_model
def test_reads_korean_and_long_dense_lines():
    line = '고객사 가나다상사의 배송 요청과 담당자 홍길동 010-1234-5678 확인 사항을 정리한 문장입니다'
    found = seen(encoded(drawn([line]*30, 22, width=1414)))
    assert len(found) == 30
    # The bundled direction classifier turns such lines upside down and hides their numbers.
    assert all('010-1234-5678' in text and '홍길동' in text for text in found)


@needs_model
def test_upside_down_text_is_read_or_covered():
    content = encoded(drawn(['전화번호 010-1234-5678', '고객사 가나다상사의 배송 요청']).rotate(180))
    with ImageWorker() as worker:
        lines = worker.ask('read', content, None)[1]
    assert lines and all('010-1234-5678' in text or '가나다상사' in text or not readable for _, text, readable in lines)


@needs_model
@pytest.mark.parametrize('turn', [90, 180, 270])
def test_turned_pictures_are_saved_upright_with_the_same_protection(turn):
    from app.core.data_guard import Part
    image = Image.new('RGB', (760, 420), 'white')
    font = ImageFont.truetype(str(FONT), 24)
    for row, cells in enumerate([['성명', '부서', '연락처'], ['홍길동', '영업팀', '010-1234-5678'], ['김철수', '개발팀', '010-9876-5432'], [], [], ['배송 요청 안내']]):
        for column, text in enumerate(cells): ImageDraw.Draw(image).text((40+column*220, 20+row*56), text, font=font, fill='black')
    serials = {}
    run = lambda parts: guard(parts, GuardOptions(privacy_mode='replace'), b'key', lambda kind, digest: serials.setdefault((kind, digest), len(serials)+1))
    report, _, images = image_guard.protect([Part('I', '그림', image=(encoded(image.rotate(turn, expand=True)), None))], GuardOptions(), run)
    (png,), (asset,) = images.values(), report['assets']
    assert (asset['width'], asset['height']) == image.size == Image.open(io.BytesIO(png)).size
    text = ' '.join(seen(png))
    assert all(word in text for word in ('성명', '부서', '영업팀', '개발팀', '배송 요청 안내')) and not re.search('홍길동|김철수|1234|5432', text)
    assert sum(item['count'] for item in report['ocr_findings']) == 4


@needs_model
def test_partial_masks_in_pictures_use_the_same_formats_as_text():
    lines = {'주민번호: 900101-1234567': '900101-1******', '카드번호: 4000-0012-3456-7899': '4000-****-****-7899', '계좌번호: 110-123-456789': '110-***-***789', '여권번호: M123A4567': 'M12******',
             '이메일: dev.kim@example.co.kr': 'dev***@example.co.kr', '이메일: ab@example.com': 'a***@example.com', '성명: 김철': '김*', '성명: 홍길동': '홍*동', '성명: 남궁민수': '남**수',
             '전화번호: 010-1234-5678': '010-****-5678', '아이디: hong_gd': 'hon***', '비밀번호: abcd1234!': '[비밀값]'}
    options, written = GuardOptions(privacy_mode='partial'), []
    def run(parts):
        report = guard(parts, options)
        written.extend(part['text'] for part in report['parts'])
        return report
    report, _, images = image_guard.protect([Part('I', '그림', image=(encoded(drawn(lines)), None))], options, run)
    assert [text.split(':')[-1].strip() for text in written if ':' in text] == list(lines.values())
    (png,), text = images.values(), ' '.join(written)
    assert not re.search('1234|0012|3456|M123|kim|ab@|김철|길동|궁민|hong_|abcd', text+' '.join(seen(png)))


@needs_model
def test_unreadable_text_is_marked_for_covering():
    lines = [((10, 10, 60, 30), '010-1234-5678', .97), ((10, 40, 60, 60), '위이위탈', .32), ((10, 70, 60, 90), '', .99)]
    class Engine:
        def __call__(self, pixels, use_cls): return [[[[x0,y0],[x1,y0],[x1,y1],[x0,y1]], text, score] for (x0,y0,x1,y1), text, score in lines], None
        def get_crop_img_list(self, pixels, boxes): return [pixels[int(b[0][1]):int(b[2][1]), int(b[0][0]):int(b[1][0])] for b in boxes]
        def text_rec(self, crops): return [('여전히 틀림', .4)]*len(crops), 0
    found = image_guard._read(Engine(), Image.new('RGB', (100, 100)))
    assert [readable for _, _, readable in found] == [True, False, False]


@pytest.mark.parametrize('score,flipped,text', [(.848, .867, '바로'), (.93, .97, '거꾸로'), (.79, .94, '거꾸로'), (.6, .62, '바로')])
def test_a_line_is_read_upside_down_only_when_that_is_clearly_better(score, flipped, text):
    class Engine:
        def __call__(self, pixels, use_cls): return [[[[0, 0], [9, 0], [9, 9], [0, 9]], '바로', score]], None
        def get_crop_img_list(self, pixels, boxes): return [pixels]
        def text_rec(self, crops): return [('거꾸로', flipped)], 0
    assert image_guard._recognize(Engine(), Image.new('RGB', (20, 20)))[0][1] == text


def test_doubtful_lines_are_covered_sooner_on_a_blurred_page():
    line = lambda score: [[(0, 0), (9, 0), (9, 9), (0, 9)], '글자', score, False]
    readable = lambda *scores: [ok for *_, ok in image_guard._read(None, None, [line(score) for score in scores])]
    assert readable(.99, .99, .99, .99, .87, .7) == [True]*5+[False]
    assert readable(.96, .87, .86, .88, .85) == [True]+[False]*4
    assert readable(.87) == [True]  # One short line says nothing about the page.


def test_lines_crossed_by_a_stamp_are_kept_only_when_both_readings_agree_or_one_is_certain(monkeypatch):
    line = lambda x0, x1, text, score: [[[x0, 0], [x1, 0], [x1, 20], [x0, 20]], text, score, False]
    stamped = Image.new('RGB', (100, 100), 'white')
    stamped.paste((215, 75, 82), (0, 0, 20, 20))
    def merged(before, after, image=stamped):
        monkeypatch.setattr(image_guard, '_recognize', lambda engine, picture: after)
        return [(text, box, ok) for box, text, ok in sorted(image_guard._read(None, None, image_guard._under_stamps(None, image, before)))]
    whole, left, right = (0, 0, 401, 21), (0, 0, 101, 21), (200, 0, 401, 21)
    assert merged([line(0, 400, '안내 문구', .9)], [line(0, 400, '안내문구', .85)]) == [('안내 문구', whole, True)]
    assert merged([line(0, 400, '이름:송', .97)], [line(20, 400, '이름:송하율', .96)]) == [('이름:송하율', whole, True)]
    assert merged([line(0, 400, '전화 1941', .9)], [line(0, 400, '전화 O10 1941', .94)]) == [('전화 O10 1941', whole, False)]
    assert merged([], [line(0, 400, '전화 O10 1941', .94)]) == [('전화 O10 1941', whole, False)]
    assert merged([line(0, 400, '기획팀송완9886', .91)], [line(0, 100, '기획팀', .99), line(200, 400, '010-75: 5.-9886', .93)]) == [('기획팀', left, True), ('010-75: 5.-9886', right, False)]
    assert merged([line(0, 400, '전화 1941', .9)], [], Image.new('RGB', (100, 100), 'white')) == [('전화 1941', whole, True)]


def test_only_red_seals_ask_for_a_second_reading(monkeypatch):
    calls = []
    monkeypatch.setattr(image_guard, '_recognize', lambda engine, picture: calls.append(picture) or [])
    for ink, paper in (('#1e3a8a', '#dbeafe'), ('#111111', '#fef9c3'), ('#e5e7eb', '#111827'), ('#2563eb', 'white')):
        image_guard._under_stamps(None, drawn(['이름: 홍길동'], ink=ink, paper=paper), [])
    assert not calls
    image_guard._under_stamps(None, drawn(['승인 완료'], ink='#d74b52'), [])
    assert len(calls) == 1


@needs_model
def test_text_under_a_colored_stamp_is_found():
    image = drawn(['성명: 오세민, 주민번호: 981016-1221170', '담당자: 류현지 / 연락처: 010-4176-6250', '아이디: dev_ops3 / 비밀번호: Summer$4609'], 20)
    seal = Image.new('RGB', image.size, 'white')
    draw = ImageDraw.Draw(seal)
    for x, y in ((130, 80), (200, 70)):
        draw.ellipse((x-60, y-60, x+60, y+60), outline=(215, 75, 82), width=5)
        draw.text((x-36, y-20), '승인 완료', font=ImageFont.truetype(str(FONT), 28), fill=(215, 75, 82))
    text = ' '.join(seen(encoded(ImageChops.multiply(image, seal))))  # Ink adds up, so black text stays black under it.
    assert all(value in text for value in ('010-4176-6250', '류현지', 'dev_ops3', 'Summer$4609', '981016-1221170'))


def test_masks_cover_the_whole_box_and_drop_metadata():
    source = drawn(['010-1234-5678'])
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo(); info.add_text('Author', '홍길동'); info.add_itxt('Comment', '010-1234-5678')
    content = encoded(source, pnginfo=info, icc_profile=b'fixture-profile')
    box = (40, 20, 300, 70)
    png, width, height = image_guard._paint(image_guard._open(content, None), [(box, '[전화_01]')])
    result = Image.open(io.BytesIO(png)); result.load()
    assert (result.width, result.height) == (width, height) == source.size and result.format == 'PNG'
    assert not result.info and b'tEXt' not in png and b'iTXt' not in png and b'iCCP' not in png and b'eXIf' not in png
    # Only the two mask colours remain inside the box, so no source stroke can shine through.
    edge = result.crop((36, 16, 304, 22))
    assert edge.getcolors() == [(edge.width*edge.height, (0, 0, 0))]
    assert {colour for _, colour in result.crop(box).getcolors(100000)} != {(0, 0, 0)}


def test_long_labels_in_tall_boxes_are_drawn_promptly():
    from time import perf_counter
    start = perf_counter()
    image_guard._paint(Image.new('RGB', (400, 2000), 'white'), [((10, 10, 380, 1990), '아주 긴 문장입니다 '*20), ((390, 10, 398, 1990), '[전화_01]')])
    assert perf_counter()-start < 2


def test_exif_rotation_crop_and_transparency_are_applied_before_reading():
    image = Image.new('RGB', (200, 100), 'white'); image.paste('red', (0, 0, 100, 100))
    exif = Image.Exif(); exif[0x0112] = 6
    turned = image_guard._open(encoded(image, 'JPEG', quality=95, exif=exif.tobytes()), None)
    assert turned.size == (100, 200) and turned.getpixel((50, 20))[0] > 200 and turned.getpixel((50, 20))[1] < 60
    cropped = image_guard._open(encoded(image), (.5, 0, 0, 0))
    assert cropped.size == (100, 100) and cropped.getcolors() == [(10000, (255, 255, 255))]
    hidden = Image.new('RGBA', (20, 20), (0, 0, 255, 0))
    assert image_guard._open(encoded(hidden), None).getcolors() == [(400, (255, 255, 255))]


def test_large_images_shrink_to_what_was_read_and_pixel_bombs_are_refused(monkeypatch):
    assert max(image_guard._open(encoded(Image.new('L', (5000, 100))), None).size) == image_guard.MAX_SIDE
    monkeypatch.setattr(image_guard, 'MAX_PIXELS', 9999)
    with pytest.raises(ImageFailure) as error:
        image_guard._open(encoded(Image.new('L', (100, 100))), None)
    assert error.value.reason == 'pixels'


@pytest.mark.parametrize('content', [b'', b'not an image', encoded(drawn(['010-1234-5678']))[:2000],
                                     b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 9 9\n'], ids=['empty', 'text', 'truncated', 'postscript'])
def test_damaged_or_unlisted_formats_are_refused(content):
    with pytest.raises(ImageFailure) as error:
        image_guard._open(content, None)
    assert error.value.reason == 'format'


def silent_worker(pipe, model):
    pipe.send(('ready', None)); pipe.recv(); time.sleep(60)


def crashing_worker(pipe, model):
    pipe.send(('ready', None)); pipe.recv(); raise SystemExit(3)


def failing_worker(pipe, model):
    pipe.send(('ready', None))
    while True: pipe.recv(); pipe.send(('ocr', None))


def offline_worker(pipe, model):
    import socket
    def refuse(*args, **kwargs): raise AssertionError('network access')
    socket.socket.connect = socket.create_connection = socket.getaddrinfo = refuse
    image_guard._worker(pipe, model)


def hungry_worker(pipe, model):
    image_guard._limit_memory(300 << 20)
    try: bytearray(600 << 20); pipe.send(('ready', None))
    except MemoryError: pipe.send(('ocr', None))


@pytest.mark.parametrize('worker,reason', [(silent_worker, 'time'), (crashing_worker, 'ocr'), (failing_worker, 'ocr'), (hungry_worker, 'ocr')])
def test_worker_failures_return_a_reason_and_release_the_slot(monkeypatch, worker, reason):
    from threading import BoundedSemaphore
    slots = BoundedSemaphore(1)
    monkeypatch.setattr(image_guard, 'IMAGE_SLOTS', slots)
    monkeypatch.setattr(image_guard, 'IMAGE_TIMEOUT', 3)
    monkeypatch.setattr(image_guard, '_worker', worker)
    with ImageWorker() as session:
        with pytest.raises(ImageFailure) as error:
            session.ask('read', b'fixture', None)
        assert error.value.reason == reason
        assert not slots.acquire(blocking=False)
        process = session.process
    assert slots.acquire(blocking=False)
    assert process is None or not process.is_alive()


def test_cancelling_stops_the_worker(monkeypatch):
    monkeypatch.setattr(image_guard, '_worker', silent_worker)
    started = time.monotonic()
    def checkpoint():
        if time.monotonic()-started > 1: raise ValueError('cancelled')
    with pytest.raises(ValueError, match='cancelled'):
        with ImageWorker(checkpoint) as session:
            session.ask('read', b'fixture', None)
    assert session.process is None and time.monotonic()-started < 10


@needs_model
def test_reading_never_uses_the_network(monkeypatch):
    monkeypatch.setattr(image_guard, '_worker', offline_worker)
    assert seen(encoded(drawn(['배송 요청 안내']))) == ['배송 요청 안내']


@pytest.mark.parametrize('damaged', [False, True])
def test_missing_or_changed_model_excludes_images(tmp_path, monkeypatch, damaged):
    model = tmp_path/'model.onnx'
    if damaged: model.write_bytes(b'changed')
    monkeypatch.setattr(image_guard, 'MODEL', model)
    with ImageWorker() as worker, pytest.raises(ImageFailure) as error:
        worker.ask('read', encoded(drawn(['글자'])), None)
    assert error.value.reason == 'model'


# Field names inside pictures ------------------------------------------------

def boxes(*rows, width=200, height=20, pitch=40):
    return [((column*width, row*pitch, column*width+len(text)*18, row*pitch+height), text, True)
            for row, values in enumerate(rows) for column, text in enumerate(values) if text]


def test_table_columns_below_a_known_header_are_protected():
    lines = boxes(['번호', '이름', '비고'], ['1', '홍길동', '첫 방문'], ['2', '', '재방문'], ['3', '김철수', '없음'])
    fields = dict(zip([text for _, text, _ in lines], label_fields(lines, GuardOptions())))
    assert fields['홍길동'] == fields['김철수'] == '이름'
    assert not fields['번호'] and not fields['이름'] and not fields['첫 방문'] and not fields['3']


def test_form_values_beside_a_known_label_are_protected():
    lines = boxes(['이름:', '홍길동'], ['부서', '영업팀'], ['담당', '김철수'])
    options = GuardOptions(fields=[{'field': '담당', 'kind': 'name'}])
    fields = dict(zip([text for _, text, _ in lines], label_fields(lines, options)))
    assert fields['홍길동'] == '이름' and fields['김철수'] == '담당' and not fields['영업팀']


def named(*rows, options=None, **layout):
    lines = image_guard.clean_lines(boxes(*rows, **layout), options or GuardOptions())
    return {text: field for (_, text, _), field in zip(lines, label_fields(lines, options or GuardOptions())) if field}


def test_a_header_row_protects_columns_and_keeps_the_other_headings():
    assert named(['번호', '이름', '부서', '연락처', '이메일', '비고'], ['1', '홍길동', '영업팀', '010-1234-5678', '', '신규'], ['2', '김철수', '개발팀', '', 'kim@example.com', '보류'], width=300) == {
        '홍길동': '이름', '김철수': '이름', '010-1234-5678': '연락처', 'kim@example.com': '이메일'}
    assert named(['성명', '입사일', '아이디', '급여'], ['홍길동', '2020-01-02', '', '3,000만원'], ['김철수', '2021-03-04', '', '4,000만원'], ['이영희', '', '', '5,000만원'],
                 ['박민수', '', 'sy.lee', '6,000만원'], pitch=60) == {'홍길동': '성명', '김철수': '성명', '이영희': '성명', '박민수': '성명', 'sy.lee': '아이디'}


def test_an_empty_column_does_not_cover_the_heading_beside_it():
    assert named(['이름', '부서', '연락처'], ['', '영업팀', '010-1234-5678'], ['', '개발팀', '010-9876-5432']) == {'010-1234-5678': '연락처', '010-9876-5432': '연락처'}


def test_a_form_protects_only_the_value_beside_each_label():
    assert named(['성명', '홍길동'], ['부서', '경영지원팀'], ['휴대폰', '010-1234-5678'], ['사번', '204518'], ['근무지', '서울시 중구']) == {'홍길동': '성명', '010-1234-5678': '휴대폰', '204518': '사번'}
    assert named(['성명', '홍길동', '부서', '경영지원팀'], ['휴대폰', '010-1234-5678', '이메일', 'kim@example.com'], ['사번', '204518', '근무지', '서울시 중구']) == {
        '홍길동': '성명', '010-1234-5678': '휴대폰', 'kim@example.com': '이메일', '204518': '사번'}


def test_labels_under_each_other_make_a_form_even_when_other_rows_look_like_names():
    # '조치 결과' starts with a surname, so its shape alone once made '담당자' the heading of a column.
    person, phone, mail = ['담당자', '김가상'], ['전화번호', '010-1234-5678'], ['이메일', 'dev.kim@example.co.kr']
    rest = [['환불 계좌', '신한 110-123-456789'], ['조치 결과', '타임아웃 30초 상향 후 복구']]
    expected = {'김가상': '담당자', '010-1234-5678': '전화번호', 'dev.kim@example.co.kr': '이메일'}
    assert named(['항목', '상세 내용'], ['장애 코드', 'ERR-504 Gateway Timeout'], person, phone, mail, *rest) == expected
    assert named(phone, mail, person, *rest) == expected


@pytest.mark.parametrize('first,heading,columns', [('김철수', '전공', 3), ('응우옌반', '전공', 3), ('응우옌반', '전공', 2), ('김철수', '장비명', 2), ('응우옌반', '장비명', 3)])
def test_a_name_table_right_under_a_form_stays_protected(first, heading, columns):
    # The heading '전공' or '장비명' looks like a name as well, as if the heading row were one more row of the form.
    table = [row[:columns] for row in (['이름', heading, '학년'], [first, '컴퓨터', '3'], ['이영희', '수학', '2'])]
    for form in ([['담당자', '김가상'], ['연락처', '010-1234-5678']], [['연락처', '010-1234-5678'], ['담당자', '김가상']]):
        fields = named(*form, *table)
        assert fields['김가상'] == '담당자' and fields[first] and fields['이영희']


def test_a_remark_below_a_table_is_no_value_of_its_columns():
    remark = '비고: 고객사 방문 요청건으로 14:00 복구 완료.'
    line = lambda *cells: [((left, top, right, top+20), text, True) for left, top, right, text in cells]
    table = line((300, 0, 350, '담당자'), (500, 0, 560, '부서'), (300, 40, 350, '김가상'), (500, 40, 560, '영업팀'))
    for right in (360, 600):  # The remark ends under one heading or reaches across both.
        assert label_fields(table+line((10, 80, right, remark)), GuardOptions()) == ['', '', '담당자', '', '']
        assert label_fields(table+line((10, 80, right, '※ 고객사 요청')), GuardOptions())[-1] == ''
        assert label_fields(table+line((300, 80, 350, '담당: 이영희')), GuardOptions())[-1] == '담당자'
    # A password has no shape of its own, so a remark under its heading stays covered.
    assert label_fields(line((300, 0, 350, '비밀번호'), (10, 40, 360, '비고: 분홍고래')), GuardOptions()) == ['', '비밀번호']


def test_unclear_tables_protect_both_directions():
    # The name was misread, so nothing proves whether its label starts a row or a column.
    assert named(['성명', '흥길똥'], ['부서', '영업팀']) == {'흥길똥': '성명', '부서': '성명'}


def test_table_cells_away_from_their_heading_and_notes_below_a_table():
    lines = [((100, 0, 140, 20), '이름', True), ((300, 0, 340, 20), '부서', True), ((10, 40, 60, 60), '홍길동', True), ((210, 40, 260, 60), '영업팀', True),
             ((10, 80, 330, 100), '김철수 개발팀', True), ((10, 120, 360, 140), '※변경 사항은 알려 주세요', True)]
    assert label_fields(lines, GuardOptions()) == ['', '', '이름', '', '이름', '']
    lines[1] = lines[1][0], '연락처', True
    lines[3] = lines[3][0], '010-1234-5678', True
    assert label_fields(lines, GuardOptions())[-1] == ''


def test_far_away_text_is_not_treated_as_a_column():
    lines = boxes(['이름'], ['홍길동']) + [((0, 600, 300, 620), '다른 문단입니다', True)]
    assert label_fields(lines, GuardOptions()) == ['', '이름', '']


def guarded(*lines, options=None):
    """Picture lines after clean-up and the shared guard, with a plain counter for labels."""
    serials = {}
    options = options or GuardOptions(privacy_mode='replace')
    lines = image_guard.clean_lines([line if isinstance(line, tuple) else ((0, 60*n, 400, 60*n+20), line, True) for n, line in enumerate(lines)], options)
    parts = [Part('I', text, field) for (_, text, _), field in zip(lines, label_fields(lines, options))]
    report = guard(parts, options, b'key', lambda kind, digest: serials.setdefault((kind, digest), len(serials)+1))
    return report['status'], [part['text'] for part in report['parts']]


# Texts below were read by the real model from synthetic pictures in common fonts and sizes (2026-12-31).
@pytest.mark.parametrize('line', ['-----BEGIN PRVATE KEY-----', '----BEGIN PRIVATE KEY–---.', 'BEGIN RSA PRIVATE KEY', '-BEGIN RSA PRIVATE KEY_---',
                                  'BEGINPRIVATEKEY', '-----END PRIVATEKEY----', 'PuTTY-User–Key–File-3: ssh–rsa'])
def test_misread_private_key_lines_still_block(line):
    assert guarded('안내', line)[0] == 'blocked'


# Synthetic key rows; the headings are what the real model read below a seal and on a fax.
KEY_ROWS = ['Lu5n1gMTbc 1RlijPeV/fKNHGk.cGepn9TfbIDj/IMupUmMrb/9PNWsWc3N3', 'Q2niM428zP716ciwfuYk1 RNaDatQPpmNNfwVtVbcsmL3 + 5w88J1aUENS']


@pytest.mark.parametrize('heads', [['----BEGIN EC PRl/ATE. KEY--.', "----END EC RIVATE KE'.."], ['----BEGIN EC PRIVARY완료', '----END ECPRHA면K완--'], ["--NL F5A FFVATE K'SY.--", '---Y3AS1--'], ['----END ECPRHA면K완--']])
def test_key_rows_under_an_unreadable_heading_block(heads):
    assert guarded('안내', heads[0], *KEY_ROWS, *heads[1:])[0] == 'blocked'


@pytest.mark.parametrize('heads', [['-----BEGIN PUBLIC KEY-----', '-----END PUBLIC KEY-----'], ['----BEGIN CERTIFICATE----', '-----END CERTlFICATE---'], ['---- 서버 로그 ----'], ['설정 파일']])
def test_other_encoded_rows_do_not_block(heads):
    assert guarded(heads[0], *KEY_ROWS, *heads[1:])[0] == 'ready'
    assert guarded('----BEGIN EC PRIVARY완료', '-- build v2.4.1 finished in 12.8s --')[0] == 'ready'


@pytest.mark.parametrize('line', ['-----BEGIN PUBLIC KEY-----', '-----BEGIN CERTIFICATE-----', 'WEEKEND KEYNOTE', 'BEGIN THE KEY PROJECT'])
def test_other_key_words_do_not_block(line):
    assert guarded(line)[0] == 'ready'


@pytest.mark.parametrize('line', ['tel 010–9876–5432', '900101- 1234567', '주민번호900101 - 1234567', '신한 110 - 123 - 456789', 'O1O-9876-5432', '０１０-9876-5432',
                                  'user.name@ example.co.kr', 'user.name @example.co.kr', 'User.name@example,co,kr', 'user,name@exemple, co,kr'])
def test_misread_numbers_and_addresses_are_still_replaced(line):
    text = guarded(line)[1][0]
    assert re.search(r'\[(전화|식별번호|이메일)_\d\d\]$', text) and not re.search(r'\d{4}|@|name', text)


@pytest.mark.parametrize('line,text', [
    ('이메일kim.dev@example.co.kr', '이메일: [이메일_01]'), ('이메일 kim.dev@ example.co.kr', '이메일: [이메일_01]'), ('kim.dev@example,co,kr으로 연락주세요', '[이메일_01]으로 연락주세요'),
    ('담당자(kim.dev@example.co.kr)입니다', '담당자([이메일_01])입니다'), ('회신은 kim.dev@example.co.kr.', '회신은 [이메일_01].'),
    ('kim.dev@e×ample.co.kr으로', '[이메일_01]으로'), ('Mail kim.dev@example.co.kr. Thank you', 'Mail [이메일_01]. Thank you'),
    ('문의:kim.dev@example.co.kr, lee@example.com', '문의:[이메일_01], [이메일_02]'), ('kim.dev@example.co.kr,lee@example.com', '[이메일_01],[이메일_02]'),
    ('lee@corp.dev, kim.dev@example.co.kr', '[이메일_02], [이메일_01]'), ('lee@corp.dev,kim.dev@example.co.kr', '[이메일_02],[이메일_01]')])
def test_addresses_inside_picture_sentences_keep_their_own_label(line, text):
    # Lines as the real model reads them; the first line is the same address in the document text.
    assert guarded('kim.dev@example.co.kr', line)[1] == ['[이메일_01]', text]


@pytest.mark.parametrize('line,text', [
    ('아o디: hong_gd', '아이디: [ID_01]'), ('아oㄷl:hong_gd', '아이디:[ID_01]'), ('아이ㄷ:hong_gd', '아이디:[ID_01]'), ('아ocl:hong_gd', '아이디:[ID_01]'),
    ('o메일: kim@example.com', '이메일: [이메일_01]'), ('O메일kim@example.com', '이메일: [이메일_01]'), ('일: kim@example.com', '이메일: [이메일_01]'), ('비|밀번호: Hello@3135', '비밀번호: [비밀값]'),
    ('담당차:황보민/010-1234-5678', '담당자:[인물_01]/[전화_02]'), ('면락처: 02)555-1234', '연락처: [전화_01]'), ('고객명 서지우전화번호 010-1234-5678지역 서울', '고객명: [인물_01] 전화번호: [전화_02] 지역: 서울'),
    ('AWS_ACCESS_KEY_ID =AKIA4LKVHB43KQXQQBC', 'AWS_ACCESS_KEY_ID =[비밀값]'), ('키 AKIA4LKVHB43KQXQQBC 확인', '키 [비밀값] 확인'),
    ('ID=AKLAMB892BBZGVGMFHWF', 'ID=[비밀값]'), ('DB_PASSHORD=QWer@O8O7', 'DB_PASSWORD=[비밀값]'), ('이메일lee_O1@mail,example.org', '이메일: [이메일_01]'),
    ('아이다:admin77/이름:홍길동', '아이디:[ID_01]/이름:[인물_02]'), ('당당자:황보민/이메일:kim@example.com', '담당자:[인물_01]/이메일:[이메일_02]'), ('문의:kim99@e×ample.k', '문의:[이메일_01]'),
    ('문의:kim-park@my-example.comjo_mj@b.co', '문의:[이메일_01], [이메일_02]'), ('postgres://app:pw01 021 @db.internal:5432/main', 'postgres://[비밀값]@db.internal:5432/main'),
    ('postgres ://app:pw72921@db.internal:5432/main', 'postgres://[비밀값]@db.internal:5432/main')])
def test_misread_field_names_and_shortened_keys_still_protect_the_value(line, text):
    assert guarded(line)[1] == [text]


def test_a_protected_word_with_one_misread_letter_is_still_covered():
    options = GuardOptions(privacy_mode='replace', custom_terms=['새봄물산', '한빛'])
    assert guarded('새본물산에서 계약서 회신', '새벽물산 방문', '한빗 안내', options=options)[1] == [guarded('새봄물산', options=options)[1][0]+'에서 계약서 회신', '새벽물산 방문', '한빗 안내']


def test_misread_headings_still_name_their_column():
    assert named(['번호', '아이ㄷ', 'o름'], ['1', 'hong_gd', '홍길동'], ['2', 'sy.lee', '김철수']) == {'hong_gd': '아이디', 'sy.lee': '아이디', '홍길동': '이름', '김철수': '이름'}


@pytest.mark.parametrize('line', ['주문번호: 20261231-000123', '설명: 배송 지연', '사본: 2부', '일: 월요일', '담당부서: 영업팀', '아이템: 3개', 'Color: red', 'C: 드라이브'])
def test_words_that_resemble_a_field_name_are_kept(line):
    assert guarded(line)[1] == [line]


def test_misread_spelling_follows_the_same_value_in_the_document(monkeypatch):
    from app.core.data_guard import Part
    lines = [((0, 60*n, 400, 60*n+20), text, True) for n, text in enumerate(['lee_O1@example.com', 'lee-0l@example-com', '아이디: parkl024', 'v2.O 배포', 'kim_02@example.com', '아이디: hong-gd'])]
    asked = []
    def ask(self, action, content, detail):
        asked.append(detail)
        return ((400, 400), lines, 0) if action == 'read' else (b'png', 400, 400)
    monkeypatch.setattr(ImageWorker, 'ask', ask)
    serials, options = {}, GuardOptions(privacy_mode='replace')
    run = lambda parts: guard(parts, options, b'key', lambda kind, digest: serials.setdefault((kind, digest), len(serials)+1))
    _, body, _ = image_guard.protect([Part('L1', 'lee_01@example.com'), Part('L2', 'park1024', '아이디'), Part('L3', 'hong_gd', '아이디'), Part('I', '그림', image=(b'', None))], options, run)
    assert [part['text'] for part in body[:3]] == ['[이메일_01]', '[ID_02]', '[ID_03]']
    assert [text for _, text in asked[1][2]] == ['[이메일_01]', '[이메일_01]', '아이디: [ID_02]', '[이메일_04]', '아이디: [ID_03]']


def test_misread_text_keeps_the_label_of_the_correct_value():
    assert len(set(guarded('010-9876-5432', '010–9876–5432', 'O10 9876 5432')[1])) == 1
    assert len(set(guarded('user@example.com', 'User@ example,com')[1])) == 1
    options = GuardOptions(privacy_mode='replace', custom_terms=['가나다 상사'])
    assert len(set(guarded('가나다 상사', '가나다상사', '가 나다상사', options=options)[1])) == 1


@pytest.mark.parametrize('line,text', [('이름홍길동', '이름: [인물_01]'), ('이름 홍길동 연락처 02', '이름: [인물_01]'), ('비 밀번호 qwer1234', '비 밀번호: [비밀값]'),
                                       ('아이디hong_01', '아이디: [ID_01]'), ('이메일user.namedexample.co.kr', '이메일: [이메일_01]'),
                                       ('이메일 user.nameeexample. co.kr', '이메일: [이메일_01]'), ('계좌번호110-123-456789', '계좌번호: [식별번호_01]')])
def test_label_and_value_read_as_one_word_are_protected(line, text):
    assert guarded(line)[1] == [text]


@pytest.mark.parametrize('line,text', [
    ('부서 영업팀 이름 홍길동', '부서 영업팀 이름: [인물_01]'), ('이름 홍길동 연락처 010-1234-5678', '이름: [인물_01] 연락처: [전화_02]'),
    ('직급대리성명홍길동휴대폰010-1234-5678', '직급대리 성명: [인물_01] 휴대폰: [전화_02]'), ('이름:홍길동부서:개발팀 직급:과장', '이름:[인물_01] 부서:개발팀 직급:과장'),
    ('담당자:홍길동/이메일:kim@example.com/연락처:010-1234-5678', '담당자:[인물_01]/이메일:[이메일_02]/연락처:[전화_03]'),
    ('고객명 홍길동 | 전화번호 010-1234-5678 | 지역 서울', '고객명: [인물_01] | 전화번호: [전화_02] | 지역: 서울'), ('담당자 홍길동님', '담당자: [인물_01]님'),
    ('고객명 서지우 |전화번호 010-1234-5678|지역서울', '고객명: [인물_01] |전화번호: [전화_02]|지역: 서울'), ('아이Cl:dev_ops3', '아이디:[ID_01]'), ('아이C: hong_gd', '아이디: [ID_01]'),
    ('아이l디l:park1024/비밀번호:Hello$9503', '아이디:[ID_01]/비밀번호:[비밀값]'), ('아o|디I: admin77', '아이디: [ID_01]'), ('아olcl: minsu01', '아이디: [ID_01]'), ('성명:홍길동,추민번호:900101-1234567', '성명:[인물_01],주민번호:[식별번호_02]'), ('문으: kim@example.com', '문의: [이메일_01]'), ('O|메 일: kim@example.com', '이메일: [이메일_01]'),
    ('Dl메일:kim@example.com', '이메일:[이메일_01]'), ('이일kim@example.com', '이메일: [이메일_01]'), ('연락처는 01 0 92896478이며', '연락처는 [전화_01]이며'),
    ('주민번호900101-1234567확인', '주민번호: [식별번호_01]확인'), ('연락처 02)555-1234', '연락처: [전화_01]'), ('비밀번호 Qwer!1234입니다', '비밀번호: [비밀값]')])
def test_labels_inside_a_picture_line_protect_their_own_value(line, text):
    assert guarded(line)[1] == [text]


@pytest.mark.parametrize('line', ['이름 표기 규칙을 확인하세요', '담당자 확인 후 회신 예정', '비밀번호 10자리 이상', '사번 규칙 안내', '아이디 찾기 메뉴로 이동', 'Token expired at 10:30', '아이디어 회의', '이메일 발송 안내', '크기 5×3 확인', '비밀번호 변경 안내', '연락처 안내', '합계 10 000 000원', '2026-12-31 배송'])
def test_ordinary_picture_text_is_kept(line):
    assert guarded(line)[1] == [line]


def test_lines_split_by_the_detector_are_joined_but_labels_and_columns_are_not():
    assert guarded(((0, 0, 200, 20), '--BEGIN OPENSSH PRIVATE', True), ((206, 1, 260, 21), 'KEY---', True))[0] == 'blocked'
    assert guarded(((0, 0, 90, 20), '010-1234-', True), ((94, 0, 130, 20), '5678', True))[1] == ['[전화_01]']
    # A one-syllable tail still counts as the label, so its neighbour stays protected.
    assert guarded(((0, 0, 50, 20), '이름흥', True), ((55, 0, 70, 20), '', False), ((81, 0, 126, 20), '홍길동', True))[1] == ['이름흥', '', '[인물_01]']
    assert guarded(((0, 0, 50, 20), '영업팀', True), ((90, 0, 126, 20), '서울', True))[1] == ['영업팀', '서울']


# Setup ----------------------------------------------------------------------

@pytest.mark.parametrize('installed', [True, False])
def test_start_prepares_the_model_and_always_starts_the_server(monkeypatch, installed):
    import runpy
    calls = []
    monkeypatch.setattr(image_guard, 'install_model', lambda: calls.append('model') or installed)
    monkeypatch.setattr('uvicorn.run', lambda *args, **options: calls.append(options['host']))
    monkeypatch.setattr('sys.argv', ['start.py'])
    runpy.run_path('start.py', run_name='__main__')
    assert calls == ['model', '127.0.0.1']


def test_interrupted_download_is_reported_without_an_error(monkeypatch, tmp_path):
    from http.client import IncompleteRead
    class Broken(io.BytesIO):
        def read(self, size=-1): raise IncompleteRead(b'part')
    monkeypatch.setattr(image_guard, 'MODEL', tmp_path/'ocr'/'model.onnx')
    monkeypatch.setattr(image_guard, 'find_spec', lambda name: True)
    monkeypatch.setattr('urllib.request.urlopen', lambda *args, **options: Broken())
    said = []
    assert not image_guard.install_model(said.append) and '다시 시도' in said[-1] and not list(tmp_path.rglob('*.*'))


def test_setup_keeps_only_a_verified_model(tmp_path, monkeypatch):
    data = b'fixture-model'
    model = tmp_path/'ocr'/'model.onnx'
    monkeypatch.setattr(image_guard, 'MODEL', model)
    monkeypatch.setattr(image_guard, 'MODEL_BYTES', len(data))
    calls = []
    def opened(content):
        def urlopen(url, timeout):
            calls.append(url); return io.BytesIO(content)
        return urlopen
    monkeypatch.setattr(image_guard, 'MODEL_SHA256', hashlib.sha256(data).hexdigest())
    monkeypatch.setattr('urllib.request.urlopen', opened(b'changed-model'))
    assert not image_guard.install_model() and not list(tmp_path.rglob('*.*'))
    monkeypatch.setattr('urllib.request.urlopen', opened(data))
    assert image_guard.install_model() and model.read_bytes() == data
    assert image_guard.install_model() and len(calls) == 2 and calls[0].startswith('https://')
    def offline(url, timeout): raise OSError('offline')
    model.unlink(); monkeypatch.setattr('urllib.request.urlopen', offline)
    assert not image_guard.install_model()


@pytest.mark.parametrize('supported,expected', [(True, 1), (None, 0)], ids=['download-failed', 'python-without-ocr'])
def test_init_fails_only_when_the_model_should_have_been_prepared(tmp_path, monkeypatch, supported, expected):
    import runpy
    copy = tmp_path/'app/core/material_image_guard.py'  # Its model folder is then inside tmp_path.
    copy.parent.mkdir(parents=True)
    copy.write_bytes(Path(image_guard.__file__).read_bytes())
    def offline(url, timeout): raise OSError('offline')
    monkeypatch.setattr('urllib.request.urlopen', offline)
    monkeypatch.setattr('importlib.util.find_spec', lambda name: supported)
    with pytest.raises(SystemExit) as stopped: runpy.run_path(str(copy), run_name='__main__')
    assert stopped.value.code == expected
