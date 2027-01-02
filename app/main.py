from contextlib import asynccontextmanager
from pathlib import Path
import logging
import os
import re
import threading
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware
from app.api.routes import router
from app.core.materials import SensitiveText
from app.core.orchestrator import Orchestrator
from app.core.project_manager import ProjectManager
from app.core.policy_engine import PolicyEngine
from app.tools.filesystem import FileSystemTool
from app.llm.mock import MockAgentAdapter
from app.core.storage import Storage
from app.core.folder_picker import FolderPicker
from app.llm.codex_status import CodexStatus
from app.llm.claude_status import ClaudeStatus
from app.llm.session_metrics import SessionMetrics
from app.core.environment import EnvironmentStatus
from app.core.onboarding import Onboarding

BASE = Path(__file__).resolve().parent
POLLING_PATH = re.compile(r'/api/(session-overview|notifications|clients(/(codex|claude)/status)?'
                          r'|projects/[^/]+/(environment|work-items(/[^/]+)?|workflows/[^/]+))')


class QuietPolling(logging.Filter):
    """Hide successful screen-refresh polls so failures stay visible in the access log."""

    def filter(self, record):
        if not (isinstance(record.args, tuple) and len(record.args) == 5):
            return True
        _, method, path, _, status = record.args
        return not (method == 'GET' and status in (200, 304) and POLLING_PATH.fullmatch(str(path).split('?')[0]))


QUIET_POLLING = QuietPolling()


def create_app(workspace_root: Path | None = None, agent=None, db_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        yield
        await app.state.client_login.close()
        await app.state.harness.shutdown()
        app.state.session_metrics.close()
        app.state.session_search.close()

    app = FastAPI(title="AI Coding Harness", lifespan=lifespan)
    logging.getLogger('uvicorn.access').addFilter(QUIET_POLLING)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    projects = ProjectManager(workspace_root or Path(os.getenv("HARNESS_WORKSPACES", str(BASE.parent / "workspaces"))))
    # Hidden metadata is excluded from workspace selection and file access.
    storage = Storage(db_path or Path(os.getenv("HARNESS_DB", str(projects.root / ".harness" / "harness.sqlite3"))))
    app.state.harness = Orchestrator(projects, PolicyEngine(), FileSystemTool(), agent or MockAgentAdapter(), storage)
    app.state.folder_picker = FolderPicker()
    app.state.codex_status = CodexStatus()
    app.state.claude_status = ClaudeStatus()
    from app.core.client_login import ClientLogin
    app.state.options_cache = {}
    app.state.options_locks = {client: threading.Lock() for client in ('claude', 'antigravity')}
    app.state.client_login = ClientLogin({'codex': app.state.codex_status, 'claude': app.state.claude_status})
    app.state.session_metrics = SessionMetrics()
    from app.core.session_search import SessionSearch
    app.state.session_search = SessionSearch(storage)
    app.state.environment_status = EnvironmentStatus()
    from app.llm.plugins import Plugins
    app.state.plugins = Plugins()
    from app.core.tool_catalog import ToolCatalog
    app.state.tool_catalog = ToolCatalog(app.state.plugins)
    app.state.onboarding = Onboarding(app.state.harness)
    from app.core.document_vault import DocumentVault
    app.state.document_vault = DocumentVault(projects)
    from app.core.workflows import Workflows
    app.state.workflows = Workflows(app.state.document_vault, app.state.harness)
    from app.core.work_items import WorkItems
    app.state.work_items = WorkItems(app.state.harness)
    from app.core.code_view import CodeView
    app.state.code_view = CodeView(app.state.harness)

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method in {"POST", "PUT", "DELETE", "PATCH"} and origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "다른 Origin의 변경 요청은 허용하지 않습니다."}, status_code=403)
        return await call_next(request)

    async def error(request, exc):
        status = 403 if isinstance(exc, PermissionError) else 409 if isinstance(exc, FileExistsError) else 404 if isinstance(exc, FileNotFoundError) else 400
        held = {"sensitive": exc.report} if isinstance(exc, SensitiveText) else {}
        return JSONResponse({"detail": str(exc), **held}, status_code=status)

    for exception in (PermissionError, FileExistsError, FileNotFoundError, ValueError, IsADirectoryError, NotADirectoryError):
        app.add_exception_handler(exception, error)
    app.include_router(router)
    from app.api.plugins import router as plugins_router
    app.include_router(plugins_router)
    from app.api.toolchain import router as toolchain_router
    app.include_router(toolchain_router)
    from app.api.materials import router as materials_router
    app.include_router(materials_router)
    from app.api.document_vault import router as document_vault_router
    app.include_router(document_vault_router)
    from app.api.workflows import router as workflows_router
    app.include_router(workflows_router)
    from app.api.work_items import router as work_items_router
    app.include_router(work_items_router)
    from app.api.session_search import router as session_search_router
    app.include_router(session_search_router)
    app.mount("/static", StaticFiles(directory=BASE / "web/static"), name="static")
    templates = Jinja2Templates(directory=BASE / "web/templates")

    @app.get("/")
    def index(request: Request):
        return templates.TemplateResponse(request=request, name="index.html", context={})

    @app.get("/health")
    def health():
        return {"status": "ok", "adapter": type(app.state.harness.agent).__name__}

    return app
