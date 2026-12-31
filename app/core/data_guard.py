"""Local-only attachment guard. Detectors never validate credentials over a network."""
from dataclasses import dataclass
from functools import lru_cache
import re
import hmac

from detect_secrets.plugins.aws import AWSKeyDetector
from detect_secrets.plugins.azure_storage_key import AzureStorageKeyDetector
from detect_secrets.plugins.basic_auth import BasicAuthDetector
from detect_secrets.plugins.github_token import GitHubTokenDetector
from detect_secrets.plugins.gitlab_token import GitLabTokenDetector
from detect_secrets.plugins.jwt import JwtTokenDetector
from detect_secrets.plugins.keyword import KeywordDetector
from detect_secrets.plugins.openai import OpenAIDetector
from detect_secrets.plugins.private_key import PrivateKeyDetector
from detect_secrets.plugins.slack import SlackDetector
from detect_secrets.plugins.stripe import StripeDetector
from detect_secrets.plugins.high_entropy_strings import Base64HighEntropyString, HexHighEntropyString
from pydantic import Field, field_validator
from typing import Annotated, Literal
from app.models.schemas import StrictModel

# Recheck saved copies made before values were found by shape and by the word before them.
RULE_VERSION = 'kr-attachments-5-detect-secrets-1.5.0'
Level = Literal['strong', 'medium', 'low', 'allow']
Kind = Literal['name', 'phone', 'email', 'identity', 'user_id', 'secret']


class FieldRule(StrictModel):
    field: str = Field(min_length=1, max_length=60)
    kind: Kind


class ExcelSheetSelection(StrictModel):
    sheet: Annotated[int, Field(strict=True, ge=1, le=1000)]
    columns: list[Annotated[int, Field(strict=True, ge=1, le=1000)]] = Field(default_factory=list, max_length=1000)

    @field_validator('columns')
    @classmethod
    def ordered_columns(cls, value):
        return sorted(set(value))


class GuardOptions(StrictModel):
    level: Level = 'strong'
    fields: list[FieldRule] = Field(default_factory=list, max_length=30)
    excel_sheets: list[ExcelSheetSelection] = Field(default_factory=list, max_length=50)
    privacy_mode: Literal['replace', 'partial', 'raw'] | None = None
    test_data: bool = False
    custom_terms: list[str] = Field(default_factory=list, max_length=100)

    @field_validator('custom_terms')
    @classmethod
    def normalized_terms(cls, value):
        terms = sorted({' '.join(term.split()) for term in value})
        if any(not 1 <= len(term) <= 60 for term in terms):
            raise ValueError('추가 보호 단어는 1자부터 60자까지 입력하세요.')
        return terms

    @field_validator('excel_sheets')
    @classmethod
    def unique_sheets(cls, value):
        if len({item.sheet for item in value}) != len(value):
            raise ValueError('같은 시트 번호를 두 번 지정할 수 없습니다.')
        return sorted(value, key=lambda item: item.sheet)


@dataclass
class Part:
    location: str
    text: str
    field: str = ''
    heading: int = 0
    header: int = 1  # Row that holds this table's column names.
    image: tuple | None = None  # (bytes or a reason code, crop) until the picture is checked and masked.


