"""Bounded in-memory text extraction. Originals are never copied to the workspace."""
from bisect import bisect_right
from collections import Counter
import csv
import io
import re
from pathlib import Path
import zipfile
from app.core.data_guard import GuardOptions, Part, field_kind

MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 120000
MAX_PARTS = 20000
SUFFIXES = {'.txt','.md','.csv','.xlsx','.docx','.pptx','.pdf'}
VISUALS = {'chart': '차트', 'sp': '도형', 'cxnSp': '도형', 'relIds': '도형', 'wsp': '도형'}


class _Limit(ValueError):
    """A message of our own that names a place, never source text, so it can reach the user."""


class _Output:
    """Collect bounded parts, pictures for masking and the places whose drawings cannot be converted."""

    def __init__(self, options, notices, checkpoint):
        self.options, self.notices, self.checkpoint = options, notices, checkpoint
        self.parts, self.omissions, self.visuals = [], [], []
        self.place, self.size = '파일', 0

    def limit(self, reason):
        raise _Limit(f'{self.place}에서 {reason} 한도를 초과했습니다. 필요한 시트나 페이지만 나누어 첨부하세요.')

    def add(self, location, text, field='', heading=0, header=1, keep=False):
        self.checkpoint()
        text = str(text) if text is not None else ''
        if len(text) > 16000: self.limit('한 셀이나 문단의 글자 수(16,000자)')
        self.size += len(text)
        if self.size > MAX_TEXT: self.limit(f'추출한 글자 수({MAX_TEXT:,}자)')
        # Empty headers preserve column positions without retaining every blank cell.
        if text.strip() or keep:
            if len(self.parts) >= MAX_PARTS: self.limit(f'값이 있는 셀과 문단 수({MAX_PARTS:,}개)')
            self.parts.append(Part(location, text, str(field or ''), heading, header))

    def picture(self, location, label, picture):
        self.add(location, label)
        self.parts[-1].image = picture

    def table(self, prefix, rows, merges=(), fill=False, columns=()):
        """Emit {row: {column: value}}, naming each column from the detected header and its merges."""
        rows = {row: cells for row, cells in rows.items() if cells}
        if not rows: return
        merges = [(*area, rows[area[0]][area[1]]) for area in merges if area[1] in rows.get(area[0], {})]
        header = _header_row(rows, merges, self.options)
        for top, left, bottom, _, _ in merges:
            if top < header <= bottom:
                rows[header][left] = rows[top].pop(left)
        labels = {column: str(value) for column, value in rows[header].items()}
        width = max(column for cells in rows.values() for column in cells)
        for top, left, bottom, right, value in merges:
            for column in range(left, min(right, width)+1) if top <= header and right > left else ():
                if bottom >= header:
                    labels.setdefault(column, str(value))
                    if fill: rows[header].setdefault(column, value)
                # A known group name protects its columns when the names below it are not recognized.
                elif field_kind(str(value), self.options) and not field_kind(labels.get(column, ''), self.options):
                    labels[column] = str(value)
        ordered = sorted(rows)
        for top, left, bottom, _, value in merges if fill else ():
            if top > header:
                for row in ordered[bisect_right(ordered, top):bisect_right(ordered, bottom)]:
                    self.checkpoint()
                    rows[row].setdefault(left, value)
        above = {}
        for row in ordered:
            cells = rows[row]
            fields = labels if row > header else above if row < header else {}
            for column in range(1, width+1) if row == header and width <= 1000 else sorted(cells):
                if not columns or column in columns:
                    self.add(f'{prefix}R{row}C{column}', cells.get(column), fields.get(column, ''), header=header, keep=row == header)
            # A smaller table above the detected header still protects its own rows.
            above.update({column: str(value) for column, value in cells.items() if field_kind(str(value), self.options)})

    def report_visuals(self, name):
        places = [place+'에 '+', '.join(f'{kind} {count}건' for kind in ('차트', '도형') if (count := counts[kind]))
                  for place, counts in self.visuals if counts.total()]
        if places:
            self.notices.append(name+', '.join(places[:10])+(f' 외 {len(places)-10}곳' if len(places) > 10 else '')
                                +'이 있습니다. 글자와 표, 이미지는 변환했으며, 차트와 도형까지 포함하려면 PDF로 저장해 첨부하세요.')


