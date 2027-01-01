"""Local OCR and opaque masking of attached pictures, in one disposable process per document.

Nothing here falls back to the source picture: every failure excludes it and names the reason.
"""
from difflib import SequenceMatcher
import hashlib
import io
from itertools import chain
import logging
import multiprocessing
import os
from collections import Counter
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
import re
import sys
from threading import BoundedSemaphore
from time import monotonic
from unicodedata import normalize
from uuid import uuid4

from app.core.data_guard import EMAIL, FIELDS, IDENTITY, NOUNS, OTHER_FIELDS, PERSON, PHONE, PRIVATE, Part, field_kind, field_names

ROOT = Path(__file__).resolve().parents[2]
FONT = ROOT/'app/web/static/vendor/pretendard-1.3.9/PretendardVariable.woff2'
# The packaged recognizer cannot read Korean; its detector is language independent and is used as is.
MODEL = ROOT/'.local/ocr/korean_PP-OCRv5_rec_mobile.onnx'
MODEL_URL = 'https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/korean_PP-OCRv5_rec_mobile.onnx'
MODEL_SHA256 = 'cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b'
MODEL_BYTES = 13488748

IMAGE_TIMEOUT = 20
IMAGE_SLOTS = BoundedSemaphore(2)
FORMATS = ('PNG', 'JPEG', 'GIF', 'BMP', 'TIFF', 'WEBP')
MAX_PIXELS = 25_000_000
MAX_SIDE = 2000  # The saved picture has exactly the pixels OCR checked, never finer detail.
MAX_IMAGES = 100
MAX_ASSET = 8 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_MEMORY = 2 * 1024 * 1024 * 1024
READABLE = .8  # Measured 2026-12-31 on 2,682 ordinary lines: all but a speck scored more, while 68 of 392 misread lines scored less.
CLEAR = .9  # Ordinary pictures average .936 or more. Below this even confident lines are often wrong.
CERTAIN = .95  # Upside-down digits read as other digits with .76 to .93, so anything below is also read the other way.
UNREADABLE = '[판독 불가]'
REASONS = {
    'model': 'CODAST를 다시 시작해야 준비되는 한글 OCR 모델이 없어',
    'format': '지원하지 않거나 손상된 형식이라',
    'pixels': '이미지가 2,500만 화소를 넘어',
    'time': '이미지 처리 시간이 초과되어',
    'ocr': '이미지 처리에 실패해',
    'unclear': '글자가 흐려 대부분 읽을 수 없어',
    'size': '한 파일의 이미지 한도를 넘어',
    'link': '파일 안에 이미지가 들어 있지 않아',
    'cell': '셀 안에 넣은 그림은 아직 지원하지 않아',
    'columns': '열을 선택한 시트라',
}


class ImageFailure(Exception):
    """A reason code only; decoder and OCR messages can contain source text."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason if reason in REASONS else 'ocr'


def _verified(path):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == MODEL_SHA256


def install_model(report=print):
    """The only network use: one verified download during setup, never while handling documents."""
    from http.client import HTTPException
    from urllib.request import urlopen
    if find_spec('rapidocr_onnxruntime') is None:
        report('이미지 OCR은 Python 3.12에서만 지원합니다. 첨부 문서의 이미지는 제외됩니다.')
        return False
    if _verified(MODEL):
        return True
    report('한글 OCR 모델을 한 번 내려받습니다(약 13 MB).')
    try:
        with urlopen(MODEL_URL, timeout=30) as stream:
            data = stream.read(MODEL_BYTES+1)
        if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
            raise ValueError('hash')
        MODEL.parent.mkdir(parents=True, exist_ok=True)
        partial = MODEL.with_suffix('.part')
        partial.write_bytes(data)
        os.replace(partial, MODEL)
    except (OSError, ValueError, HTTPException):
        report('한글 OCR 모델을 준비하지 못했습니다. 첨부 문서의 이미지는 제외되며, 다음에 시작할 때 다시 시도합니다.')
        return False
    return True


# Worker side ----------------------------------------------------------------

def _limit_memory(limit):
    """Let the operating system stop a decoder that outgrows the pixel limit."""
    if sys.platform != 'win32':
        import resource
        resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))
        return
    import ctypes
    from ctypes import wintypes
    class Basic(ctypes.Structure):
        _fields_ = [('ProcessTime', ctypes.c_int64), ('JobTime', ctypes.c_int64), ('LimitFlags', wintypes.DWORD),
                    ('MinimumWorkingSet', ctypes.c_size_t), ('MaximumWorkingSet', ctypes.c_size_t),
                    ('ActiveProcesses', wintypes.DWORD), ('Affinity', ctypes.c_size_t),
                    ('Priority', wintypes.DWORD), ('Scheduling', wintypes.DWORD)]
    class Extended(ctypes.Structure):
        _fields_ = [('Basic', Basic), ('Io', ctypes.c_uint64*6), ('ProcessMemory', ctypes.c_size_t),
                    ('JobMemory', ctypes.c_size_t), ('PeakProcess', ctypes.c_size_t), ('PeakJob', ctypes.c_size_t)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    limits = Extended(ProcessMemory=limit)
    limits.Basic.LimitFlags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    job = kernel.CreateJobObjectW(None, None)
    if not (job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        raise OSError('memory limit')


def _open(content, crop):
    """Decode to plain visible RGB pixels: cropped, upright, on white, without any metadata."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = None  # The explicit check below refuses before any pixel is decoded.
    try:
        image = Image.open(io.BytesIO(content), formats=FORMATS)
        if image.width*image.height > MAX_PIXELS:
            raise ImageFailure('pixels')
        image = ImageOps.exif_transpose(image).convert('RGBA')
        if crop:
            left, top, right, bottom = crop
            image = image.crop((round(image.width*left), round(image.height*top),
                                round(image.width*(1-right)), round(image.height*(1-bottom))))
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        plain = Image.new('RGB', image.size, 'white')
        plain.paste(image, mask=image.getchannel('A'))
    except (ImageFailure, MemoryError):
        raise
    except Exception:
        raise ImageFailure('format') from None
    return plain