# Any short run of symbols separates digits alike. Commas, bars and tabs are left out: they separate other numbers and cells.
SEP = r'(?:[^\w\r\n\t,|]|_){0,3}'
# 010 is distinctive enough to accept every symbol, however many.
ANY = r'(?:[^\w\r\n]|_)*'
# The end of a date is no area code when another number starts right after it: '2024-01-02 010-...'.
PHONE = re.compile(rf'(?<!\d)(?:\((?=0\d\d?\)))?(?:\+82{SEP}0?{SEP}|0)(?:1[016789]{ANY}\d{{3,4}}{ANY}|(?:70|50\d|(?:2|[3-6]\d)(?!{SEP}0(?:1[016789]|70|50))){SEP}\d{{3,4}}{SEP})\d{{4}}(?!\d)')
IDENTITY = re.compile(rf'(?<!\d)(?:\d{{6}}[ -]?|\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]){SEP})[1-8]\d{{6}}(?!\d)')
# Accounts in the KFTC CMS list (2026-12-07) are three or more hyphen groups; from 11 digits on that shape is enough by itself.
# Left out: phones, a year and month (document numbers), ISBNs and 4-4-4 (parcels). Shorter or unbroken numbers need a word from CUES.
ACCOUNT = re.compile(rf'(?<![\w+-])(?!{PHONE.pattern}|(?:19|20)\d\d-(?:0[1-9]|1[0-2])-|97[89]-|\d{{4}}-\d{{4}}-\d{{4}}(?!-))(?=(?:-?\d){{11,16}}(?![\w-]))\d+(?:-\d+){{2,4}}', re.A)
CARD = re.compile(rf'(?<![\d.])(?:[3-69]\d{{3}}(?:{SEP}\d{{4}}){{3}}|3[47]\d\d{SEP}\d{{6}}{SEP}\d{{5}})(?!\d)')
# Edges name ASCII letters on purpose: \w and \b also count Korean letters, so a particle right after a value hid it.
EMAIL = re.compile(r'(?i)(?<![a-z0-9_.+-])[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}(?![a-z0-9_]|[.-][a-z0-9])')
ASSIGNMENT = re.compile(r'''(?im)["']?(?:[\w.-]*[_-])?(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|secret[_-]?access[_-]?key)["']?\s*[:=]\s*(?:"([^"\r\n]+)"|'([^'\r\n]+)'|([^\s,;]+))''')
DB_URI = re.compile(r'(?i)(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|mssql)://([^\s/@]+)@')
PRIVATE = re.compile(r'(?i)(?:BEGIN [A-Z0-9 ]*PRIVATE KEY|PuTTY-User-Key-File-[23])')
FIELDS = {
    'name': {'이름', '성명', '고객명', '담당자', '담당자명', 'name', 'full_name'},
    'phone': {'전화번호', '연락처', '휴대전화', '휴대폰', 'phone', 'mobile'},
    'email': {'이메일', 'email', 'e-mail'},
    'identity': {'주민등록번호', '주민번호', '외국인등록번호', '여권번호', '운전면허번호', '계좌번호', '계좌', '카드번호', '신용카드번호', '신용카드'},
    'user_id': {'사용자아이디', '사용자id', '로그인id', '아이디', 'userid', 'user_id', 'username', 'db_username', '사번', '고객번호'},
    'secret': {'비밀번호', '비번', '패스워드', '암호', 'password', 'passwd', 'pwd', 'db_password', 'api_key', 'apikey', 'secret', 'token', 'access_token', 'aws_secret_access_key'},
}

# A value right after one of these words, whatever stands before the word: '입금계좌: ...', '초기 비번은 ...', 'DB_PW=...'.
# Add a word here, with its text in tests/test_data_guard.py, only when a real miss turns up.
_SECRET = r'비밀 ?번호|비번|패스워드|(?<![a-z])(?:password|passwd|pwd|pw)'
_ID = r'[a-z0-9][a-z0-9._@-]{2,}'
_COLON, _LOOSE = r"""["']?\s*[:=]\s*["']?""", r'(?:(?:은|는|이|가)?(?: +|(?<=[가-힣]))|\s+is\s+)'  # OCR often loses the space after a Korean word.
CUES = [(kind, re.compile(rf'(?i)(?:{word})(?:{_COLON}(?P<exact>{exact})|{_LOOSE}(?P<loose>{loose}))'), re.compile(rf'(?i)(?:{word})\s*$'), re.compile(rf'(?i)(?:{exact})')) for kind, word, exact, loose in (
    # Without a colon the value itself must look like a password or an account name, not like a word or a count.
    ('secret', _SECRET, r"""[!-~]{3,}[^\s,;)\]"']""", r"""(?=[!-~]*[a-z])(?=[!-~]*\d)(?!v\d)[!-~]{5,}[^\s,;)\]"']"""),
    ('identity', '계좌(?: ?번호)?', *[rf'(?!{PHONE.pattern}|(?:19|20)\d\d-?\d\d-?\d\d(?!\d))\d(?:[ -]?\d){{6,15}}(?![ -]?\d|원)']*2),
    ('identity', '카드(?: ?번호)?', *[rf'(?!(?:19|20)\d\d{SEP}(?:0[1-9]|1[0-2]){SEP}(?:0[1-9]|[12]\d|3[01]))\d(?:{SEP}\d){{13,15}}(?!\d)']*2),
    ('user_id', '아이디|계정|(?:로그인|사용자) ?id', rf'(?=[!-~]*[a-z]){_ID}', rf'(?=[a-z]*[\d._@-])(?=[!-~]*[a-z]){_ID}'),
)]
# Institutions in the same KFTC list. The second group are also everyday words and regions, so they count only in front of the number.
_BANK = r'은행|뱅크|금고|농협|수협|신협|우체국(?! ?택배)|산림조합|증권|금융투자|신한|씨티|카카오|토스|(?<![a-z])(?:sc제일|kb|ibk|nh|kdb|hsbc)'
_BANK_WORD = r'(?<![가-힣])(?:산업|기업|국민|하나|우리|제일|대구|부산|광주|제주|전북|경남)'
_ACCOUNT = rf'(?!{PHONE.pattern}|(?:19|20)\d\d-?(?:0[1-9]|1[0-2])-?(?:0[1-9]|[12]\d|3[01])|\d{{3}}-\d\d-\d{{5}}(?![\d-]))\d(?:-?\d){{9,15}}(?!-?\d|원)'
BESIDE = (
    ('identity', re.compile(rf'(?i)(?:{_BANK}|{_BANK_WORD})[^\w\r\n]{{0,3}}(?P<value>{_ACCOUNT})')),
    ('identity', re.compile(rf'(?i)(?<![\d-])(?P<value>{_ACCOUNT})[^\w\r\n]{{0,3}}(?:{_BANK}|{_BANK_WORD}은행)')),
    # 'ID' alone names documents and records far more often than people, so it counts only just before a password.
    ('user_id', re.compile(rf'(?i)(?<![a-z])id\s*[:=]\s*(?!(?:str|string|int|number)\b)(?=[!-~]*[a-z])(?P<value>{_ID})(?=[^\n]{{0,40}}\n?[^\n]{{0,20}}(?:{_SECRET})\s*[:=])')),
)