def _header_row(rows, merges, options):
    """Pick the row that names the columns; the first row stays the fallback."""
    top = sorted(rows)[:15]
    cells = {row: {**{left: value for start, left, end, _, value in merges if start < row <= end}, **rows[row]} for row in top}
    named = {row: {column for column, value in cells[row].items() if field_kind(str(value), options)} for row in top}
    # A column listing several field names is data, such as a table definition, not a header.
    repeated = Counter(column for columns in named.values() for column in columns)
    known = {row: sum(repeated[column] == 1 for column in named[row]) for row in top}
    width = max(len(values) for values in cells.values())
    header = next((row for row in top if len(cells[row]) >= max(2, width/2)), top[0])
    best = max(top, key=lambda row: known[row])
    if best != header and known[best] > known[header]:
        below = next((row for row in top if row > best), None)
        words = all(isinstance(value, str) for value in cells[best].values())
        contrast = below is not None and not all(isinstance(value, str) for value in cells[below].values())
        if known[best] >= 2 or (words and contrast):
            header = best
    # Side labels merged downwards show that wide header cells continue in the row below.
    if any(end == header and right > left for start, left, end, right, _ in merges if start <= header):
        deeper = max((end for start, _, end, _, _ in merges if start <= header < end <= header+2), default=header)
        header = deeper if deeper in rows else header
    return header


def _walk(node, stop=()):
    """Element names below a node, without comments or the duplicate copy kept for old Office versions."""
    for child in node:
        if isinstance(child.tag, str) and not child.tag.endswith('}Fallback'):
            name = child.tag.rpartition('}')[2]
            if name not in stop:
                yield name, child
                yield from _walk(child, stop)


def _pictures(node, load, stop=()):
    """Yield (bytes or a reason code, crop) in document order. load() resolves one relationship."""
    for name, child in _walk(node, stop):
        # Areas cropped away in Office are still in the file, so the crop must travel with the bytes.
        if name == 'blipFill':
            inner = {item.tag.rpartition('}')[2]: item for item in child if isinstance(item.tag, str)}
            source = inner.get('blip')
            if source is None: continue
            area = inner.get('srcRect')
            sides = [area.get(side, '0') if area is not None else '0' for side in 'ltrb']
            crop = [float(side.rstrip('%'))/(100 if side.endswith('%') else 100000) for side in sides]
        elif name == 'imagedata':
            source = child
            sides = [child.get('crop'+side, '0') for side in ('left', 'top', 'right', 'bottom')]
            crop = [float(side.rstrip('f'))/(65536 if side.endswith('f') else 1) for side in sides]
        else:
            continue
        # An empty fill without any reference shows nothing; a linked file is not part of the document.
        used = {key.rpartition('}')[2]: value for key, value in source.items() if '/relationships}' in key}
        if not used: continue
        content = load(used.get('embed') or used.get('id'))
        crop = tuple(max(0., side) for side in crop)
        yield ('link', None) if content is None else (content, crop if any(crop) else None)


def _related(part):
    """Read a picture part of a Word or PowerPoint file; links to outside files are never followed."""
    def load(identity):
        relation = part.rels[identity] if identity in part.rels else None
        return None if relation is None or relation.is_external else relation.target_part.blob
    return load


def _visuals(node):
    """Count visual elements, leaving out shapes whose text is already extracted."""
    counts = Counter()
    for name, child in _walk(node):
        if name == 'wsp' and any(inner == 'txbxContent' for inner, _ in _walk(child)): continue
        if name == 'sp' and 'presentationml' in child.tag and any(
                inner == 'ph' or (inner == 't' and (item.text or '').strip()) for inner, item in _walk(child)): continue
        if name in VISUALS: counts[VISUALS[name]] += 1
    return counts


