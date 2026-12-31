"""Office extraction: calculated values, real header rows, hidden text containers and visual notices."""
import io
import json
import re
import zipfile

import pytest

from app.core.data_guard import GuardOptions, guard
from app.core.material_extract import extract
from app.core.material_markdown import to_markdown
from app.main import create_app


def saved(document):
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def rewrite(content, name, change):
    """Edit one package part, for files Office writes but the Python writers cannot."""
    stream = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as source, zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as target:
        for entry in source.infolist():
            data = source.read(entry)
            target.writestr(entry.filename, change(data.decode()).encode() if entry.filename == name else data)
    return stream.getvalue()


def cached(content, values, sheet=1):
    """Add the calculated values that Excel stores next to each formula."""
    def change(xml):
        for cell, value in values.items():
            kind = ' t="str"' if isinstance(value, str) else ''
            xml, count = re.subn(r'<c r="'+cell+r'"([^>]*)>(<f>.*?</f>)<v\s*(?:/>|></v>)',
                                 rf'<c r="{cell}"\1{kind}>\2<v>{value}</v>', xml)
            assert count == 1, cell
        return xml
    return rewrite(content, f'xl/worksheets/sheet{sheet}.xml', change)


def workbook(*sheets):
    from openpyxl import Workbook
    book = Workbook()
    book.remove(book.active)
    for rows in sheets:
        sheet = book.create_sheet()
        for row in rows:
            sheet.append(row)
    return book


def picture(color='white', size=(40, 20)):
    from PIL import Image
    stream = io.BytesIO()
    Image.new('RGB', size, color).save(stream, 'PNG')
    stream.seek(0)
    return stream


def read(name, content, options=None):
    notices = []
    parts, omissions = extract(name, content, options, notices)
    return parts, omissions, notices


def markdown(name, content, options=None):
    report = guard(read(name, content, options)[0], options or GuardOptions())
    return to_markdown(report['parts'], name[name.rindex('.'):])


# XLSX -----------------------------------------------------------------------

def test_formula_cells_use_the_calculated_values_saved_by_excel():
    content = cached(saved(workbook([['항목', '금액'], ['A', 10], ['B', 50], ['합계', '=SUM(B2:B3)']])), {'B4': 60})
    parts, omissions, notices = read('sum.xlsx', content)
    assert '| 합계 | 60 |' in markdown('sum.xlsx', content)
    assert not notices and not any('수식' in item for item in omissions)
    assert '=SUM' not in ' '.join(part.text for part in parts)


def test_formula_without_a_calculated_value_is_marked_and_counted_per_sheet():
    book = workbook([['항목', '금액'], ['A', 10]], [['항목', '금액'], ['합계', '=1+1'], ['평균', '=2+2'], ['빈 결과', '=T(A9)']])
    content = cached(saved(book), {'B4': ''}, sheet=2)
    text = markdown('new.xlsx', content)
    assert '| 합계 | [수식: 계산값 미저장] |' in text and '=1+1' not in text
    assert '| 빈 결과 |  |' in text
    notices = read('new.xlsx', content)[2]
    assert len(notices) == 1 and '시트 2' in notices[0] and '2개' in notices[0] and '시트 1' not in notices[0]


def titled_sheet():
    book = workbook([['2026년 고객 명단', None, None, None], [], ['번호', '고객 정보', None, '비고'], [None, '이름', '전화번호', None],
                     [1, '홍길동', '010-1234-5678', '첫 방문'], [2, '김철수', '010-2222-3333', None]])
    sheet = book.worksheets[0]
    for area in ['A1:D1', 'A3:A4', 'B3:C3', 'D3:D4']:
        sheet.merge_cells(area)
    return book


def test_header_row_below_titles_and_merged_cells_drives_masking():
    content = saved(titled_sheet())
    fields = {part.location: part.field for part in read('list.xlsx', content)[0]}
    assert fields['S1!R5C2'] == '이름' and fields['S1!R5C3'] == '전화번호'
    assert fields['S1!R5C1'] == '번호' and fields['S1!R5C4'] == '비고'
    text = markdown('list.xlsx', content)
    assert '2026년 고객 명단\n' in text
    assert '| 번호 | 이름 | 전화번호 | 비고 |\n| --- | --- | --- | --- |\n| 1 | [이름] | [전화번호] | 첫 방문 |' in text
    assert '홍길동' not in text and '김철수' not in text