def _engine(model):
    if find_spec('rapidocr_onnxruntime') is None or not _verified(Path(model)):
        raise ImageFailure('model')
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    from rapidocr_onnxruntime import RapidOCR
    # Keep low scores: a line that was found but not understood must be covered, not ignored.
    return RapidOCR(rec_model_path=str(model), text_score=0, max_side_len=MAX_SIDE,
                    intra_op_num_threads=4, inter_op_num_threads=1)


def _recognize(engine, image):
    """Return [corners, text, score, upside down] for every detected line."""
    import numpy
    pixels = numpy.ascontiguousarray(numpy.asarray(image)[:, :, ::-1])
    # The bundled direction classifier turns long Korean lines upside down, so retry weak lines instead.
    found, _ = engine(pixels, use_cls=False)
    lines = [[box, str(text).strip(), float(score), False] for box, text, score in found or []]
    weak = [line for line in lines if line[2] < CERTAIN]
    if weak:
        crops = engine.get_crop_img_list(pixels, [numpy.array(line[0], dtype='float32') for line in weak])
        for line, (text, score) in zip(weak, engine.text_rec([crop[::-1, ::-1] for crop in crops])[0]):
            if score > min(CERTAIN, line[2]+.05):  # Really turned lines gain far more; upright ones came within .02.
                line[1:] = str(text).strip(), float(score), True
    return lines


def _read(engine, image, found=None):
    """Return (box, text, readable) for every detected line."""
    found = _recognize(engine, image) if found is None else found
    blurred = len(found) >= 5 and sum(line[2] for line in found) < CLEAR*len(found)
    return [((int(min(x for x, _ in box)), int(min(y for _, y in box)), int(max(x for x, _ in box)+1), int(max(y for _, y in box)+1)),
             text, bool(text) and score >= (CERTAIN if blurred else READABLE)) for box, text, score, _ in found]


def _upright(engine, image):
    """Read a picture and return (quarter turns that make it upright, turned size, lines)."""
    found = _recognize(engine, image)
    span = lambda line, axis: max(point[axis] for point in line[0])-min(point[axis] for point in line[0])
    flipped = lambda lines: sum(line[3] for line in lines)
    sideways = 2*sum(span(line, 1) > 1.5*span(line, 0) for line in found) > len(found)
    reversed_ = 2*flipped(found) > len(found)
    # The recognizer already turns tall lines counterclockwise, so a line that still needed flipping reads the other way.
    turns = (3 if reversed_ else 1) if sideways else 2 if reversed_ else 0
    if turns:
        turned = image.rotate(90*turns, expand=True)
        again = _recognize(engine, turned)
        if flipped(again) <= flipped(found) and len(again) >= len(found)/2:
            image, found = turned, again
        else:
            turns = 0
    return turns, image.size, _read(engine, image, _under_stamps(engine, image, found))