def is_card(number):
    """Card numbers end in a check digit (Luhn), which years, amounts and serial numbers match one time in ten."""
    digits = [int(char) for char in reversed(number) if char.isdigit()]
    return (sum(digits[::2]) + sum(sum(divmod(2*digit, 10)) for digit in digits[1::2])) % 10 == 0


def cued_values(text, field):
    """Yield (start, end, kind) for values named by the word before them or, in a table, by the last word of the heading."""
    for kind, inline, heading, shape in CUES:
        yield from ((*match.span('exact' if match['exact'] else 'loose'), kind) for match in inline.finditer(text))
        if heading.search(field) and shape.fullmatch(text.strip()):
            yield len(text)-len(text.lstrip()), len(text.rstrip()), kind
    yield from ((*match.span(), 'identity') for match in CARD.finditer(text) if is_card(match[0]))
    yield from ((*match.span('value'), kind) for kind, pattern in BESIDE for match in pattern.finditer(text))


# Everyday words that follow a label without being a person's name, and other field names that end a value.
OTHER_FIELDS = ('부서', '부서명', '소속', '직급', '직책', '직위', '직무', '회사', '회사명', '주소', '지역', '근무지', '비고', '상태', '성별', '나이', '연령', '생년월일',
                '입사일', '날짜', '일자', '기간', '기한', '금액', '급여', '제목', '내용', '역할', '구분', '분류', '번호', '메모', '사유', '수량', '단가')
NOUNS = '|'.join((*OTHER_FIELDS, '변경', '정보', '전체', '공개', '기재', '표기', '확인', '입력', '등록', '조회', '수정', '신청', '안내', '목록', '검색', '선택', '정렬', '지정', '배정', '연락', '문의',
                  '미정', '정책', '설정', '인증', '전송', '전달', '주의', '한도', '이상', '이하', '이후', '이전', '이용', '유형', '유무', '여부', '현황', '표시', '형식', '규칙', '중복', '진행', '전화',
                  '자료', '지원', '요청', '승인', '검토', '회신', '이메일', '아이디', '비밀번호'))
# A surname starts the name; particles that a name cannot contain may follow it directly.
PERSON = re.compile(rf"""(?!(?:{NOUNS})(?:이|가|은|는|을|를|의|에|로|으로|란|자|일|명|률|[가-힣]{{2}})?(?![가-힣]))
    (?:(?:남궁|독고|선우|황보|제갈|사공)[가-힣]{{1,2}}|[강고공곽구권길김나남노도류마문민박반방배백변봉서석설성소손송신심안양엄여연염오왕우원유윤은이인임장전정조주지진차채천최추표하한함허현홍황][가-힣]{{1,3}}?)
    (?=(?:님|씨|입니다|이며|이고|에게|께)?(?![가-힣]))|[A-Z][a-z]+(?:[ ]?[A-Z][a-z]+)+(?![a-z])""", re.X)
