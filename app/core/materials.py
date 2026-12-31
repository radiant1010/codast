"""Project-scoped original and protected text attachments."""
import hashlib
import json
from collections import Counter
from contextlib import contextmanager, nullcontext
from threading import Lock
from time import monotonic
from pathlib import Path
from uuid import uuid4
from app.core.data_guard import GuardOptions, Part, RULE_VERSION, guard
from app.core.material_extract import extract
from app.core.material_assets import ProtectedImages
from app.core.material_image_guard import protect
from app.core.material_markdown import to_markdown
from app.core.material_context import index_material, retrieve, search_terms
from app.core.storage import now
from app.core.material_originals import OriginalFiles, ORIGINAL_POLICY, ORIGINAL_NOTICE, validate_original, manifest
from app.models.schemas import ContextPart


def fingerprint(options):
    # Keep pre-selection fingerprints valid when the new option is unused.
    excluded = {'excel_sheets'} if not options.excel_sheets else set()
    if not options.custom_terms:
        excluded.add('custom_terms')
    excluded.add('test_data')  # Label for future uploads, not a content protection policy.
    if options.privacy_mode is None:
        excluded.add('privacy_mode')
    return hashlib.sha256((RULE_VERSION+options.model_dump_json(exclude=excluded)).encode()).hexdigest()


class SensitiveText(PermissionError):
    """Typed text held back until the person decides. The report shows masked text and never the values."""

    def __init__(self, report):
        super().__init__('인증용 개인 키가 있어 보내지 않았습니다. 키를 지우고 다시 보내세요.' if report['blocked'] else '개인정보나 비밀값이 있어 보내지 않았습니다.')
        self.report = report