def _scan_sheet(archive, path, checkpoint):
    """One bounded pass for what openpyxl's streaming reader hides: merges, extents, drawings and empty formulas."""
    from openpyxl.packaging.relationship import get_dependents, get_rels_path
    from openpyxl.utils.cell import coordinate_to_tuple, get_column_letter, range_boundaries
    from xml.etree.ElementTree import fromstring, iterparse
    merges, uncached, counts, pictures, last, columns, row, drawing = [], set(), Counter(), [], (0, 0), 0, 0, None
    with archive.open(path) as stream:
        for _, node in iterparse(stream):
            name = node.tag.rpartition('}')[2]
            if name == 'row':
                checkpoint()
                row, column = int(node.get('r', row+1)), 0
                for cell in node:
                    column = coordinate_to_tuple(cell.get('r'))[1] if cell.get('r') else column+1
                    columns = max(columns, column)
                    tags = {child.tag.rpartition('}')[2]: child for child in cell}
                    value = 'is' in tags or ('v' in tags and bool(tags['v'].text))
                    # Excel stores an empty text result as t="str"; only a missing result needs a notice.
                    if 'f' in tags and not value and cell.get('t') != 'str': uncached.add((row, column))
                    if value or 'f' in tags: last = max(last[0], row), max(last[1], column)
                    # ponytail: pictures placed in a cell use rich values; resolve them if users need these.
                    if cell.get('vm') and cell.get('t') == 'e': pictures.append((get_column_letter(column)+str(row), ('cell', None)))
                node.clear()
            elif name == 'mergeCell':
                left, top, right, bottom = range_boundaries(node.get('ref'))
                merges.append((top, left, bottom, right))
            elif name == 'drawing':
                drawing = next(value for key, value in node.items() if key.endswith('}id'))
    if drawing:
        target = get_dependents(archive, get_rels_path(path)).get(drawing).Target
        root = fromstring(archive.read(target))
        counts += _visuals(root)
        relations = get_rels_path(target)
        relations = get_dependents(archive, relations) if relations in archive.namelist() else None
        def load(identity):
            relation = relations.get(identity) if relations is not None else None
            return None if relation is None or relation.TargetMode == 'External' else archive.read(relation.Target)
        for anchor in root:
            start = {child.tag.rpartition('}')[2]: int(child.text) for name, item in _walk(anchor) if name == 'from' for child in item}
            cell = get_column_letter(start['col']+1)+str(start['row']+1) if start else ''
            pictures += [(cell, picture) for picture in _pictures(anchor, load)]
    return merges, uncached, counts, pictures, last, columns


