"""Convert CODAST's filtered document body to reusable Markdown, entirely locally."""
import re

from app.core.material_extract import MAX_TEXT


CELL = re.compile(r'^(.*?)R(\d+)C(\d+)$')


def _lines(text):
    """Collapse layout whitespace and return the non-blank lines."""
    return [line for line in (' '.join(line.split()) for line in text.splitlines()) if line]


def _row(values):
    cells = ('<br>'.join(_lines(value)).replace('\\', '\\\\').replace('|', '\\|') for value in values)
    return '| ' + ' | '.join(cells) + ' |'


def to_markdown(parts, suffix, checkpoint=lambda: None):
    if suffix in {'.txt', '.md'}:
        lines = {int(part['location'][1:]): part['text'] for part in parts}
        text = '\n'.join(lines.get(number, '') for number in range(1, max(lines, default=0)+1))
    else:
        blocks = []
        index = 0
        container = None
        while index < len(parts):
            checkpoint()
            part = parts[index]
            native = re.match(r'^P(\d+)[LTI]', part['location']) if suffix == '.pdf' else (
                re.match(r'^S(\d+)[TNI]', part['location']) if suffix == '.pptx' else None)
            if native and native[1] != container:
                container = native[1]
                blocks.append('# '+('PDF 페이지 ' if suffix == '.pdf' else 'PPT 슬라이드 ')+container)
            if part.get('asset'):
                blocks.append(f"![{part['text']}](asset:{part['asset']}.png)")
                index += 1
                continue
            cell = CELL.fullmatch(part['location'])
            if not cell:
                # Literal source text must not create a heading or a generated page boundary.
                lines = [line.replace('#', r'\#') if native else re.sub('^#', r'\\#', line) for line in _lines(part['text'])]
                blocks.append('#'*part['heading']+' '+' '.join(lines) if part.get('heading') else '  \n'.join(lines))
                index += 1
                continue
            prefix, header = cell[1], part['header']
            rows, columns = {}, set()
            while index < len(parts):
                checkpoint()
                cell = CELL.fullmatch(parts[index]['location'])
                if not cell or cell[1] != prefix:
                    break
                row, column = int(cell[2]), int(cell[3])
                rows.setdefault(row, {})[column] = parts[index]['text']
                columns.add(column)
                index += 1
            if prefix:
                blocks.append('## '+prefix)
            # Titles above the column names stay readable text, outside the table.
            for row in sorted(row for row in rows if row < header):
                values = rows.pop(row)
                blocks.append(re.sub('^#', r'\\#', ' '.join(line for _, value in sorted(values.items()) for line in _lines(value))))
            # An absent header must not promote the first data row into a heading.
            rows.setdefault(header, {})
            columns = sorted(columns)
            table = [_row(rows[row].get(column, '') for column in columns) for row in sorted(rows)]
            blocks.append('\n'.join([table[0], _row(['---']*len(columns)), *table[1:]]))
        text = '\n\n'.join(block for block in blocks if block)
    checkpoint()
    if len(text) > MAX_TEXT:
        raise ValueError('Markdown 변환 한도를 초과했습니다. 필요한 부분만 나누어 첨부하세요.')
    return text
