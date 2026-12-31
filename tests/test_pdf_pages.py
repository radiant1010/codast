"""PDF pages that text cannot represent become masked pictures one by one, without failing the document."""
import io
import json
import re
import time

import pypdfium2
import pytest
from PIL import Image

from app.core import material_image_guard as image_guard, material_pdf
from app.core.data_guard import GuardOptions
from app.core.material_extract import extract
from app.core.materials import Materials
from app.core.storage import Storage
from tests.test_image_guard import drawn, encoded, needs_model, seen
from tests.test_pdf_materials import TABLE, inherited_korean_font_pdf, pdf_bytes
from tests.test_protected_assets import files, scripted_worker

DENSE = b'0 0 m 1 1 l S\n'*10001


def scanned(*lines):
    stream = io.BytesIO()
    drawn(lines or ['안내'], 40, width=1200).save(stream, 'PDF', resolution=150)
    return stream.getvalue()


def joined(*documents):
    result = pypdfium2.PdfDocument.new()
    for document in documents: result.import_pages(pypdfium2.PdfDocument(document))
    stream = io.BytesIO(); result.save(stream)
    return stream.getvalue()


def text_page(*lines, start=700, extra=b''):
    body = b'\n'.join(b'BT /F1 12 Tf 60 %d Td (%s) Tj ET' % (start-20*n, line) for n, line in enumerate(lines))
    return pdf_bytes([extra+body])


def with_picture(document):
    """Place a small picture on the first page of an ordinary text document."""
    source = pypdfium2.PdfDocument(document)
    stream = io.BytesIO(); drawn(['가나다상사'], 40, width=600).save(stream, 'JPEG'); stream.seek(0)
    picture = pypdfium2.PdfImage.new(source)
    picture.load_jpeg(stream)
    picture.set_matrix(pypdfium2.PdfMatrix().scale(300, 60).translate(100, 100))
    page = source[0]; page.insert_obj(picture); page.gen_content()
    output = io.BytesIO(); source.save(output)
    return output.getvalue()


def pictures(parts):
    return [(part.location, part.text) for part in parts if part.image]


def pages(parts):
    return {number: ' '.join(part.text for part in parts if not part.image and part.location.startswith(f'P{number}')) for number in range(1, 10)}


@pytest.fixture
def store(tmp_path):
    store = Materials(Storage(tmp_path/'runtime'/'data.sqlite3'))
    store.configure('one', GuardOptions(privacy_mode='replace'))
    return store


def test_only_problem_pages_turn_into_pictures():
    dense = inherited_korean_font_pdf(DENSE, table=True)
    source = joined(pdf_bytes([TABLE]), scanned(), dense, with_picture(text_page(b'Plain sentence with a logo')), text_page(b'Last ordinary page'))
    parts, omissions = extract('mixed.pdf', source)
    assert pictures(parts) == [('P2I1', 'PDF 2/5페이지'), ('P3I1', 'PDF 3/5페이지'), ('P4I1', 'PDF 4/5페이지')]
    text = pages(parts)
    assert 'Sample Person' in text[1] and 'Last ordinary page' in text[5]
    # A dense page loses its table fields, so none of its text may continue unprotected.
    assert text[2] == text[3] == '' and 'Plain sentence with a logo' in text[4]
    assert not any('OCR 미지원' in item for item in omissions)


def test_rendered_pages_stay_readable_and_bounded():
    part = next(part for part in extract('page.pdf', pdf_bytes([DENSE]))[0] if part.image)
    image = Image.open(io.BytesIO(part.image[0]))
    assert image.format == 'PNG' and image.size == (1500, 2000)
    small = next(part for part in extract('scan.pdf', scanned())[0] if part.image)
    width, height = pypdfium2.PdfDocument(scanned())[0].get_size()
    assert Image.open(io.BytesIO(small.image[0])).width == pytest.approx(width*200/72, abs=2)


def test_pages_with_unrecoverable_characters_turn_into_pictures():
    font = b'<< /Type /Font /Subtype /Type0 /BaseFont /Fixture /Encoding /Identity-H /DescendantFonts [4 0 R] >>'
    descendant = (b'<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Fixture /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> '
                  b'/DW 1000 >>')
    source = pdf_bytes([b'BT /F1 12 Tf 50 600 Td <0101010201030104010501060107> Tj ET'], font, [descendant])
    parts, _ = extract('broken.pdf', source)
    assert pictures(parts) == [('P1I1', 'PDF 1/1페이지')] and pages(parts)[1] == ''