def _read_xlsx(content, archive, out):
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
    pending = []
    try:
        selection = {item.sheet: item.columns for item in out.options.excel_sheets}
        for number in selection:
            if number > len(book.worksheets): raise ValueError('존재하지 않는 시트입니다.')
            if book.worksheets[number-1].sheet_state != 'visible': raise ValueError('숨김 시트는 선택할 수 없습니다.')
        for number, sheet in enumerate(book.worksheets, 1):
            out.place = f'시트 {number}'
            if sheet.sheet_state != 'visible':
                out.omissions.append(f'시트 {number}: 숨김 시트 제외'); continue
            if selection and number not in selection:
                out.omissions.append(f'시트 {number}: 선택하지 않아 제외'); continue
            chosen = set(selection.get(number, []))
            merges, uncached, counts, pictures, (height, width), available = _scan_sheet(archive, sheet._worksheet_path, out.checkpoint)
            if chosen:
                if max(chosen) > available: raise ValueError('존재하지 않는 열입니다.')
                out.omissions.append(f'시트 {number}: 선택한 열 번호 '+', '.join(map(str, sorted(chosen)))+'만 전달')
            out.visuals.append((out.place, counts))
            # Only the area holding values is read, so blank formatting cannot exhaust the limit.
            if height*width > 10_000_000: out.limit('값이 흩어진 범위(행과 열의 곱 10,000,000)')
            rows, stored, missing = {}, 0, 0
            for row_number, row in enumerate(sheet.iter_rows(max_row=height, max_col=width), 1) if height else ():
                out.checkpoint()
                for column, cell in enumerate(row, 1):
                    value = cell.value
                    wanted = not chosen or column in chosen
                    if value is None and (row_number, column) in uncached:
                        value = '[수식: 계산값 미저장]'
                        missing += wanted
                    if value is None or not str(value).strip(): continue
                    rows.setdefault(row_number, {})[column] = value
                    stored += wanted
                if stored > MAX_PARTS: out.limit(f'값이 있는 셀과 문단 수({MAX_PARTS:,}개)')
            if missing: pending.append(f'시트 {number}의 수식 셀 {missing}개')
            out.table(f'S{number}!', rows, merges, fill=True, columns=chosen)
            for index, (cell, picture) in enumerate(pictures, 1):
                # A picture can show columns the user did not choose to send.
                out.picture(f'S{number}I{index}', f'엑셀 시트 {number} 이미지 {index}'+(f' ({cell})' if cell else ''), ('columns', None) if chosen else picture)
        if book.chartsheets and not selection:
            out.visuals.append(('차트 시트', Counter({'차트': len(book.chartsheets)})))
    finally: book.close()
    out.omissions.append('주석 제외')
    out.report_visuals('엑셀 ')
    if pending:
        out.notices.append('엑셀 '+', '.join(pending)+'에 저장된 계산값이 없습니다. 엑셀에서 열어 저장한 뒤 다시 첨부하세요.')