def test_known_group_label_protects_columns_with_unknown_leaf_labels():
    book = workbook([['번호', '이름', None], [None, '한글', '영문'], [1, '홍길동', 'Gildong Hong'], [2, '김철수', 'Chulsoo Kim']])
    book.worksheets[0].merge_cells('B1:C1')
    book.worksheets[0].merge_cells('A1:A2')
    text = markdown('group.xlsx', saved(book))
    assert '| 번호 | 한글 | 영문 |' in text
    assert not any(value in text for value in ['홍길동', 'Gildong', '김철수', 'Chulsoo'])


def test_user_defined_field_names_also_identify_the_header_row():
    options = GuardOptions(fields=[{'field': '담당', 'kind': 'name'}])
    content = saved(workbook([['보고서', '요약', '초안'], ['순번', '담당', '금액'], [1, '홍길동', 100]]))
    assert '홍길동' not in markdown('custom.xlsx', content, options)


def test_first_row_stays_the_header_when_nothing_better_exists():
    content = saved(workbook([['구분', 2024, 2025], ['매출', '많음', '적음'], ['비용', '적음', '많음']]))
    assert '| 구분 | 2024 | 2025 |\n| --- |' in markdown('years.xlsx', content)
    numbers = saved(workbook([[1, 2], [3, 4]]))
    assert '| 1 | 2 |\n| --- |' in markdown('numbers.xlsx', numbers)


def test_rows_above_a_later_header_keep_the_protection_of_their_own_labels():
    book = workbook([['이름', '메모'], ['홍길동', 'x'], ['김철수', 'y'], [], ['이름', '전화번호', '이메일'], ['박영희', '010-1111-2222', 'a@b.co']])
    text = markdown('stacked.xlsx', saved(book))
    assert not any(value in text for value in ['홍길동', '김철수', '박영희'])
    assert '| 이름 | 전화번호 | 이메일 |' in text


def test_column_listing_field_names_is_data_not_a_header():
    rows = [['컬럼', '설명', '형식'], ['user_id', '사용자ID', 'varchar'], ['name', '이름', 'varchar'], ['phone', '전화번호', 'varchar']]
    text = markdown('definition.xlsx', saved(workbook(rows)))
    assert '| 컬럼 | 설명 | 형식 |' in text and '| phone | 전화번호 | varchar |' in text


def test_merged_group_labels_repeat_for_each_data_row_but_wide_cells_do_not():
    book = workbook([['부서', '이름', '업무'], ['영업', '홍길동', '상담'], [None, '김철수', '계약'], ['소계', None, None]])
    book.worksheets[0].merge_cells('A2:A3')
    book.worksheets[0].merge_cells('A4:C4')
    text = markdown('merged.xlsx', saved(book))
    assert '| 영업 | [이름] | 상담 |\n| 영업 | [이름] | 계약 |\n| 소계 |  |  |' in text


def test_merged_header_from_an_unselected_column_still_protects_the_selected_one():
    book = workbook([['이름', None, '메모'], ['홍', '길동', 'x']])
    book.worksheets[0].merge_cells('A1:B1')
    options = GuardOptions(excel_sheets=[{'sheet': 1, 'columns': [2, 3]}])
    text = markdown('selected.xlsx', saved(book), options)
    assert '길동' not in text and '| 이름 | 메모 |' in text


def visual_book():
    from openpyxl.chart import BarChart, Reference
    from openpyxl.drawing.image import Image
    book = workbook([['항목', '값'], ['A', 1]], [['항목', '값'], ['B', 2]], [['숨김', '값'], ['C', 3]])
    first, second, hidden = book.worksheets
    hidden.sheet_state = 'hidden'
    hidden.add_image(Image(picture()), 'D2')
    second.add_image(Image(picture()), 'D2')
    chart = BarChart()
    chart.add_data(Reference(second, min_col=2, min_row=1, max_row=2), titles_from_data=True)
    second.add_chart(chart, 'D10')
    return book