def _under_stamps(engine, image, found):
    """Read again without red when there is enough of it: a seal hides the black line below it.

    Red ink only, the usual color of Korean seals. Blue is far more often the text itself.
    """
    import numpy
    pixels = numpy.asarray(image).astype('int16')
    light = pixels[:, :, 0]
    color = light-pixels[:, :, 1:].max(axis=2) > 60
    if color.mean() < .002:
        return found
    light[color & (light > 140)] = 255  # Ink stays dark where it crosses black text, so only the seal itself fades.
    from PIL import Image
    edges = lambda line: (min(x for x, _ in line[0]), min(y for _, y in line[0]), max(x for x, _ in line[0]), max(y for _, y in line[0]))
    def same(first, second):
        (a, b, c, d), (x0, y0, x1, y1) = edges(first), edges(second)
        return max(0, min(x1, c)-max(x0, a))*max(0, min(y1, d)-max(y0, b)) > .5*min((x1-x0)*(y1-y0), (c-a)*(d-b))
    groups = [([line], []) for line in found]
    for line in _recognize(engine, Image.fromarray(numpy.repeat(light[:, :, None], 3, axis=2).astype('uint8'))):
        near = [group for group in groups if any(same(line, old) for old in group[0])]
        groups = [group for group in groups if not any(group is other for other in near)]
        groups.append((list(chain.from_iterable(group[0] for group in near)),
                       [*chain.from_iterable(group[1] for group in near), line]))
    result = []
    for sides in groups:
        texts = [''.join(''.join(line[1].split()) for line in sorted(side, key=edges)) for side in sides]
        # The seal hides letters, so of two certain readings the longer one is more complete.
        ranks = [(bool(side) and min(line[2] for line in side) >= CERTAIN, len(text), sum(line[2] for line in side)/max(1, len(side))) for side, text in zip(sides, texts)]
        best = sides[ranks[1] > ranks[0] and texts[0] != texts[1]]
        for line in best:
            box, text, score, flipped = line
            if len(best) == 1:
                left, top, right, bottom = (choose(values) for choose, values in zip((min, min, max, max), zip(*map(edges, [*sides[0], *sides[1]]))))
                box = [[left, top], [right, top], [right, bottom], [left, bottom]]
            unsure = sides[1] and texts[0] != texts[1] and score < CERTAIN
            result.append([box, text, 0 if unsure else score, flipped])  # Two different guesses confirm nothing: cover it.
    return result


@lru_cache(maxsize=64)
def _font(size):
    from PIL import ImageFont
    font = ImageFont.truetype(str(FONT), size)
    font.set_variation_by_axes([600])
    return font