LABELS = {'name': '인물', 'phone': '전화', 'email': '이메일', 'identity': '식별번호', 'user_id': 'ID'}


def pseudonym(value, kind, key, resolver):
    """Equivalent spellings share a keyed digest, and the digest alone selects the number."""
    if key is None or resolver is None:
        raise ValueError('가상 값 생성 키와 번호 발급기가 필요합니다.')
    if kind == 'phone':
        value = re.sub(r'^820?', '0', re.sub(r'\D', '', value)) or value
    elif kind == 'identity':
        value = re.sub(r'[\W_]', '', value)
    else:
        value = ''.join(value.split())
        if kind == 'email':
            value = value.lower()
    serial = resolver(kind, hmac.new(key, value.encode('utf-8'), 'sha256').digest())
    return f'[{LABELS[kind]}_{serial:02d}]'


def field_kind(field, options):
    normalized = field.strip().lower().replace(' ', '')
    for rule in reversed(options.fields):
        if rule.field.strip().lower().replace(' ', '') == normalized:
            return rule.kind
    return next((kind for kind, fields in FIELDS.items() if normalized in fields), None)


@lru_cache(maxsize=64)
def field_names(rules, edge, tail):
    """Find field names in a line. The first group tells protected fields from others that only end a value."""
    spelled = lambda names: '|'.join(' *'.join(map(re.escape, name.replace(' ', ''))) for name in sorted(names, key=len, reverse=True))
    known = {name for names in FIELDS.values() for name in names} | {rule.strip().lower() for rule in rules}
    return re.compile(rf'(?i){edge}(?:({spelled(known)})|(?:{spelled(OTHER_FIELDS)})){tail}')


# Unknown words end a value only after a clear separator.
NEXT_FIELD = re.compile(r'(?:[^\S\n][/|·]|[,;](?=\s)|[^\S\n]{2,}|\()[^\S\n]*(?=[A-Za-z가-힣][\w ]{0,14}[:=：])')


def labeled_values(text, options):
    """Yield (start, end, kind) for the value after each protected field name, up to the next field."""
    marks = list(field_names(tuple(rule.field for rule in options.fields), r'(?<![\w.-])', r'\s*+[:=：]\s*+').finditer(text))
    for mark, after in zip(marks, [*marks[1:], None]):
        if not (kind := mark[1] and field_kind(mark[1], options)): continue
        start, end = mark.end(), text.find('\n', mark.end())
        if end < 0: end = len(text)
        stops = [found.start() for found in (after, NEXT_FIELD.search(text, start, end)) if found and start < found.start() < end]
        value = text[start:min([end, *stops])].rstrip()
        if stops:
            if kind == 'secret':
                stripped = value.rstrip('/|,;·(')
                if stripped != value and stripped[-1:].isspace():
                    value = stripped.rstrip()
            else:
                value = value.rstrip(' \t/|,;·(')
        # '파일 이름: ...' and '부서 영업팀 이름: ...' look alike, so a field name after another word needs a person's name.
        before = text[text.rfind('\n', 0, mark.start())+1:mark.start()]
        joined = before.strip() and before.rstrip()[-1].isalnum() and len(before)-len(before.rstrip()) < 2
        person = PERSON.match(value) if kind == 'name' else None
        if person and (joined or re.fullmatch('(?:님|씨|입니다|이며|이고|에게|께)?[.,]?', value[person.end():])):
            value = person[0]
        if value and (person or kind != 'name' or not joined):
            yield start, start+len(value), kind


def _split(text, start, end, kind, exact):
    """Leave values with their own pattern to that pattern and cover what remains of a field value."""
    inside = sorted(span for span in exact if start <= span[0] and span[1] <= end)
    if kind == 'secret' or not inside:
        return [(start, end, kind)]
    result, position = [], start
    for left, right in [*inside, (end, end)]:
        rest = text[position:left]
        words = re.search(r'\w.*\w|\w', rest, re.S)
        # After a number or address, plain words such as '확인' are kept but anything like a name or code is not.
        if words and (kind in ('name', 'user_id') or re.search('[A-Za-z0-9]', rest) or any(PERSON.match(word) for word in rest.split())):
            result.append((position+words.start(), position+words.end(), kind))
        position = max(position, right)
    return result