class Materials:
    def __init__(self, storage):
        self.storage = storage
        self.originals = OriginalFiles(storage.path)
        self.images = ProtectedImages(storage.path)
        self.pending = {}
        self.pending_lock = Lock()

    def options(self, project):
        with self.storage.connect() as db:
            row = db.execute('SELECT options FROM guard_options WHERE project=?',(project,)).fetchone()
        return GuardOptions.model_validate_json(row[0]) if row else GuardOptions()

    def configure(self, project, options):
        with self.storage.connect() as db:
            db.execute('INSERT INTO guard_options VALUES (?,?) ON CONFLICT(project) DO UPDATE SET options=excluded.options',
                       (project,options.model_dump_json()))
        return options

    def guarded(self, project, parts, options, checkpoint=lambda: None, typed=False):
        try:
            replace = options.privacy_mode == 'replace'
            key = self.storage.guard_pseudonym_key(project) if replace else None
            with self.storage.guard_pseudonyms(project) if replace else nullcontext() as resolver:
                return guard(parts, options, key, resolver, checkpoint, typed)
        except Exception:
            raise ValueError('민감정보 검사에 실패했습니다. '+('보내지 않았습니다.' if typed else '자료를 저장하거나 전달하지 않았습니다.')) from None

    def screen(self, project, texts, choice=None):
        """Check typed fields before they are stored or sent; return them as the person chose ('mask' or 'send')."""
        report = self.guarded(project, [Part(field, text) for field, text in texts.items()], self.options(project), typed=True)
        counts = Counter(item['kind'] for item in report['findings'] if item['action'] != 'raw')
        blocked = report['status'] == 'blocked'
        masked = {part['location']: part['text'] for part in report['parts']}
        if blocked or counts and choice not in ('mask', 'send'):
            raise SensitiveText({'findings': [{'kind': kind, 'count': count} for kind, count in counts.items()], 'text': masked, 'blocked': blocked})
        return texts if choice == 'send' else masked

    def import_file(self, project, filename, content, test_data=False, mode='text'):
        return self.persist(project, self.prepare(project, filename, content, test_data, mode=mode))

    def prepare(self, project, filename, content, test_data=False, checkpoint=lambda: None, mode='text'):
        checkpoint()
        if mode == 'original':
            suffix = validate_original(filename, content, checkpoint)
            identity = uuid4().hex
            report = dict(id=identity, label='자료 '+identity[:8]+suffix, created_at=now(), test_data=test_data,
                          mode='original', status='ready', bytes=len(content), sha256=hashlib.sha256(content).hexdigest(),
                          findings=[], omissions=[], notices=[], notice=ORIGINAL_NOTICE)
            return ORIGINAL_POLICY, report, content, {}
        if mode != 'text':
            raise ValueError('첨부 방식은 original 또는 text여야 합니다.')
        options = self.options(project)
        notices = []
        parts, omissions = extract(filename, content, options, notices, checkpoint)
        checkpoint()
        report, filtered, images = protect(parts, options, lambda parts: self.guarded(project, parts, options, checkpoint), checkpoint)
        notices[:0] = report['notices']
        if report['status'] == 'ready' and not images and not any(part.image is None and part.text.strip() for part in parts):
            raise ValueError('전달할 수 있는 글자나 이미지가 없습니다. '+' '.join(notices))
        try:
            text = to_markdown(filtered, Path(filename).suffix.lower(), checkpoint) if report['status']=='ready' else ''
        except Exception:
            raise ValueError('문서 변환에 실패했습니다. 자료를 저장하거나 전달하지 않았습니다.') from None
        identity = uuid4().hex
        # Filenames may contain personal data; retain only format + generated ID.
        report.update(id=identity, label='자료 '+identity[:8]+Path(filename).suffix.lower(),
                      created_at=now(), test_data=test_data, omissions=omissions, notices=notices, mode='text')
        if Path(filename).suffix.lower() in {'.pdf', '.pptx'}:
            report['context_structure'] = 'native-pages-v1'
        checkpoint()
        return fingerprint(options), report, text, images

    def persist(self, project, prepared):
        policy, report, text, images = prepared
        created = False
        try:
            with self.storage.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT COUNT(*) FROM materials WHERE project=?',(project,)).fetchone()[0]>=100:
                    raise ValueError('자료는 프로젝트별 100개까지 보관합니다. 불필요한 자료를 삭제하세요.')
                if policy == ORIGINAL_POLICY:
                    self.originals.write(project, report, text)
                    created = True
                    text = ''
                for asset in report.get('assets', []):
                    self.images.write(project, dict(asset, material=report['id']), images[asset['id']])
                db.execute('INSERT INTO materials VALUES (?,?,?,?,?)',
                           (report['id'],project,policy,json.dumps(report,ensure_ascii=False),text))
                if text:
                    index_material(db, report['id'], text)
        except BaseException:
            if created:
                self.originals.delete(project, report)
            if images:
                self.images.delete_all(project, report['id'])
            raise
        return report

    def stage(self, project, prepared):
        with self.pending_lock:
            self.pending = {k:v for k,v in self.pending.items() if v[0]>monotonic()}
            if len(self.pending)>=10:
                raise ValueError('검사 대기 자료가 많습니다. 잠시 후 다시 첨부하세요.')
            token = uuid4().hex
            self.pending[(project, token)] = (monotonic()+60, prepared)
            return token

    def discard(self, project, token):
        with self.pending_lock:
            self.pending.pop((project, token), None)

    def commit(self, project, token):
        with self.pending_lock:
            item = self.pending.pop((project, token), None)
        if not item or item[0]<=monotonic():
            raise FileNotFoundError('검사 결과가 만료되었거나 취소됐습니다. 다시 첨부하세요.')
        if item[1][0] not in (ORIGINAL_POLICY, fingerprint(self.options(project))):
            raise ValueError('보호 설정이 바뀌었습니다. 다시 첨부하세요.')
        return self.persist(project, item[1])

    def list(self, project):
        current = fingerprint(self.options(project))
        with self.storage.connect() as db:
            rows = db.execute('SELECT report,fingerprint FROM materials WHERE project=? ORDER BY rowid DESC',(project,)).fetchall()
        return [dict(json.loads(row['report']), stale=row['fingerprint'] not in (ORIGINAL_POLICY, current)) for row in rows]

    def read(self, project, identity):
        with self.storage.connect() as db:
            row = db.execute('SELECT * FROM materials WHERE project=? AND id=?',(project,identity)).fetchone()
        if not row: raise FileNotFoundError('자료를 찾을 수 없습니다.')
        return dict(row)

    def delete(self, project, identity):
        with self.storage.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT report FROM materials WHERE project=? AND id=?', (project, identity)).fetchone()
            if not row:
                return  # Preserve idempotent deletion; never touch another project's files.
            report = json.loads(row['report'])
            if report.get('mode') == 'original':
                self.originals.delete(project, report)
            if report.get('assets'):
                self.images.delete_all(project, identity)
            db.execute('DELETE FROM material_chunks WHERE material IN (SELECT id FROM materials WHERE project=? AND id=?)', (project,identity))
            db.execute('DELETE FROM materials WHERE project=? AND id=?',(project,identity))

    def original(self, project, identity):
        report = json.loads(self.read(project, identity)['report'])
        if report.get('mode') != 'original':
            raise ValueError('이 자료에는 원본이 보관되어 있지 않습니다. 원본 방식으로 다시 첨부하세요.')
        return self.originals.read(project, report)

    def asset(self, project, identity, asset_id):
        report = json.loads(self.read(project, identity)['report'])
        asset = next((item for item in report.get('assets', []) if item['id'] == asset_id), None)
        if asset is None:
            raise FileNotFoundError('마스킹 이미지를 찾을 수 없습니다.')
        return self.images.read(project, dict(asset, material=identity))

    def _files(self, project, identities, files):
        """Checked files a run may read: selected originals and the masked pictures its own text links to."""
        for identity in dict.fromkeys(identities):
            report = json.loads(self.read(project, identity)['report'])
            if report.get('mode') == 'original':
                yield (report, *self.original(project, identity))
            for asset in report.get('assets', []):
                path = self.images.path(project, dict(asset, material=identity))
                if any(f']({path.as_posix()})' in part.content for part in files):
                    yield (report, *self.asset(project, identity, asset['id']))

    def original_paths(self, project, identities, files=()):
        return [str(path) for _, path, _ in self._files(project, identities, files)]

    def _link(self, project, report, text):
        """Point the text's picture references at their checked files; never recreate a missing one."""
        # ponytail: one absolute path per link; name the folder once if long scans reach the context limit.
        used = []
        for asset in report.get('assets', []):
            reference = f'](asset:{asset["id"]}.png)'
            if reference in text:
                text = text.replace(reference, f']({self.asset(project, report["id"], asset["id"])[0].as_posix()})')
                used.append(asset['id'])
        if not report.get('assets'):
            return text, used
        notice = (f'[이 자료에는 민감정보를 가린 이미지 {len(used)}개가 연결되어 있습니다. 그래프, 도표, 스캔 내용은 링크 경로의 PNG 파일을 '
                  '직접 읽어 확인하고, 읽지 못하면 알리세요. 검은 상자와 라벨은 가려진 정보입니다.') if used else '['
        if missing := len(report['assets'])-len(used):
            notice += f'{" " if used else ""}이미지 {missing}개는 이 발췌에 없습니다. 이미지 속 글자는 검색되지 않으므로 필요하면 전체 자료를 요청하세요.'
        return notice+']\n\n'+text, used

    @contextmanager
    def original_delivery(self, project, identities, context, cwd):
        """Give a native sandbox selected files inside its cwd, then remove the copies."""
        # shortcut: forced host termination can leave excluded copies; add startup recovery if needed.
        copies, replacements, links = [], {}, {}
        directory = None
        try:
            for report, source, data in self._files(project, identities, context.files):
                if directory is None:
                    root = self.originals.check_path(Path(cwd) / '.codast-attachments')
                    root.mkdir(exist_ok=True)
                    self.originals.check_path(root)
                    # Ignore transient bytes even when the selected project has no ignore rules.
                    with self.originals.lock:
                        for name, content in (('.gitignore', '*\n'), ('.gitattributes', '* export-ignore\n')):
                            marker = self.originals.check_path(root / name)
                            try:
                                with marker.open('x', encoding='utf-8') as stream:
                                    stream.write(content)
                            except FileExistsError:
                                if self.originals.check_path(marker).read_text(encoding='utf-8') != content:
                                    raise ValueError('첨부 임시 폴더의 제외 설정이 변경되었습니다.')
                    candidate = root / uuid4().hex
                    # Inherit the workspace ACL, unlike tempfile's owner-only Windows directory.
                    candidate.mkdir()
                    directory = candidate
                path = self.originals.check_path(directory / source.name)
                with path.open('xb') as stream:
                    copies.append(path)
                    stream.write(data)
                if report.get('mode') == 'original':
                    replacements[(report['label'], str(source))] = json.dumps(manifest(path, report), ensure_ascii=False)
                else:
                    links[f']({source.as_posix()})'] = f']({path.as_posix()})'
            # A delete racing preparation must fail before dispatch and leave no copy.
            self.original_paths(project, identities, context.files)
            sent = context.model_copy(deep=True)
            for part in sent.files:
                for source, copy in links.items():
                    part.content = part.content.replace(source, copy)
                try:
                    info = json.loads(part.content)
                except ValueError:
                    continue
                if isinstance(info, dict) and info.get('mode') == 'original' and isinstance(info.get('path'), str):
                    replacement = replacements.get((part.path, info.get('path')))
                    if replacement is not None:
                        part.content = replacement
            yield sent
        finally:
            for path in copies:
                self.originals.check_path(path).unlink(missing_ok=True)
            if directory is not None:
                self.originals.check_path(directory).rmdir()

    def selected(self, project, identities, query='', budget=24000):
        current = fingerprint(self.options(project))
        selected, reports, rows = [], [], []
        for identity in dict.fromkeys(identities):
            row = self.read(project, identity)
            report = json.loads(row['report'])
            if report['status']!='ready': raise ValueError('차단된 자료는 전달할 수 없습니다.')
            if row['fingerprint'] not in (ORIGINAL_POLICY, current): raise ValueError('가드 설정이 변경되었습니다. 선택 자료를 다시 업로드하세요.')
            if report.get('mode') == 'original':
                path, _ = self.original(project, identity)
                row['content'] = json.dumps(manifest(path, report), ensure_ascii=False)
            reports.append(report)
            rows.append(row)
        terms = search_terms(query)
        large = sum(len(row['content']) > 8000 for row in rows) if terms else 0
        reserved = sum(len(ContextPart(path=report['label'], content=self._link(project, report, row['content'])[0]).model_dump_json()) + 2
                       for row, report in zip(rows, reports) if not terms or len(row['content']) <= 8000)
        share = min(6000, (budget - reserved) // max(1, large) - 128)
        with self.storage.connect() as db:
            for row, report in zip(rows, reports):
                if report.get('mode') == 'original':
                    selected.append(ContextPart(path=report['label'], content=row['content']))
                    report['delivery'] = {'mode': 'original', 'bytes': report['bytes'], 'sha256': report['sha256']}
                    continue
                native = Path(report['label']).suffix.lower() in {'.pdf', '.pptx'}
                structured = native and report.get('context_structure') == 'native-pages-v1'
                # Older native uploads have no reliable page boundaries in their saved copy.
                query_terms = [] if native and not structured else terms
                text, ranges = retrieve(db, row['id'], row['content'], query_terms, share, whole_pages=structured)
                report['delivery'] = {'mode':'excerpt' if ranges else 'full', 'source_chars':len(row['content']),
                                      'sent_chars':len(text), 'ranges':ranges}
                text, used = self._link(project, report, text)
                if report.get('assets'):
                    report['delivery']['assets'] = used
                selected.append(ContextPart(path=report['label'],content=text))
        return selected, {'scope':'attachments','state':'prepared','materials':reports} if reports else None