def test_images_charts_and_shapes_are_reported_with_the_visible_sheet_number():
    content = saved(visual_book())
    parts, _, notices = read('visual.xlsx', content)
    # Pictures are announced once their masking result is known; hidden sheets stay out completely.
    assert [part.text for part in parts if part.image] == ['엑셀 시트 2 이미지 1 (D2)']
    assert len(notices) == 1 and '시트 2에 차트 1건이' in notices[0] and 'PDF' in notices[0]
    assert '시트 1' not in notices[0] and '시트 3' not in notices[0]
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        name = next(n for n in archive.namelist() if n.startswith('xl/drawings/drawing') and b'graphicFrame' in archive.read(n))
        prefix = 'xdr:' if b'<xdr:graphicFrame' in archive.read(name) else ''
    shape = f'<{prefix}sp/><{prefix}cxnSp/>'
    content = rewrite(content, name, lambda xml: xml.replace(f'<{prefix}graphicFrame', shape+f'<{prefix}graphicFrame', 1))
    assert '도형 2건' in read('shapes.xlsx', content)[2][0]
    selection = GuardOptions(excel_sheets=[{'sheet': 1}])
    assert read('visual.xlsx', content, selection)[2] == []


def test_chart_only_sheets_are_not_dropped_silently():
    from openpyxl.chart import BarChart, Reference
    book = workbook([['항목', '값'], ['A', 1]])
    chart = BarChart()
    chart.add_data(Reference(book.worksheets[0], min_col=2, min_row=1, max_row=2))
    book.create_chartsheet().add_chart(chart)
    notices = read('chartsheet.xlsx', saved(book))[2]
    assert len(notices) == 1 and '차트 시트' in notices[0] and '1건' in notices[0]


def test_plain_workbook_has_no_notices():
    assert read('plain.xlsx', saved(workbook([['항목'], ['A']])))[2] == []


def test_wide_blank_formatting_does_not_spend_the_cell_limit():
    from openpyxl.styles import Font
    book = workbook([['항목', '값'], ['A', 1]])
    sheet = book.worksheets[0]
    sheet.cell(1048576, 1).font = Font(bold=True)
    sheet.cell(3, 16384).font = Font(bold=True)
    assert '| A | 1 |' in markdown('formatted.xlsx', saved(book))


def test_wrong_stored_dimensions_do_not_hide_rows():
    content = rewrite(saved(workbook([['항목', '값'], ['A', 1], ['B', 2]])), 'xl/worksheets/sheet1.xml',
                      lambda xml: re.sub(r'<dimension ref="[^"]*"', '<dimension ref="A1"', xml))
    assert '| B | 2 |' in markdown('dimension.xlsx', content)


@pytest.mark.parametrize('rows', [[['값']*50]*401, [['가'*200]*7]*100])
def test_limit_errors_name_the_sheet_without_source_text(rows):
    with pytest.raises(ValueError) as error:
        extract('large.xlsx', saved(workbook([['항목'], ['A']], rows)))
    assert '시트 2' in str(error.value) and '가가' not in str(error.value) and '값값' not in str(error.value)


# DOCX -----------------------------------------------------------------------

TEXT_BOX = '''<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
 xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" xmlns:v="urn:schemas-microsoft-com:vml">
<mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wps:wsp><wps:txbx><w:txbxContent>
<w:p><w:r><w:t>이름: 홍길동</w:t></w:r></w:p></w:txbxContent></wps:txbx></wps:wsp></w:drawing></mc:Choice>
<mc:Fallback><w:pict><v:textbox><w:txbxContent><w:p><w:r><w:t>이름: 홍길동</w:t></w:r></w:p></w:txbxContent></v:textbox></w:pict>
</mc:Fallback></mc:AlternateContent></w:r>'''
CONTROL = '''<w:sdt xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:sdtContent>
<w:p><w:r><w:t>양식 입력란</w:t></w:r></w:p></w:sdtContent></w:sdt>'''


def test_docx_text_boxes_and_content_controls_are_read_once():
    from docx import Document
    from docx.oxml import parse_xml
    document = Document()
    document.add_paragraph('앞 문단')._p.append(parse_xml(TEXT_BOX))
    document.add_paragraph('뒤 문단')._p.addnext(parse_xml(CONTROL))
    parts = read('box.docx', saved(document))[0]
    assert [part.text for part in parts] == ['앞 문단', '이름: 홍길동', '뒤 문단', '양식 입력란']
    assert '이름: [이름]' in markdown('box.docx', saved(document))