# In typed text a field name proves nothing by itself: people also paste code ('password: str') and plain notes ('담당자: 개발팀').
TYPED = {'name': PERSON, 'secret': re.compile(r"""(?![\w.]*[(\[]|[$<{])(?=\S*\d)(?=\S*[A-Za-z])[^\s,;]{3,}[^\s,;.)\]}"'`]""")}


def typed_value(text, start, end, kind):
    """Narrow a named value to the part that looks like one, or to nothing."""
    while start < end and text[start] in '"\'`': start += 1
    match = TYPED.get(kind, re.compile(r'(?=\S*\d)\S*\w(?:[ -]\d+)*')).match(text, start, end)
    return [(*match.span(), kind)] if match else []


# Cards are written 4-4-4-4, 4-6-5 or 4-6-4. The value is already known to be private here, so this shape only chooses how to show it.
CARD_SHAPE = re.compile(rf'\d{{4}}(?:{SEP}\d{{4}}){{3}}|3\d{{3}}{SEP}\d{{6}}{SEP}\d{{4,5}}')


def _stars(value, head, tail=0):
    """Hide every letter and digit but the first and last few, so the separators still show the format."""
    places = [index for index, char in enumerate(value) if char.isalnum()]
    hidden = set(places[head:len(places)-tail])
    return ''.join('*' if index in hidden else char for index, char in enumerate(value))


