import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.llm.cli import CliAdapter
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    calls = []
    rows = {'codex': [], 'claude': []}

    async def run(self, argv, cwd, **kwargs):
        client, *args = argv
        calls.append((client, args))
        if rows[client] is None:
            return 1, '', 'private failure detail'
        return 0, json.dumps({'installed': rows[client]} if client == 'codex' else rows[client]), ''

    async def probe(client, configured=''):
        return {'client': client, 'state': 'installed', 'auth': 'check_required', 'path': client}

    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    monkeypatch.setattr('app.llm.cli.executable', lambda client, configured='': client)
    monkeypatch.setattr('app.llm.cli.probe', probe)
    with TestClient(create_app(tmp_path/'workspaces')) as client:
        yield client, rows, calls


def states(client, name):
    tool = next(tool for tool in client.get('/api/toolchain').json()['tools'] if tool['id'] == name)
    return {key: value['state'] for key, value in tool['clients'].items()}


def test_opening_the_list_only_reads_what_the_user_installed(catalog):
    client, rows, calls = catalog
    rows['codex'] = [{'pluginId': 'github@openai-curated-remote', 'enabled': True}]
    response = client.get('/api/toolchain')
    assert response.status_code == 200
    report = response.json()
    assert [tool['id'] for tool in report['tools']] == ['github', 'notion', 'documents']
    assert report['clients']['codex'] == {'state': 'installed', 'auth': 'check_required'}
    github = report['tools'][0]['clients']['codex']
    assert github['state'] == 'installed' and github['connection'] == 'not_verified' and '/plugins' in github['guide']
    assert report['tools'][2]['clients']['codex']['connection'] == 'not_required'
    assert all(args == ['plugin', 'list', '--json'] for _, args in calls)


def test_disabled_partial_and_unreadable_installs_are_told_apart(catalog):
    client, rows, _ = catalog
    rows['codex'] = [{'pluginId': 'notion@openai-curated-remote', 'enabled': False}, {'pluginId': 'pdf@openai-primary-runtime', 'enabled': True}]
    rows['claude'] = None
    assert states(client, 'notion') == {'codex': 'disabled', 'claude': 'unknown'}
    assert states(client, 'documents')['codex'] == 'partial' and states(client, 'github')['codex'] == 'missing'
    assert 'private' not in client.get('/api/toolchain').text


def test_there_is_no_endpoint_that_installs_tools(catalog):
    client, _, calls = catalog
    assert client.post('/api/toolchain/install', json={}).status_code in (404, 405)
    assert calls == []


@pytest.mark.parametrize('client', ['claude', 'codex'])
@pytest.mark.parametrize('session', [None, 'saved-session'])
def test_a_run_gets_no_extra_servers_tools_or_instructions(tmp_path, client, session):
    observed = []

    class ClientRunner:
        async def run(self, argv, cwd, prompt='', **kwargs):
            observed.append((argv, prompt))
            if client == 'claude':
                return 0, json.dumps({'type': 'result', 'result': 'done'}), ''
            return 0, '\n'.join(json.dumps(event) for event in [
                {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'done'}}, {'type': 'turn.completed'}]), ''

    result = asyncio.run(CliAdapter(client, client+'.exe', ClientRunner()).execute('{}', str(tmp_path), 'read-only', session))
    assert result.output == 'done'
    argv, prompt = observed[0]
    assert not any(word in arg for arg in argv for word in ('mcp', '--allowedTools', 'bypass'))
    assert '공통 개발 도구' not in prompt
    assert (argv[argv.index('--permission-mode')+1] == 'plan') if client == 'claude' else ('sandbox_mode="read-only"' in argv)
    assert (session in argv) is bool(session)


def test_nothing_shipped_depends_on_a_third_party_tool():
    # Users choose and install their own tools, so no license of theirs reaches CODAST (one of them is GPL).
    texts = {'.py', '.js', '.css', '.html', '.json', '.yml', '.md'}
    files = [path for path in (ROOT/'app').rglob('*') if path.suffix in texts] + [ROOT/name for name in ('codast.ps1', 'codast.sh', 'README.md')]
    words = ('serena', 'ponytail', 'superpowers', 'context7')
    assert [(path.name, word) for path in files for word in words if word in path.read_text(encoding='utf-8').lower()] == []
