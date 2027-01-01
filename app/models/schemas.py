from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator


PROJECT_NAME_PATTERN = r"^[a-zA-Z0-9가-힣ㄱ-ㅣ\u1100-\u11ff][a-zA-Z0-9가-힣ㄱ-ㅣ\u1100-\u11ff_-]{0,63}$"

CliClient = Literal['codex', 'claude', 'antigravity']


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(StrictModel):
    name: str = Field(pattern=PROJECT_NAME_PATTERN)


class WorkspaceRegister(ProjectCreate):
    path: str = Field(min_length=1, max_length=4096)


class ExecutionSettings(StrictModel):
    client: Literal['mock'] | CliClient = 'mock'
    model: str | None = Field(default=None, min_length=1, max_length=200, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$')
    reasoning_effort: Literal['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'] | None = None
    ultracode: bool | None = None

    @model_validator(mode='after')
    def validate_reasoning(self):
        if self.client != 'claude' and self.ultracode is not None:
            raise ValueError('Ultracode는 Claude 전용 설정입니다.')
        if self.client in ('claude', 'antigravity') and self.reasoning_effort in ('none', 'minimal', 'ultra'):
            raise ValueError(('Claude' if self.client == 'claude' else 'Antigravity') + '가 지원하지 않는 추론 강도입니다.')
        if self.client == 'mock' and self.reasoning_effort is not None:
            raise ValueError('추론 강도는 Codex, Claude 또는 Antigravity에서 설정하세요.')
        return self


class Command(ExecutionSettings):
    chat_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    text: str = Field(min_length=1, max_length=8000, pattern=r"\S")
    raw_text: str | None = Field(default=None, max_length=8000)
    cwd: str = "."
    context_paths: list[str] = Field(default_factory=list, max_length=10)
    material_ids: list[str] = Field(default_factory=list, max_length=10)
    task: str = Field(default="", max_length=120)
    mode: Literal['read-only', 'workspace-write'] = 'read-only'
    fresh: bool = False


class MessageCreate(StrictModel):
    text: str = Field(min_length=1, max_length=8000, pattern=r"\S")
    task: str = Field(default="", max_length=120)


class MessageMove(StrictModel):
    task: str = Field(max_length=120)


class FileWrite(StrictModel):
    path: str
    content: str = Field(max_length=65536)


class ProjectSettings(ExecutionSettings):
    timeout_seconds: int | None = Field(default=600, ge=1, strict=True)
    cwd: str = Field(default=".", max_length=1024)
    context_paths: list[str] = Field(default_factory=list, max_length=10)
    mode: Literal['read-only', 'workspace-write'] = 'read-only'


class ChatRequest(Command):
    request_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r'^[a-zA-Z0-9_-]+$')
    action: Literal['note', 'run'] = 'note'
    auto_route: bool = True


class TaskUpdate(StrictModel):
    chat_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    task: str = Field(min_length=1, max_length=120, pattern=r'\S')
    title: str | None = Field(default=None, min_length=1, max_length=120, pattern=r'\S')
    status: Literal['active', 'paused', 'done'] | None = None
    pinned: bool | None = None
    archived: bool | None = None


class ChatCreate(StrictModel):
    task: str = Field(min_length=1, max_length=120, pattern=r'\S')


class WorkItemCreate(StrictModel):
    chat_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    title: str = Field(min_length=1, max_length=120, pattern=r'\S')
    goal: str = Field(min_length=1, max_length=8000, pattern=r'\S')
    done_criteria: str = Field(min_length=1, max_length=8000, pattern=r'\S')


class WorkItemRun(Command):
    expected_revision: int = Field(ge=1)
    request_id: str = Field(min_length=1, max_length=128, pattern=r'^[a-zA-Z0-9_-]+$')


class WorkItemControl(StrictModel):
    expected_revision: int = Field(ge=1)
    action: Literal['pause', 'resume', 'cancel']
    reason: str = Field(default='', max_length=1000)

    @model_validator(mode='after')
    def require_reason(self):
        if self.action != 'resume' and not self.reason.strip():
            raise ValueError('보류 또는 취소 사유를 입력하세요.')
        return self