def test_docx_nested_tables_keep_their_own_headers():
    from docx import Document
    document = Document()
    outer = document.add_table(rows=2, cols=2)
    for cell, value in zip(outer.rows[0].cells, ['구분', '내용']):
        cell.text = value
    outer.cell(1, 0).text = '연락망'
    inner = outer.cell(1, 1).add_table(rows=2, cols=2)
    for row, values in zip(inner.rows, [['이름', '업무'], ['홍길동', '상담']]):
        for cell, value in zip(row.cells, values):
            cell.text = value
    text = markdown('nested.docx', saved(document))
    assert '| 구분 | 내용 |' in text and '| 연락망 | [표 T2] |' in text
    assert '## T2\n\n| 이름 | 업무 |\n| --- | --- |\n| [이름] | 상담 |' in text


def test_docx_merged_cells_appear_once_and_still_protect_their_columns():
    from docx import Document
    document = Document()
    table = document.add_table(rows=4, cols=3)
    for row, values in zip(table.rows, [['부서', '이름', ''], ['', '한글', '영문'], ['영업', '홍길동', 'Gildong'], ['', '김철수', 'Chulsoo']]):
        for cell, value in zip(row.cells, values):
            cell.text = value
    table.cell(0, 1).merge(table.cell(0, 2))
    table.cell(0, 0).merge(table.cell(1, 0))
    table.cell(2, 0).merge(table.cell(3, 0))
    parts = read('merged.docx', saved(document))[0]
    assert [part.text.strip() for part in parts].count('영업') == 1
    assert [part.text.strip() for part in parts].count('부서') == 1
    text = markdown('merged.docx', saved(document))
    assert not any(value in text for value in ['홍길동', 'Gildong', '김철수', 'Chulsoo'])


def test_docx_outline_levels_make_headings_for_korean_styles():
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml import parse_xml
    document = Document()
    outline = '<w:outlineLvl xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" w:val="%d"/>'
    style = document.styles.add_style('큰 제목', WD_STYLE_TYPE.PARAGRAPH)
    style.element.get_or_add_pPr().append(parse_xml(outline % 1))
    derived = document.styles.add_style('작은 제목', WD_STYLE_TYPE.PARAGRAPH)
    derived.base_style = style
    document.add_paragraph('첫째', style=style)
    document.add_paragraph('둘째', style=derived)
    document.add_paragraph('셋째')._p.get_or_add_pPr().append(parse_xml(outline % 0))
    document.add_paragraph('넷째')._p.get_or_add_pPr().append(parse_xml(outline % 9))
    document.add_heading('다섯째', 3)
    assert markdown('outline.docx', saved(document)) == '## 첫째\n\n## 둘째\n\n# 셋째\n\n넷째\n\n### 다섯째'


def test_docx_headers_and_footers_are_included_once_and_guarded():
    from docx import Document
    document = Document()
    document.add_paragraph('본문')
    document.sections[0].header.paragraphs[0].text = '담당 010-1234-5678'
    document.sections[0].footer.paragraphs[0].text = '사내 한정'
    document.add_section()
    text = markdown('header.docx', saved(document))
    assert text.count('사내 한정') == 1 and '[전화번호]' in text and '010-1234' not in text
    assert text.index('본문') < text.index('머리말, 꼬리말') < text.index('담당')


def test_docx_images_are_reported():
    from docx import Document
    document = Document()
    document.add_paragraph('본문')
    document.add_picture(picture())
    document.add_picture(picture('red'))
    parts = [part for part in read('image.docx', saved(document))[0] if part.image]
    assert [part.text for part in parts] == ['워드 문서 이미지 1', '워드 문서 이미지 2']
    assert parts[1].image == (picture('red').getvalue(), None)