def test_a_page_with_more_tables_than_the_limit_turns_into_a_picture():
    def boxes(count):
        """Separate two-cell tables with text in each of them, ten to a row."""
        spots = [(40+52*(n%10), 740-50*(n//10)) for n in range(count)]
        return pdf_bytes([b'\n'.join(b'%d %d 20 14 re %d %d 20 14 re S BT /F1 8 Tf %d %d Td (ab) Tj ET' % (x, y, x+20, y, x+3, y+4) for x, y in spots)])
    parts, _ = extract('tables.pdf', boxes(100))
    assert not pictures(parts) and len({part.location.split('R')[0] for part in parts}) == 100
    parts, _ = extract('tables.pdf', boxes(101))
    assert [part.location for part in parts] == ['P1I1']


def test_columns_without_rules_keep_text_and_add_a_picture():
    def rows(left, right): return b''.join(b'BT /F1 11 Tf %d %d Td (%s) Tj ET\n' % (x, 740-16*n, text) for n in range(12) for x, text in ((50, left), (330, right)))
    parts, _ = extract('columns.pdf', pdf_bytes([rows(b'Left column sentence here', b'Right column sentence here')]))
    assert pictures(parts) == [('P1I1', 'PDF 1/1페이지')] and 'Left column' in pages(parts)[1]
    ordinary = b''.join(b'BT /F1 11 Tf 50 %d Td (An ordinary paragraph that fills the whole line from left to right) Tj ET\n' % (740-16*n) for n in range(12))
    assert not pictures(extract('ordinary.pdf', pdf_bytes([ordinary]))[0])


def test_shared_empty_strip_decides_columns():
    def line(*words): return {'chars': [dict(text='x', x0=x, x1=x+5) for start, end in words for x in range(start, end, 5)]}
    columns = lambda *lines: material_pdf._unruled_columns(list(lines), 0, 600)
    two, full = line((50, 250), (330, 550)), line((50, 550))
    assert columns(*[two]*5) and not columns(*[two]*4)
    # Headings may cross the strip, running paragraphs may not.
    assert columns(*[two]*6, full, full) and not columns(*[two]*6, *[full]*3)
    # Gaps at changing places, margins and short lines are ordinary writing.
    assert not columns(*[line((50, 200+n*30), (230+n*30, 550)) for n in range(8)])
    assert not columns(*[line((50, 60), (90, 550))]*8) and not columns(*[line((50, 90))]*8) and not columns()


def test_outlined_text_without_characters_is_captured_and_blank_pages_are_reported():
    parts, omissions = extract('outline.pdf', joined(pdf_bytes([b'100 100 200 50 re f 120 300 m 200 380 260 200 300 300 c S']), pdf_bytes([b'']), pdf_bytes([TABLE])))
    assert pictures(parts) == [('P1I1', 'PDF 1/3페이지')]
    assert any('2페이지' in item and '텍스트' in item for item in omissions)


def test_capture_size_limit_leaves_later_pages_out(monkeypatch, store):
    monkeypatch.setattr(image_guard, '_worker', scripted_worker)
    monkeypatch.setattr(material_pdf, '_read_pdf', small_budget)
    parts, _ = extract('many.pdf', joined(scanned(), scanned(), pdf_bytes([TABLE])))
    assert [part.image[0] if isinstance(part.image[0], str) else 'png' for part in parts if part.image] == ['png', 'size']


read_pdf = material_pdf._read_pdf


def small_budget(content, sender):
    material_pdf.CAPTURE_BYTES = 1
    read_pdf(content, sender)


def small_memory(content, sender):
    image_guard.MAX_MEMORY = 96*1024*1024
    read_pdf(content, sender)


def test_pdf_worker_has_a_memory_limit(monkeypatch):
    monkeypatch.setattr(material_pdf, '_read_pdf', small_memory)
    with pytest.raises(ValueError, match='PDF'):
        extract('heavy.pdf', pdf_bytes([DENSE*8]))


def slow_pages(content, sender):
    for _ in range(4): time.sleep(.6); sender.send('page')
    sender.send((True, [('P1L1', 'done', '')], [])); sender.close()


def test_rendering_time_is_added_per_captured_page(monkeypatch):
    monkeypatch.setattr(material_pdf, '_read_pdf', slow_pages)
    monkeypatch.setattr(material_pdf, 'PDF_TIMEOUT', 2)
    assert extract('slow.pdf', b'%PDF-')[0][0].text == 'done'
    monkeypatch.setattr(material_pdf, 'PAGE_SECONDS', 0)
    with pytest.raises(ValueError, match='시간'):
        extract('slow.pdf', b'%PDF-')


@needs_model
def test_mixed_document_is_saved_with_masked_pages_and_page_numbers(store):
    secrets = ['주민번호 900101-1234567', '전화번호 010-1234-5678', 'user@example.com']
    table = TABLE.replace(b'(name)', b'(phone)').replace(b'(Sample Person)', b'(010-1234-5678)')
    source = joined(pdf_bytes([table]), scanned(*secrets), inherited_korean_font_pdf(DENSE, table=True), text_page(b'End'))
    report = store.import_file('one', 'mixed.pdf', source)
    content = store.read('one', report['id'])['content']
    assert 'PDF 4페이지 중 2페이지(2, 3쪽)를 패턴 B 마스킹 이미지로 전환했습니다.' in report['notices']
    assert '| phone | request |' in content and '[전화_01]' in content and '010-1234' not in content
    assert re.search(r'# PDF 페이지 2\n\n!\[PDF 2/4페이지\]\(asset:[a-f0-9]{32}\.png\)\n\n# PDF 페이지 3\n\n!\[', content)
    text = {asset['label']: ' '.join(seen(store.asset('one', report['id'], asset['id'])[1])) for asset in report['assets']}
    assert '[전화_01]' in text['PDF 2/4페이지'] and '[식별번호_01]' in text['PDF 2/4페이지'] and '[이메일_01]' in text['PDF 2/4페이지']
    # The dense page protects its name column by position, as the text table would.
    assert 'Sample' not in text['PDF 3/4페이지'] and '[인물_01]' in text['PDF 3/4페이지'] and 'Delivery request' in text['PDF 3/4페이지']
    everything = json.dumps(report, ensure_ascii=False)+content+' '.join(text.values())
    assert not any(value in everything for value in ('900101', '5678', 'user@', 'Sample Person'))


def test_scan_without_ocr_is_refused_instead_of_passed_through(store, monkeypatch, tmp_path):
    monkeypatch.setattr(image_guard, 'MODEL', tmp_path/'missing.onnx')
    with pytest.raises(ValueError, match='OCR 모델'):
        store.import_file('one', 'scan.pdf', scanned('010-1234-5678'))
    assert store.list('one') == [] and files(store) == []
