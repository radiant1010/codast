from fastapi import APIRouter, Request

router = APIRouter(prefix='/api/toolchain')


@router.get('')
async def listing(request: Request):
    storage = request.app.state.harness.storage
    return await request.app.state.tool_catalog.read({client: storage.client_path(client) for client in ('codex', 'claude')})