class WorkItemVerification(StrictModel):
    expected_revision: int = Field(ge=1)
    run_id: str = Field(pattern=r'^[a-f0-9]{32,64}$')
    verdict: Literal['passed', 'failed', 'inconclusive']
    criteria_met: bool = False
    note: str = Field(min_length=1, max_length=4000, pattern=r'\S')

    @model_validator(mode='after')
    def confirmed_completion(self):
        if self.verdict == 'passed' and not self.criteria_met:
            raise ValueError('완료 조건을 모두 확인한 뒤 통과로 기록하세요.')
        return self


class ClientConfig(StrictModel):
    path: str = Field(default='', max_length=2048)


class OnboardingSelection(StrictModel):
    project: str | None = Field(default=None, pattern=PROJECT_NAME_PATTERN)
    client: CliClient | None = None
    deferred: bool = False


class RouteRequest(StrictModel):
    text: str = Field(min_length=1, max_length=8000, pattern=r'\S')


class ContextPart(BaseModel):
    path: str
    content: str


class AgentContext(BaseModel):
    task: str
    rules: list[ContextPart]
    files: list[ContextPart]
    history: list[dict] = Field(default_factory=list)


class AgentResult(BaseModel):
    adapter: str
    output: str
    final_output: str | None = None
    run_id: str | None = None
    session_id: str | None = None
    usage: dict | None = None
    execution_model: str | None = None
    context_usage: dict | None = None


class RulebookEntry(StrictModel):
    trashed: bool = False
    id: str = Field(min_length=1, max_length=64, pattern=r'^[a-zA-Z0-9_-]+$')
    name: str = Field(min_length=1, max_length=80, pattern=r'\S')
    folder: str = Field(default='', max_length=242)
    enabled: bool = True
    content: str | None = Field(default=None, max_length=24000)


class RulebookSettings(StrictModel):
    enabled: bool = True
    include_project_rules: bool = True
    content: str | None = Field(default=None, max_length=24000)
    folders: list[str] = Field(default_factory=list, max_length=40)
    books: list[RulebookEntry] | None = Field(default=None, max_length=40)

    @model_validator(mode='after')
    def validate_library(self):
        if any(not f.strip() for f in self.folders) or len(set(self.folders))!=len(self.folders):
            raise ValueError('폴더 이름은 비어 있거나 중복될 수 없습니다.')
        for folder in self.folders:
            parts = folder.split('/')
            if len(parts)>3 or any(not part.strip() or part!=part.strip() or len(part)>80 or part in ('.','..') or '\\' in part for part in parts):
                raise ValueError('폴더는 이름당 80자, 최대 3단계까지 허용합니다.')
            if len(parts)>1 and '/'.join(parts[:-1]) not in self.folders:
                raise ValueError('상위 폴더를 찾을 수 없습니다.')
        if self.books is not None:
            if len({b.id for b in self.books})!=len(self.books):
                raise ValueError('룰북 ID가 중복되었습니다.')
            if any(b.folder and b.folder not in self.folders for b in self.books):
                raise ValueError('룰북 폴더를 찾을 수 없습니다.')
        return self


class UserQuestion(StrictModel):
    question: str = Field(min_length=1, max_length=2000, pattern=r'\S')
    choices: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode='after')
    def valid_choices(self):
        if any(not value.strip() or len(value)>200 for value in self.choices):
            raise ValueError('선택지는 1~200자로 입력하세요.')
        return self


class QuestionReply(StrictModel):
    answer: str = Field(min_length=1, max_length=4000, pattern=r'\S')
    request_id: str = Field(min_length=1, max_length=128, pattern=r'^[a-zA-Z0-9_-]+$')


class IdeConfig(StrictModel):
    path: str = Field(max_length=4096)


class ProjectIde(StrictModel):
    ide: str


class IdeOpen(StrictModel):
    path: str = Field(min_length=1, max_length=4096)
    line: int | None = Field(default=None, ge=1, strict=True)
    column: int | None = Field(default=None, ge=1, strict=True)