def _read_docx(content, out):
    from docx import Document
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph
    document = Document(io.BytesIO(content))
    numbers = Counter()

    def blocks(node):
        """Paragraphs and tables in order, including those inside content controls."""
        for child in node:
            if child.tag in (qn('w:p'), qn('w:tbl'), qn('w:tr'), qn('w:tc')): yield child
            elif child.tag in (qn('w:sdt'), qn('w:sdtContent'), qn('w:customXml'), qn('w:ins')): yield from blocks(child)

    def text_of(node):
        pieces = []
        for child in node:
            name = child.tag.rpartition('}')[2] if isinstance(child.tag, str) else ''
            if name == 't': pieces.append(child.text or '')
            elif name in ('br', 'cr'): pieces.append('\n')
            elif name == 'tab': pieces.append('\t')
            elif name == 'noBreakHyphen': pieces.append('-')
            elif name not in ('', 'pPr', 'rPr', 'del', 'moveFrom', 'drawing', 'pict', 'object', 'AlternateContent'): pieces.append(text_of(child))
        return ''.join(pieces)

    def boxes(node):
        for child in node:
            if child.tag == qn('w:txbxContent'): yield child
            elif isinstance(child.tag, str) and not child.tag.endswith('}Fallback'): yield from boxes(child)

    def heading(node):
        style = Paragraph(node, document).style
        named = re.fullmatch(r'Heading ([1-6])', style.name or '') if style is not None else None
        sources = [node.pPr]
        for _ in range(11):  # Word allows ten inherited styles; a damaged file may loop.
            if style is None: break
            sources.append(style.element.pPr)
            style = style.base_style
        for source in sources:
            level = source.find(qn('w:outlineLvl')) if source is not None else None
            if level is not None:
                value = int(level.get(qn('w:val')))
                return 0 if value > 8 else min(value+1, 6)
        return int(named[1]) if named else 0

    def pictures(node, part):
        return list(_pictures(node, _related(part), ('txbxContent', 'del', 'moveFrom')))

    def show(found, location):
        for picture in found:
            numbers['I'] += 1
            out.picture(f'{location}I{numbers["I"]}', f'워드 문서 이미지 {numbers["I"]}', picture)

    def cell_text(cell, nested, found, part):
        lines = []
        for block in blocks(cell):
            if block.tag == qn('w:p'):
                found += pictures(block, part)
                lines += [text_of(block), *(cell_text(box, nested, found, part) for box in boxes(block))]
            else:
                numbers['T'] += 1
                nested.append((numbers['T'], block))
                lines.append(f'[표 T{numbers["T"]}]')
        return '\n'.join(line for line in lines if line.strip())

    def table(node, number, part):
        rows, merges, open_merges, nested, found = {}, [], {}, [], []
        for row_number, row in enumerate((child for child in blocks(node) if child.tag == qn('w:tr')), 1):
            before = row.find(qn('w:trPr')+'/'+qn('w:gridBefore'))
            column = 1+(int(before.get(qn('w:val'))) if before is not None else 0)
            for cell in blocks(row):
                span, merge = (cell.find(qn('w:tcPr')+'/'+qn(tag)) for tag in ('w:gridSpan', 'w:vMerge'))
                right = column+(int(span.get(qn('w:val'))) if span is not None else 1)-1
                if merge is not None and merge.get(qn('w:val')) != 'restart' and column in open_merges:
                    open_merges[column][2] = row_number
                else:
                    text = cell_text(cell, nested, found, part)
                    if text: rows.setdefault(row_number, {})[column] = text
                    merges.append(area := [row_number, column, row_number, right])
                    open_merges.pop(column, None)
                    if merge is not None: open_merges[column] = area
                column = right+1
        out.table(f'T{number}', rows, [area for area in merges if area[0] != area[2] or area[1] != area[3]])
        show(found, f'T{number}')
        for item in nested: table(item[1], item[0], part)

    def emit(node, part, prefix=''):
        for block in blocks(node):
            if block.tag == qn('w:p'):
                numbers['P'] += 1
                out.add(f'{prefix}P{numbers["P"]}', text_of(block), heading=heading(block))
                show(pictures(block, part), f'{prefix}P{numbers["P"]}')
                for box in boxes(block): emit(box, part, prefix)
            else:
                numbers['T'] += 1
                table(block, numbers['T'], part)

    body = document.element.body
    emit(body, document.part)
    counts, seen = _visuals(body), {('', ())}
    for section in document.sections:
        for prefix, name in (('H', 'header'), ('F', 'footer')):
            for variant in (name, 'first_page_'+name, 'even_page_'+name):
                story = getattr(section, variant)
                if story.is_linked_to_previous: continue
                part = story.part
                node = part.element
                counts += _visuals(node)
                story = ''.join(node.itertext()).strip(), tuple(_pictures(node, _related(part)))
                if story in seen: continue
                if len(seen) == 1: out.add('H0', '머리말, 꼬리말', heading=1)
                seen.add(story)
                emit(node, part, prefix)
    out.visuals.append(('워드 문서', counts))
    out.omissions.append('주석, 각주, 미주, 삭제된 변경 이력 제외')
    out.report_visuals('')


def _read_pptx(content, out):
    from pptx import Presentation
    deck = Presentation(io.BytesIO(content))
    numbers = Counter()

    def ordered(shapes):
        """Rows from top to bottom, each from left to right; 0.15 inch absorbs hand-placed offsets."""
        rows = []
        for shape in sorted(shapes, key=lambda shape: shape.top or 0):
            if not rows or (shape.top or 0)-rows[-1][0] > 137160: rows.append((shape.top or 0, []))
            rows[-1][1].append(shape)
        return [shape for _, row in rows for shape in sorted(row, key=lambda shape: shape.left or 0)]

    def show(node, part, slide):
        for picture in _pictures(node, _related(part)):
            numbers[slide] += 1
            out.picture(f'S{slide}I{numbers[slide]}', f'PPT 슬라이드 {slide} 이미지 {numbers[slide]}', picture)

    def shapes(items, prefix, slide):
        for number, shape in enumerate(ordered(items), 1):
            out.checkpoint()
            location = f'{prefix}T{number}'
            if hasattr(shape, 'shapes'): shapes(shape.shapes, location, slide)
            else: show(shape._element, shape.part, slide)
            if shape.has_text_frame: out.add(location, shape.text)
            if shape.has_table:
                rows, merges = {}, []
                for r, row in enumerate(shape.table.rows, 1):
                    for c, cell in enumerate(row.cells, 1):
                        if cell.is_spanned: continue
                        if cell.text.strip(): rows.setdefault(r, {})[c] = cell.text
                        if cell.is_merge_origin: merges.append((r, c, r+cell.span_height-1, c+cell.span_width-1))
                out.table(location, rows, merges)

    for number, slide in enumerate(deck.slides, 1):
        out.place = f'슬라이드 {number}'
        background = slide.element.cSld.find('{*}bg')
        if background is not None: show([background], slide.part, number)
        shapes(slide.shapes, f'S{number}', number)
        notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        if notes is not None and notes.text.strip():
            out.add(f'S{number}N1', '[발표자 노트]')
            out.add(f'S{number}N2', notes.text)
        counts = _visuals(slide.element)
        if counts['도형'] < 2: del counts['도형']  # A single line is decoration, several can form a diagram.
        out.visuals.append((out.place, counts))
    out.omissions.append('마스터 제외')
    out.report_visuals('PPT ')