def _paint(image, masks):
    """Cover each box completely and write its protected text on top."""
    from PIL import Image, ImageDraw
    draw = ImageDraw.Draw(image)
    padded = [((max(0, x0-pad), max(0, y0-pad), min(image.width, x1+pad), min(image.height, y1+pad)), text)
              for (x0, y0, x1, y1), text in masks for pad in [max(3, (y1-y0)//6)]]
    for box, _ in padded:
        draw.rectangle(box, fill='black')
    for (x0, y0, x1, y1), text in padded:
        size = max(8, int(min((y1-y0)*.62, (x1-x0-4)*100/max(1, _font(100).getlength(text)))))
        label = _font(size)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=label)
        draw.text((x0+(x1-x0-right+left)/2-left, y0+(y1-y0-bottom+top)/2-top), text, font=label, fill='white')
    while True:
        stream = io.BytesIO()
        image.save(stream, 'PNG')
        if stream.tell() <= MAX_ASSET:
            return stream.getvalue(), image.width, image.height
        image = image.resize((image.width*7//10, image.height*7//10), Image.LANCZOS)


def _worker(pipe, model):
    logging.disable(logging.CRITICAL)
    engine = None
    try:
        _limit_memory(MAX_MEMORY)
        pipe.send(('ready', None))
        while True:
            action, content, detail = pipe.recv()
            try:
                if action == 'read':
                    engine = engine or _engine(model)
                    turns, size, lines = _upright(engine, _open(content, detail))
                    result = size, lines, turns
                else:
                    crop, turns, masks = detail
                    result = _paint(_open(content, crop).rotate(90*turns, expand=True), masks)
                pipe.send(('ok', result))
            except ImageFailure as exc:
                pipe.send((exc.reason, None))
            except Exception:
                pipe.send(('ocr', None))
    except EOFError:
        pass  # The document is finished.
    finally:
        pipe.close()


# Application side -----------------------------------------------------------

class ImageWorker:
    """One worker for one document; a stuck or crashed process is replaced for the next picture."""

    def __init__(self, checkpoint=lambda: None):
        self.checkpoint, self.process, self.pipe = checkpoint, None, None

    def __enter__(self):
        while not IMAGE_SLOTS.acquire(timeout=.05):
            self.checkpoint()  # Waiting is bounded by the pictures of two other documents, or by cancelling.
        return self

    def __exit__(self, *_):
        try:
            self._stop()
        finally:
            IMAGE_SLOTS.release()

    def _stop(self):
        if self.process is not None:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join()
        if self.pipe is not None:
            self.pipe.close()
        self.process = self.pipe = None

    def _reply(self, deadline):
        while True:
            self.checkpoint()
            if self.pipe.poll(.05):
                return self.pipe.recv()
            if not self.process.is_alive() and not self.pipe.poll():
                raise EOFError()
            if monotonic() > deadline:
                raise ImageFailure('time')

    def ask(self, action, content, detail):
        deadline = monotonic()+IMAGE_TIMEOUT
        try:
            if self.process is None:
                context = multiprocessing.get_context('spawn')
                self.pipe, child = context.Pipe()
                process = context.Process(target=_worker, args=(child, str(MODEL)), daemon=True)
                process.start()
                self.process = process
                child.close()
                # The worker listens after this message, so sending a large picture cannot block.
                if self._reply(deadline)[0] != 'ready':
                    raise EOFError()
            self.pipe.send((action, content, detail))
            status, value = self._reply(deadline)
        except ImageFailure:
            self._stop()
            raise
        except (EOFError, OSError):
            self._stop()
            raise ImageFailure('ocr') from None
        if status != 'ok':
            raise ImageFailure(status)
        return value


KEY_LINE = re.compile(r'(?:B[E3]G[I1L|]N|END)[A-Z0-9| ]*?([A-Z0-9|]{4,8}) ?K[E3]Y')
NUMBER = re.compile(r'(?<![A-Za-z])[\dOoIl|][\dOoIl| -]{6,}[\dOoIl|](?![A-Za-z])')
DOMAIN = r'(?:com|co|net|org|kr|io|ai|dev|biz|info|edu|gov|go|or|ac|re|pe|ne|jp|cn|us|uk|eu)'
# A comma or space inside a domain is recognition noise only before its first dot or a common ending, never before the next address.
ADDRESS = re.compile(rf'[A-Za-z0-9][A-Za-z0-9_.,+-]* ?@ ?[A-Za-z0-9-]+(?:,(?=[A-Za-z0-9-]+\.)(?![A-Za-z0-9._%+-]*@))?(?:(?:(?<=,)|\.)[A-Za-z0-9-]+|(?: ?[.,] ?){DOMAIN}(?![A-Za-z0-9._%+-]*@)(?![A-Za-z0-9]))+')
# What a value looks like when OCR lost the space or colon after its label.
VALUES = {'name': PERSON, 'email': re.compile(rf'{EMAIL.pattern[4:]}|[A-Za-z0-9._%+-]{{3,}} ?\. ?{DOMAIN}(?![A-Za-z0-9])', re.I),
          'phone': re.compile(rf'{PHONE.pattern}|(?=(?:[^\d가-힣]*\d){{7}})[(+]?[\dA-Z][\dA-Z() +./-]{{6,}}'),
          'identity': re.compile(r'(?=(?:[^\d가-힣]*\d){5})[A-Z]{0,2}[\dA-Z][\dA-Z -]{5,}'), 'user_id': re.compile(r'(?=[!-~]*[A-Za-z0-9])[A-Za-z0-9][A-Za-z0-9._@-]{2,}'),
          'secret': re.compile(r'(?!\d+(?:[~-]\d+)?\s*[가-힣])(?=[!-~]*[A-Za-z0-9])[!-~]{4,}')}


# The recognizer often reads the parts of these labels as separate letters or drops one: 'O|메일', '아이Cl', '아oㄷ', '일: kim@...'.
STROKE, EE = '[lI|1]?', '(?:이|[OoD0])[lI|1]?'
NOISY = [(name, re.compile(rf'(?<![A-Za-z0-9가-힣]){shape}(?=\s*(?:[:=]|$)|\s*[A-Za-z0-9._%+-]+ ?@)')) for name, shape in {
    '이메일': rf'(?:{EE} ?메{STROKE} ?일{STROKE}|(?:{EE} ?)?일{STROKE}(?=\s*:?\s*[A-Za-z0-9._%+-]+ ?@))', '아이디': rf'아{STROKE} ?{EE} ?(?:디|\u1103|[Cc]){STROKE}', '이름': rf'{EE} ?름'}.items()]
KOREAN_FIELDS = {name for names in FIELDS.values() for name in names if re.fullmatch('[가-힣]{3,}', name)}
# Key prefixes with the length their detector expects, because OCR drops a character of a long key now and then.
KEYS = [(re.compile(rf'(?<![A-Za-z0-9]){shape}'), length) for shape, length in (('A[KS][I1L]A[0-9A-Z]{12,}', 20), ('gh[pousr]_[0-9A-Za-z]{28,}', 40), ('[rs]k_live_[0-9A-Za-z]{18,}', 32))]


def _digits(match):
    if len(re.findall(r'\d', match[0])) < 6: return match[0]
    text = match[0].translate(str.maketrans('OoIl', '0011'))
    if any(pattern.fullmatch(compact := text.replace(' ', '')) for pattern in (PHONE, IDENTITY)):
        return text if any(pattern.fullmatch(text) for pattern in (PHONE, IDENTITY)) else compact
    # A bar beside a complete number is a separator; otherwise it is a misread 1.
    return text if any(pattern.search(text.replace('|', ' ')) for pattern in (PHONE, IDENTITY)) else text.replace('|', '1')


def _near(first, second):
    """Whether two Korean words differ in at most one consonant or vowel."""
    letters = lambda word: [part for char in word for code in [ord(char)-0xAC00] for part in (code//588, code % 588//28, code % 28)]
    return len(first) == len(second) and sum(a != b for a, b in zip(letters(first), letters(second))) <= 1


def _field(match):
    """Return the known label a word stands for when one letter or a stray bar is wrong: '담당차', '비|밀번호'."""
    word = match[0].replace('|', '')
    # An order number is a real word one letter away from a resident number.
    return match[0] if word == '주문번호' else next((name for name in sorted(KOREAN_FIELDS) if _near(name, word)), match[0])


def _terms(text, options):
    """Spell the user's own Korean words as given when one letter was misread, so the shared rule covers them."""
    for term in options.custom_terms:
        if re.fullmatch('[가-힣]{3,}', term):
            text = re.sub(f'(?=([가-힣]{{{len(term)}}}))', lambda match: '\0' if match[1] != term and _near(match[1], term) else '', text)
            text = re.sub(f'\0[가-힣]{{{len(term)}}}', term, text).replace('\0', '')
    return text


def _clean(text):
    """Undo recognition noise that would hide a value from the rules shared with extracted text."""
    text = re.sub('[ㅣᅵ∣│┃]', '|', text)
    text = re.sub('[‐‑‒–—―−]', '-', normalize('NFKC', text))
    text = re.sub('(?<=[A-Za-z])×(?=[A-Za-z])', 'x', text)
    letters = ' '.join(re.sub(r'[^A-Z0-9|]', ' ', text.upper()).split())
    if any(SequenceMatcher(None, word, 'PRIVATE').ratio() >= .75 for word in KEY_LINE.findall(letters)):
        return 'BEGIN PRIVATE KEY'
    text = re.sub(r'(?<=\d)\s{0,4}-\s{0,4}(?=\d)', '-', text)
    text = NUMBER.sub(_digits, text)
    for name, shape in NOISY:
        text = shape.sub(name, text)
    text = re.sub(r'(?<![가-힣|])[가-힣][가-힣|]{2,}(?=\s*(?:[:=]|$))', _field, text)
    for shape, length in KEYS:
        text = shape.sub(lambda match: re.sub('^(A[KS]).A', r'\1IA', match[0]).ljust(length, '0'), text)
    text = re.sub(r'(?i)pass(?!word)[a-z]{1,2}ord(?=["\' ]*[:=])', lambda match: 'PASSWORD' if match[0].isupper() else 'password', text)
    text = re.sub(r'(?<=[가-힣])으(?=\s*:)', '의', text)  # No Korean word ends this way: '문의:' was misread.
    text = re.sub('(?<=[a-z]) ?: ?/ ?/ ?(?=[A-Za-z0-9])', '://', text)
    text = re.sub(r'(?<=://)[^@/]{3,80}(?=@)', lambda match: match[0].replace(' ', ''), text)
    text = ADDRESS.sub(lambda match: match[0].replace(' ', '').replace(',', '.'), text)
    # Two addresses that lost their separator, and an ending that lost its last letter.
    text = re.sub(rf'(@[A-Za-z0-9.-]+\.{DOMAIN})(?=[A-Za-z0-9._%+-]+@)', r'\1, ', text)
    return re.sub(r'(@[A-Za-z0-9.-]*[A-Za-z0-9]\.[a-z])(?![A-Za-z0-9.-])', r'\1r', text)


def _key_block(texts):
    """Whether encoded rows stand with a dashed heading that OCR could not read as something harmless."""
    rows = [''.join(normalize('NFKC', text).split()) for text in texts]
    encoded = [row for row in rows if len(row) >= 32 and len(re.findall('[A-Za-z0-9+/=]', row)) >= .95*len(row) and all(re.search(kind, row) for kind in ('[a-z]', '[A-Z]', r'\d'))]
    heads = [row.upper() for row in rows if re.search(r'(?:^[-–—]{2})|(?:[-–—]{2}$)', row) and len(re.findall('[A-Za-z]', row)) >= 4]
    harmless = lambda head: any(sum(block.size for block in SequenceMatcher(None, word, head, False).get_matching_blocks()) >= .8*len(word) for word in ('PUBLICKEY', 'CERTIFICATE'))
    return len(encoded) >= 2 and not all(map(harmless, heads))


def _label(text, options):
    """Split a line into (kind, label, rest) when it starts with a known field name."""
    for end in range(min(len(text), 60), 0, -1):
        if kind := field_kind(text[:end].strip(' :'), options):
            return kind, text[:end].strip(' :'), text[end:].strip(' :')
    return None, '', text


def _separate(text, options):
    """Put back the space and colon OCR lost around field names, so each value in the line is found on its own."""
    found = list(field_names(tuple(rule.field for rule in options.fields), r'(?:(?<![A-Za-z0-9_.-])|(?<=\d)(?=[가-힣]))', r'(\s*[:=])?\s*').finditer(text))
    result, position, protected = [], 0, False
    for match, after in zip(found, [*found[1:], None]):
        kind = match[1] and field_kind(match[1], options)
        value = text[match.end():after.start() if after else len(text)].strip()
        start, touching = match.start(), text[match.start()-1:match.start()]
        if not match[2]:
            if kind:
                # English prose uses the same words ('Token expired'), so there the value needs a digit.
                looks = VALUES[kind].match(value)
                looks = looks and (not match[1].isascii() or re.search(r'\d|@', looks[0]))
                alone = kind == 'name' and not text[:start].strip() and re.fullmatch('[가-힣]{2,4}', value) and not re.match(NOUNS, value)
                if not (looks or alone): continue
            elif not (protected and value and not touching.isalpha()): continue
        elif not (kind or protected): continue
        protected = protected or bool(kind)
        result.append(text[position:start]+(' ' if touching.isalnum() or touching == '_' else ''))
        result.append(match[0] if match[2] else match[0].rstrip()+': ')
        position = match.end()
    return ''.join(result)+text[position:]


def clean_lines(lines, options):
    """Join pieces the detector split and restore separators, so ordinary rules see the whole value."""
    if lines and _key_block([text for _, text, _ in lines]):
        lines = [*lines, (lines[0][0], 'BEGIN PRIVATE KEY', False)]
    joined = []
    for box, text, readable in sorted(lines, key=lambda line: line[0][0]):
        text = _clean(text)
        kind, _, rest = _label(text, options)
        whole = not readable or bool(kind) and len(rest) <= 1  # Labels stay apart to protect their neighbours.
        for piece in joined if not whole else ():
            (left, top, right, bottom), before, _, closed = piece
            height = min(bottom-top, box[3]-box[1])
            # Detector boxes already include some margin: a word gap stays below half the text height.
            if not closed and box[0]-right <= height/2 and min(bottom, box[3])-max(top, box[1]) > .6*height:
                gap = '' if box[0]-right <= .2*height else ' '
                piece[:2] = (left, min(top, box[1]), max(right, box[2]), max(bottom, box[3])), _clean(before+gap+text)
                break
        else:
            joined.append([box, text, readable, whole])
    return [(box, _separate(_terms(text, options), options), readable) for box, text, readable, _ in sorted(joined, key=lambda piece: (piece[0][1], piece[0][0]))]


# A line that names a field of its own, or a footnote, is no value of the column above it.
REMARK = re.compile(rf'(?:{"|".join(OTHER_FIELDS)})\s*:|※')


def label_fields(lines, options):
    """Name the boxes that hold the value of a known field name, as table headers do for extracted text.

    Geometry and value shapes only. A label row votes for "table" or "form"; without a majority both
    directions are protected, which can cover a neighbouring heading. Use a table model if that hides too much.
    """
    # One stray character after a label is recognition noise, not its value.
    labels = [(kind, label) if readable and kind and len(rest) <= 1 else None for _, text, readable in lines for kind, label, rest in [_label(text, options)]]
    level = lambda a, b: min(a[3], b[3])-max(a[1], b[1]) > min(a[3]-a[1], b[3]-b[1])/2
    across = lambda a, b: min(a[2], b[2])-max(a[0], b[0])
    fits = lambda index, other: VALUES[labels[index][0]].match(lines[other][1]) is not None
    order = sorted(range(len(lines)), key=lambda index: lines[index][0][1])
    places, votes, rows, overlap, rights = {}, {}, {}, {}, {}
    for index in (index for index in order if labels[index]):
        box, kind = lines[index][0], labels[index][0]
        height = box[3]-box[1]
        row = sorted((lines[other][0][0], other) for other in order if other != index and level(box, lines[other][0]))
        heads = [lines[other][0] for _, other in row]
        rows[index] = min([index, *(other for _, other in row if labels[other])])
        # The value stands right beside its label; another label there means that the value is empty.
        beside = next((other for left, other in row if left >= box[2]-height//2 and lines[other][2]), None)
        beside = [] if beside is None or labels[beside] else [beside]
        rights[index] = sum(left >= box[2]-height//2 for left, _ in row)
        edges = min([box, *heads])[0]-2*height, max(head[2] for head in [box, *heads])+2*height
        below, reach = [], box[3]
        for other in order:
            cell, text, readable = lines[other]
            if cell[1] < box[3]-height//2 or cell[2] < edges[0] or cell[0] > edges[1]: continue
            if cell[1]-reach > 4*height: break
            reach = max(reach, cell[3])  # Any cell continues the table, so empty cells above a value do not end it.
            # Passwords and IDs have no shape that would be found in such a line anyway.
            if labels[other] or not readable or kind not in ('secret', 'user_id') and REMARK.match(text): continue
            under = [head for head in [box, *heads] if across(cell, head) > 0]
            own = across(cell, box) >= min(cell[2]-cell[0], box[2]-box[0])/2 or across(cell, box) == max(across(cell, head) for head in [box, *heads]) > 0
            if len(under) > 1 and own and (kind != 'name' or len(text.split()) > len(under)):
                # A sentence below a table is wider than its columns; a merged row still holds a value of this kind.
                own = any(PERSON.match(word) for word in text.split()[:len(under)]) if kind == 'name' else VALUES[kind].search(text)
            # Left-aligned values can miss a centered heading altogether; then the nearest heading names them.
            if own or not under and across(cell, box) == max(across(cell, head) for head in [box, *heads]):
                below.append(other)
                overlap[index, other] = across(cell, box)
        places[index] = beside, below
        votes[rows[index]] = votes.get(rows[index], 0)+any(fits(index, other) for other in below)-any(fits(index, other) for other in beside)
    paired = {index for index, (beside, _) in places.items() if any(fits(index, other) for other in beside)}
    def form(index):
        """Labels under each other that each have their value beside them are rows of a form, whatever the vote says.

        The last label of a form could also be the heading of a table that follows, so there the first cell below must not fit it.
        A table of the same width right below, with a heading like '장비명' beside '이름' and a first name that
        does not look like one, is still taken for a form. Use a table model if such pages turn up.
        """
        if index not in paired: return False
        box = lines[index][0]
        column = [other for other in order if across(box, lines[other][0]) > 0 and abs(lines[other][0][1]-box[1]) <= 5*(box[3]-box[1])]
        place = column.index(index)
        above, below = column[max(0, place-1):place], column[place+1:place+2]
        if not below or below[0] in paired: return bool(below)
        # Two letters are too few to tell a name from a heading such as '전공' or '조직'.
        clear = lines[below[0]][2] and not labels[below[0]] and not fits(index, below[0]) and any(len(lines[other][1]) > 2 for other in places[index][0])
        return bool(clear and above) and above[0] in paired and rights[above[0]] == rights[index]
    fields, best = ['']*len(lines), {}
    for index, (beside, below) in places.items():
        vote = -1 if form(index) else votes[rows[index]]
        for other in (beside if vote <= 0 else [])+(below if vote >= 0 else []):
            # A long value can reach the next heading, so the one it overlaps most names it.
            shared = float('inf') if other in beside else overlap[index, other]
            if shared > best.get(other, float('-inf')):
                fields[other], best[other] = labels[index][1], shared
    return fields


def _spelling(parts, pictures):
    """Give an address or code that OCR misread the spelling that the document text or an earlier picture uses.

    Only look-alike characters are treated as equal, so two real values that differ in nothing but O/0,
    l/1 or punctuation share a label. Compare the pixels if that ever matters.
    """
    token = re.compile('[A-Za-z0-9][A-Za-z0-9._%+@-]{2,}[A-Za-z0-9]')
    def key(text):
        text = text.lower().translate(str.maketrans('oil|', '0111'))
        return re.sub('[._-]', '.', text) if re.search('[a-z@]', text) else text
    written = [text for part in parts if part.image is None for text in token.findall(part.text)]
    exact, known = set(written), {}
    for text in written: known.setdefault(key(text), text)
    def corrected(match):
        text = match[0]
        if text in exact: return text
        return known.setdefault(key(text), text) if '@' in text else known.get(key(text), text)
    return {picture: [(box, token.sub(corrected, text), readable) for box, text, readable in lines] for picture, lines in pictures.items()}


def protect(parts, options, run_guard, checkpoint=lambda: None):
    """Guard text and picture text in one pass, so both share labels, then save only covered pixels.

    Return the guard report, its body parts and {asset id: PNG}. The report gains assets, ocr_findings, notices.
    """
    pictures = list(dict.fromkeys(part.image for part in parts if part.image is not None))
    if not pictures:
        report = run_guard(parts)
        report.update(assets=[], ocr_findings=[], notices=[])
        return report, report.pop('parts'), {}
    with ImageWorker(checkpoint) as worker:
        reasons, lines, turns, first = {}, {}, {}, {}
        for picture in pictures:
            try:
                if isinstance(picture[0], str): raise ImageFailure(picture[0])
                if len(lines) >= MAX_IMAGES: raise ImageFailure('size')
                _, found, turns[picture] = worker.ask('read', *picture)
                cleaned = clean_lines(found, options)
                if len(found) >= 5 and 2*sum(not readable for *_, readable in found) > len(found) and not any(PRIVATE.search(text) for _, text, _ in cleaned):
                    raise ImageFailure('unclear')  # What OCR did not even find cannot be covered on such a page.
                lines[picture] = cleaned
            except ImageFailure as exc:
                reasons[picture] = exc.reason
        lines, body = _spelling(parts, lines), []
        for part in parts:
            body.append(part)
            if part.image in lines and part.image not in first:
                first[part.image] = len(body), part.location
                # Text that OCR could not confirm is covered anyway, but a possible key still blocks the file.
                body += [Part(part.location, text if readable or PRIVATE.search(text) else '', field) for (_, text, readable), field
                         in zip(lines[part.image], label_fields(lines[part.image], options))]
        report = run_guard(body)
        guarded = report.pop('parts')
        places = {part.location for part in parts if part.image is not None}
        counts = Counter((item['location'], item['kind'], item['action']) for item in report['findings'] if item['location'] in places)
        report['findings'] = [item for item in report['findings'] if item['location'] not in places]
        report['ocr_findings'] = [dict(location=place, kind=kind, action=action, count=count) for (place, kind, action), count in counts.items()]
        report.update(assets=[], notices=[])
        if report['status'] != 'ready':
            return report, [], {}
        images, saved, inserted = {}, {}, set()
        labels = {part.image: part.text for part in reversed(parts) if part.image is not None}
        for picture, (start, location) in first.items():
            found = guarded[start:start+len(lines[picture])]
            inserted.update(range(start, start+len(found)))
            covers = [(box, after['text'] if readable else UNREADABLE) for (box, text, readable), after
                      in zip(lines[picture], found) if not readable or after['text'] != text]
            try:
                content, width, height = worker.ask('paint', picture[0], (picture[1], turns[picture], covers))
                if sum(map(len, images.values()))+len(content) > MAX_TOTAL: raise ImageFailure('size')
            except ImageFailure as exc:
                reasons[picture] = exc.reason
                continue
            identity = uuid4().hex
            images[identity], saved[picture] = content, identity
            report['assets'].append(dict(id=identity, label=labels[picture], location=location, width=width, height=height, bytes=len(content),
                                         sha256=hashlib.sha256(content).hexdigest(), unreadable=sum(not readable for *_, readable in lines[picture])))
    result = []
    for index, (part, item) in enumerate(zip(body, guarded)):
        if index in inserted: continue
        if part.image in saved: item['asset'] = saved[part.image]
        elif part.image is not None: item['text'] = f'[{part.text}: {REASONS[reasons[part.image]]} 제외했습니다]'
        result.append(item)
    report['notices'] = _notices([part for part in parts if part.image is not None], saved, reasons, report['assets'])
    return report, result, images


def _notices(parts, saved, reasons, assets):
    notices, done = [], [part.text for part in parts if part.image in saved]
    pages = [match for match in (re.fullmatch(r'PDF (\d+)/(\d+)페이지', label) for label in done) if match]
    if pages:
        notices.append(f'PDF {pages[0][2]}페이지 중 {len(pages)}페이지({", ".join(page[1] for page in pages)}쪽)를 패턴 B 마스킹 이미지로 전환했습니다.')
    elif done:
        places = [f'{place}에서 이미지 {count}건' for place, count in Counter(label.partition(' 이미지 ')[0] for label in done).items()]
        notices.append(', '.join(places[:10])+(f' 외 {len(places)-10}곳' if len(places) > 10 else '')+'을 감지해 패턴 B(마스킹 이미지 포함)로 처리했습니다.')
    for reason in dict.fromkeys(reasons.values()):
        labels = [part.text for part in parts if reasons.get(part.image) == reason]
        notices.append(f'{REASONS[reason]} 이미지 {len(labels)}건을 제외했습니다: '+', '.join(labels[:10])+(f' 외 {len(labels)-10}건' if len(labels) > 10 else ''))
    if unreadable := sum(asset['unreadable'] for asset in assets):
        notices.append(f'이미지에서 확실히 읽지 못한 글자 {unreadable}곳은 확인할 수 없어 가렸습니다.')
    return notices


if __name__ == '__main__':
    # Without the OCR package (Python 3.13 or newer) there is no model to prepare, so init still succeeds.
    raise SystemExit(0 if install_model() or find_spec('rapidocr_onnxruntime') is None else 1)