def test_docx_pictures_in_tables_headers_and_old_markup_are_found_but_deleted_ones_are_not():
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls, qn
    document = Document()
    table = document.add_table(1, 1)
    table.cell(0, 0).paragraphs[0].add_run().add_picture(picture('blue'))
    document.sections[0].header.paragraphs[0].add_run().add_picture(picture('green'))
    removed = document.add_paragraph()
    removed.add_run().add_picture(picture('red'))
    deletion = parse_xml(f'<w:del {nsdecls("w")} w:id="1" w:author="a"/>')
    run = removed.runs[0]._r
    run.addprevious(deletion); deletion.append(run)
    identity, _ = document.part.get_or_add_image(picture('black'))
    document.add_paragraph()._p.append(parse_xml(
        f'<w:r {nsdecls("w")} xmlns:v="urn:schemas-microsoft-com:vml" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<w:pict><v:shape><v:imagedata r:id="{identity}" cropleft="32768f" cropright="-1"/></v:shape></w:pict></w:r>'))
    linked = document.add_paragraph()
    linked.add_run().add_picture(picture('white'))
    blip = next(linked._p.iter(qn('a:blip')))
    outside = document.part.relate_to('https://example.com/a.png', 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image', is_external=True)
    del blip.attrib[qn('r:embed')]; blip.set(qn('r:link'), outside); blip.set(qn('r:id'), outside)
    found = [part.image for part in read('many.docx', saved(document))[0] if part.image]
    assert found == [(picture('blue').getvalue(), None), (picture('black').getvalue(), (.5, 0, 0, 0)), ('link', None), (picture('green').getvalue(), None)]


# PPTX -----------------------------------------------------------------------

def test_pptx_reads_shapes_top_to_bottom_then_left_to_right_with_notes():
    from pptx import Presentation
    from pptx.util import Inches
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    for text, left, top in [('아래', 1, 5), ('위 오른쪽', 5, 1.02), ('위 왼쪽', 1, 1.05), ('가운데', 1, 3)]:
        slide.shapes.add_textbox(Inches(left), Inches(top), Inches(2), Inches(.5)).text = text
    slide.notes_slide.notes_text_frame.text = '이름: 홍길동\n발표 순서 안내'
    deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, Inches(1), Inches(1)).text = '둘째 장'
    parts = read('order.pptx', saved(deck))[0]
    assert [part.text for part in parts] == ['위 왼쪽', '위 오른쪽', '가운데', '아래', '[발표자 노트]', '이름: 홍길동\n발표 순서 안내', '둘째 장']
    text = markdown('order.pptx', saved(deck))
    assert '이름: [이름]' in text and '홍길동' not in text
    assert text.index('발표 순서 안내') < text.index('# PPT 슬라이드 2')


def test_pptx_images_and_charts_are_reported_with_slide_numbers():
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, Inches(1), Inches(1)).text = '글자만'
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_picture(picture(), 0, 0)
    data = CategoryChartData()
    data.categories = ['A']
    data.add_series('s', [1])
    slide.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, 0, 0, Inches(3), Inches(3), data)
    group = slide.shapes.add_group_shape()
    group.shapes.add_picture(picture('red'), 0, 0)
    from pptx.oxml import parse_xml
    identity = slide.part.get_or_add_image_part(picture('blue'))[1]
    slide.element.cSld.insert(0, parse_xml(
        '<p:bg xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><p:bgPr><a:blipFill><a:blip r:embed="{identity}"/></a:blipFill></p:bgPr></p:bg>'))
    parts, _, notices = read('visual.pptx', saved(deck))
    assert [(part.text, part.image[0]) for part in parts if part.image] == [
        (f'PPT 슬라이드 2 이미지 {n}', picture(color).getvalue()) for n, color in enumerate(['blue', 'white', 'red'], 1)]
    assert len(notices) == 1 and '슬라이드 2에 차트 1건' in notices[0] and '슬라이드 1' not in notices[0]


# Storage and Markdown -------------------------------------------------------

def test_notices_are_saved_in_the_report_without_source_values(tmp_path):
    harness = create_app(tmp_path/'ws').state.harness
    harness.projects.create('one')
    report = harness.materials.import_file('one', '홍길동.xlsx', saved(visual_book()))
    assert '시트 2' in report['notices'][0] and '이미지 1건' in report['notices'][0]
    assert harness.materials.list('one')[0]['notices'] == report['notices']
    assert '홍길동' not in json.dumps(report, ensure_ascii=False)
    assert harness.materials.import_file('one', 'plain.txt', b'text')['notices'] == []


def test_literal_hash_text_does_not_become_a_heading():
    from docx import Document
    document = Document()
    document.add_paragraph('# 실제 제목 아님')
    assert markdown('literal.docx', saved(document)) == '\\# 실제 제목 아님'


def test_markdown_conversion_does_not_load_the_html_converter():
    import subprocess
    import sys
    script = ("import sys\nfrom app.core.material_markdown import to_markdown\n"
              "to_markdown([{'location':'R1C1','text':'a','heading':0,'header':1}], '.csv')\n"
              "raise SystemExit('markitdown' in sys.modules)")
    assert subprocess.run([sys.executable, '-c', script], timeout=30).returncode == 0