def extract(filename, content, options=None, notices=None, checkpoint=lambda: None):
    suffix = Path(filename).suffix.lower()
    if suffix not in SUFFIXES:
        raise ValueError('지원 형식: TXT, MD, CSV, XLSX, DOCX, PPTX, PDF. 구형, 암호화 파일은 변환 후 등록하세요.')
    if len(content)>MAX_BYTES: raise ValueError('파일은 8 MiB 이하만 지원합니다.')
    if suffix=='.pdf':
        from app.core.material_pdf import extract_pdf
        return extract_pdf(content,checkpoint)
    out = _Output(options or GuardOptions(), [] if notices is None else notices, checkpoint)
    try:
        if suffix in {'.txt','.md','.csv'}:
            text = content.decode('utf-8-sig')
            if '\x00' in text: raise ValueError()
            if suffix=='.csv':
                reader = csv.reader(io.StringIO(text)); headers = next(reader, [])
                for col, value in enumerate(headers,1): out.add(f'R1C{col}',value,keep=True)
                for row, values in enumerate(reader,2):
                    for col, value in enumerate(values,1): out.add(f'R{row}C{col}',value,headers[col-1] if col<=len(headers) else '')
            else:
                for index,line in enumerate(text.splitlines(),1): out.add(f'L{index}',line)
        else:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                if len(entries)>3000 or sum(e.file_size for e in entries)>32*1024*1024 or any(e.flag_bits&1 for e in entries):
                    raise ValueError('압축 해제 한도를 초과했거나 암호화된 파일입니다.')
                # Reject entity declarations before passing XML to third-party parsers.
                for entry in entries:
                    if entry.filename.endswith(('.xml','.rels')):
                        xml = archive.read(entry)
                        if xml.startswith((b'\xff\xfe', b'\xfe\xff')):
                            xml = xml.decode('utf-16').encode('utf-8')
                        xml = xml.upper()
                        if b'\x00' in xml or b'<!DOCTYPE' in xml or b'<!ENTITY' in xml: raise ValueError('지원하지 않는 XML 구조입니다.')
                out.omissions.append('차트, 도형, 내장 객체, 메타데이터는 전달하지 않음')
                if suffix=='.xlsx': _read_xlsx(content, archive, out)
                elif suffix=='.docx': _read_docx(content, out)
                else: _read_pptx(content, out)
    except _Limit:
        raise
    except (ValueError,UnicodeError):
        # Do not reflect parser messages which may include source data.
        raise ValueError('파일을 읽을 수 없거나 처리 한도를 초과했습니다. 텍스트는 UTF-8을 사용하세요. 엑셀 선택을 설정했다면 시트와 열 번호가 맞는지, 숨김 시트인지 확인하세요.') from None
    except Exception:
        raise ValueError('파일 추출에 실패했습니다. 원본은 저장하거나 전달하지 않았습니다.') from None
    if not any(part.text.strip() for part in out.parts): raise ValueError('전달 가능한 텍스트가 없습니다.')
    return out.parts, out.omissions