def partial(value, kind):
    """Mask the way Korean forms do: 홍*동, 010-****-5678, 900101-1******. A value of another shape keeps at most half, up to three characters."""
    if kind == 'name':
        return re.sub(r'[^\W_]+', lambda word: word[0][:-1][:1]+'***' if word[0].isascii() else _stars(word[0], len(word[0]) > 1, len(word[0]) > 2), value)
    if kind == 'user_id':
        return value[:min(3, len(value)-1)]+'***'
    if kind == 'email' and re.fullmatch(r'[^\s@]+@[^\s@]+', value):
        local, _, domain = value.partition('@')
        return local[:max(1, min(3, len(local)//2))]+'***@'+domain
    if kind == 'phone' and PHONE.fullmatch(value):
        digits = re.sub(r'\D', '', value)
        abroad, digits = ('+82-', re.sub('^820?', '', digits)) if '+' in value else ('', digits)
        area = re.match('0?(?:2|50.|..)', digits)[0]
        return f'{abroad}{area}-****-{digits[-4:]}'
    if kind == 'identity':
        if IDENTITY.fullmatch(value): return _stars(value, 7)
        if CARD_SHAPE.fullmatch(value): return _stars(value, 4, 4)
        if re.fullmatch(r'\d(?:[ -]?\d){9,15}', value) and not re.fullmatch(r'\d\d-\d\d-\d{6}-\d\d', value):  # That is a driver's license.
            return _stars(value, 3, 3)
    return _stars(value, min(3, sum(map(str.isalnum, value))//2))


def replacement(value, kind, level, privacy_mode=None, pseudonym_key=None, resolver=None):
    if kind != 'secret' and privacy_mode is not None:
        if privacy_mode == 'raw':
            return value, 'raw'
        if privacy_mode == 'partial':
            return partial(value, kind), 'masked'
        return pseudonym(value, kind, pseudonym_key, resolver), 'pseudonymized'
    if level == 'allow' or (level == 'low' and kind not in ('secret', 'identity')):
        return value, 'raw'
    if level == 'medium' and kind not in ('secret', 'identity'):
        if kind == 'name':
            masked = value[0] + ('*' * (len(value)-2) + value[-1] if len(value)>2 else '*')
        elif kind == 'phone':
            digits = re.sub(r'\D', '', value)
            masked = digits[:3]+'-****-'+digits[-4:] if len(digits)>=10 else '[전화번호]'
        elif kind == 'email' and '@' in value:
            local, domain = value.rsplit('@', 1)
            masked = local[:1]+'***@'+domain
        else:
            keep = min(4, max(0, len(value)-3))
            masked = value[:keep]+'*'*max(3, len(value)-keep)
        return masked, 'masked'
    return '['+{'name':'이름','phone':'전화번호','email':'이메일','identity':'고위험 식별정보','user_id':'사용자 ID','secret':'비밀값'}[kind]+']', 'redacted'


def guard(parts, options, pseudonym_key=None, resolver=None, checkpoint=lambda: None, typed=False):
    # Direct analyze_string calls only: no scan filters, verify methods, plugins from user paths,
    # global transient settings, remote validation, or model calls.
    detectors = [cls() for cls in (AWSKeyDetector, AzureStorageKeyDetector, BasicAuthDetector,
        GitHubTokenDetector, GitLabTokenDetector, JwtTokenDetector, KeywordDetector,
        OpenAIDetector, PrivateKeyDetector, SlackDetector, StripeDetector)]
    entropy = [Base64HighEntropyString(), HexHighEntropyString()]
    patterns = [('identity', IDENTITY), ('identity', ACCOUNT), ('phone', PHONE), ('email', EMAIL)]
    if options.custom_terms:
        # Longest first, so a company name is not split by a shorter registered word.
        terms = sorted(options.custom_terms, key=len, reverse=True)
        # Line breaks and picture text can add or lose spaces anywhere in a name.
        patterns.append(('name', re.compile('|'.join(r'\s*'.join(map(re.escape, ''.join(term.split()))) for term in terms), re.I)))
    findings, output = [], []
    blocked = False
    for part in parts:
        checkpoint()
        text = part.text
        if PRIVATE.search(text):
            findings.append({'location':part.location, 'kind':'private_key', 'action':'raw' if options.level=='allow' else 'blocked', 'count':1})
            if options.level != 'allow':
                blocked = True
                continue
        spans = [(*match.span(), kind) for kind, pattern in patterns for match in pattern.finditer(text)]
        exact = [span[:2] for span in spans]
        kind = field_kind(part.field, options)
        if kind and text.strip():
            start = len(text)-len(text.lstrip()); end = len(text.rstrip())
            spans += _split(text, start, end, kind, exact)
        for start, end, labeled in labeled_values(text, options):
            spans += typed_value(text, start, end, labeled) if typed else _split(text, start, end, labeled, exact)
        named = [*cued_values(text, part.field), *((*match.span(match.lastindex), 'secret') for match in ASSIGNMENT.finditer(text))]
        for start, end, named_kind in named:
            spans += typed_value(text, start, end, named_kind) if typed and named_kind == 'secret' else [(start, end, named_kind)]
        for match in DB_URI.finditer(text):
            spans.append((*match.span(1), 'secret'))
        for detector in detectors:
            # The GitLab patterns end with \w, which rejects a token followed by a Korean particle.
            source = re.sub(r'[^\x00-\x7f]', ' ', text) if isinstance(detector, GitLabTokenDetector) else text
            for value in set(detector.analyze_string(source)):
                if not value: continue
                for match in re.finditer(re.escape(value), text):
                    spans += typed_value(text, *match.span(), 'secret') if typed and isinstance(detector, KeywordDetector) else [(*match.span(), 'secret')]
        for detector in entropy:
            for value in set(detector.analyze_string(text)):
                if len(value)>=20 and detector.calculate_shannon_entropy(value)>detector.entropy_limit:
                    for match in re.finditer(re.escape(value), text):
                        spans.append((*match.span(), 'secret'))
        # 'password@host' in a connection address is not an e-mail address; keep the host readable.
        credentials = [(start, end) for start, end, kind in spans if kind == 'secret' and text[end:end+1] == '@']
        spans = [span for span in spans if span[2] != 'email' or not any(start <= span[0] < end for start, end in credentials)]
        # Union overlaps, giving secrets precedence so a field mask cannot weaken a key guard.
        merged = []
        rank = {'secret':0,'identity':1,'phone':2,'email':3,'name':4,'user_id':5}
        for start, end, kind in sorted(set(spans)):
            if merged and start < merged[-1][1]:
                old = merged[-1]; merged[-1] = (old[0], max(end,old[1]), min((old[2],kind), key=rank.get))
            else: merged.append((start,end,kind))
        pieces, position = [], 0
        for start,end,kind in merged:
            value, action = replacement(text[start:end],kind,options.level,options.privacy_mode,pseudonym_key,resolver)
            pieces += [text[position:start], value]
            position = end
            findings.append({'location':part.location,'kind':kind,'action':action,'count':1})
            if len(findings)>10000: raise ValueError('탐지 결과 한도를 초과했습니다.')
        output.append({'location':part.location, 'text':''.join(pieces)+text[position:], 'heading':part.heading, 'header':part.header})
    # No finding contains the matched value, field label or raw filename.
    return {'status':'blocked' if blocked else 'ready', 'level':options.level, 'privacy_mode':options.privacy_mode,
        'rule_version':RULE_VERSION,'findings':findings,
        'parts':[] if blocked else output}
