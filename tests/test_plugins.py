import asyncio
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

from app.llm.plugins import Plugins, matches_repository, metadata, normalize
from app.main import create_app


@pytest.fixture
def plugins(tmp_path, monkeypatch):
    calls = []
    rows = [{'id': 'sample@catalog', 'version': '1.0', 'scope': 'user',
             'enabled': True, 'installPath': str(tmp_path/'package')}]
    package = tmp_path/'package'
    (package/'.claude-plugin').mkdir(parents=True)
    (package/'.claude-plugin/plugin.json').write_text(json.dumps({'description': 'Sample tools', 'secret': 'private'}))
    (package/'skills/review').mkdir(parents=True)
    (package/'skills/review/SKILL.md').write_text('instructions are not executed')
    (package/'.mcp.json').write_text(json.dumps({'mcpServers': {'sample-server': {'env': {'TOKEN': 'private'}}}}))
    async def run(self, argv, cwd, **kwargs):
        calls.append((argv, str(cwd)))
        if argv[1:] == ['plugin', 'list', '--json']:
            return 0, json.dumps(rows), ''
        if '--help' in argv:
            return 0, 'Usage: plugin\n--scope --json --keep-data', ''
        if argv[2] == 'disable':
            rows[0]['enabled'] = False
        elif argv[2] == 'enable':
            rows[0]['enabled'] = True
        elif argv[2] == 'uninstall':
            rows.clear()
        elif argv[2] == 'update':
            rows[0]['version'] = '1.1'
        return 0, '{}', ''
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    monkeypatch.setattr('app.llm.cli.executable', lambda *args: sys.executable)
    app = create_app(tmp_path/'workspaces')
    with TestClient(app) as client:
        client.post('/api/projects', json={'name': 'demo'})
        yield client, rows, calls, app, package


BASE = '/api/projects/demo/plugins/claude'


def test_plugin_list_uses_project_context_and_exposes_only_metadata(plugins):
    client, rows, calls, app, package = plugins
    response = client.get(BASE)
    assert response.status_code == 200
    item = response.json()['plugins'][0]
    assert item['id'] == 'sample@catalog' and item['scope'] == 'user'
    assert item['enabled'] is True and item['description'] == 'Sample tools'
    assert item['components']['skills'] == ['review']
    assert item['components']['mcp'] == ['sample-server']
    assert 'private' not in response.text and str(package) not in response.text
    assert calls[0][1] == str(app.state.harness.projects.select('demo'))


@pytest.mark.parametrize('action', ['disable', 'enable', 'update', 'remove'])
def test_plugin_mutation_uses_exact_scope_and_rechecks_native_state(plugins, action):
    client, rows, calls, app, package = plugins
    rows[0]['enabled'] = action != 'enable'
    item = client.get(BASE).json()['plugins'][0]
    response = client.post(BASE, json={'id': item['id'], 'scope': item['scope'], 'revision': item['revision'], 'action': action})
    assert response.status_code == 200
    result = response.json()
    expected = 'uninstall' if action == 'remove' else action
    command = next(args for args, _ in calls if args[2] == expected and '--help' not in args)
    assert command[3:7] == ['sample@catalog', '--scope', 'user', '--json']
    if action == 'remove':
        assert '--keep-data' in command and result['plugins'] == []
    elif action == 'update':
        assert '-y' not in command and result['plugins'][0]['version'] == '1.1'
    else:
        assert result['plugins'][0]['enabled'] is (action == 'enable')
    assert calls[-1][0][1:] == ['plugin', 'list', '--json']


def test_stale_or_unknown_plugin_cannot_change_settings(plugins):
    client, rows, calls, *_ = plugins
    item = client.get(BASE).json()['plugins'][0]
    rows[0]['version'] = '2.0'
    body = {'id': item['id'], 'scope': 'user', 'revision': item['revision'], 'action': 'disable'}
    assert client.post(BASE, json=body).status_code == 409
    body['id'] = '--all'
    assert client.post(BASE, json=body).status_code == 422
    body['id'] = 'other@catalog'
    assert client.post(BASE, json=body).status_code == 404
    assert all(args[2] == 'list' for args, _ in calls)


def test_managed_plugin_and_cross_origin_changes_are_rejected(plugins):
    client, rows, calls, *_ = plugins
    rows[0]['scope'] = 'managed'
    item = client.get(BASE).json()['plugins'][0]
    assert not any(item['actions'].values())
    body = {'id': item['id'], 'scope': item['scope'], 'revision': item['revision'], 'action': 'remove'}
    assert client.post(BASE, json=body).status_code == 403
    assert client.post(BASE, json=body, headers={'Origin': 'https://other.example'}).status_code == 403
    assert all(args[2] == 'list' for args, _ in calls)


def test_codex_list_and_remove_do_not_fake_toggle_support(plugins, monkeypatch):
    client, _, calls, *_ = plugins
    rows = [{'pluginId': 'sample@catalog', 'name': 'sample', 'marketplaceName': 'catalog',
             'version': '1.0', 'installed': True, 'enabled': True, 'installPolicy': 'AVAILABLE'}]
    async def run(self, argv, cwd, **kwargs):
        calls.append((argv, str(cwd)))
        if '--help' in argv:
            return 0, '--json', ''
        if argv[2] == 'remove':
            rows.clear()
        return 0, json.dumps({'installed': rows, 'available': []}), ''
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    endpoint = BASE.replace('claude', 'codex')
    item = client.get(endpoint).json()['plugins'][0]
    assert item['actions'] == {'enable': False, 'disable': False, 'update': False, 'remove': True}
    body = {'id': item['id'], 'scope': item['scope'], 'revision': item['revision'], 'action': 'disable'}
    assert client.post(endpoint, json=body).status_code == 403
    body['action'] = 'remove'
    assert client.post(endpoint, json=body).json()['plugins'] == []
    assert any(args[1:] == ['plugin', 'remove', 'sample@catalog', '--json'] for args, _ in calls)


@pytest.mark.parametrize('code,output', [(1, 'private token'), (0, '{}'), (0, 'not json')])
def test_failed_inventory_is_not_shown_as_an_empty_installation(plugins, monkeypatch, code, output):
    client, *_ = plugins
    async def run(*args, **kwargs):
        return code, output, 'private credentials'
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    response = client.get(BASE)
    assert response.status_code == 400
    assert 'private' not in response.text


def test_success_exit_without_changed_state_is_not_claimed_as_success(plugins, monkeypatch):
    client, rows, *_ = plugins
    async def run(self, argv, cwd, **kwargs):
        return (0, '--scope --json', '') if '--help' in argv else (0, json.dumps(rows), '')
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    item = client.get(BASE).json()['plugins'][0]
    response = client.post(BASE, json={'id': item['id'], 'scope': 'user', 'revision': item['revision'], 'action': 'disable'})
    assert response.status_code == 409


# Marketplace sources ----------------------------------------------------------

REPO = 'owner/tools'
SPEC = {'id': 'sample@catalog', 'repo': REPO}


@pytest.mark.parametrize('source,same', [
    ('owner/tools', True), ('Owner/Tools', True), ('https://github.com/owner/tools', True), ('https://github.com/owner/tools.git/', True),
    ('git@github.com:owner/tools.git', True), ('ssh://git@github.com:22/owner/tools', True),
    (None, False), ('owner/other', False), ('http://github.com/owner/tools', False), ('https://github.com.example/owner/tools', False),
    ('https://user@github.com/owner/tools', False), ('https://github.com:8443/owner/tools', False), ('https://github.com:port/owner/tools', False),
    ('https://github.com/owner/tools?ref=x', False), ('https://github.com/owner/tools#x', False), ('ssh://root@github.com/owner/tools', False)])
def test_only_the_same_github_repository_is_accepted_as_a_source(source, same):
    assert matches_repository(source, REPO) is same


class Cli:
    """A native plugin CLI: answers by the words after `plugin`, or by the whole command for git."""

    def __init__(self, monkeypatch, client='claude', markets=(), origin=None, help_text='--json --scope'):
        self.calls, self.client, self.markets, self.origin, self.help_text = [], client, list(markets), origin, help_text
        monkeypatch.setattr('app.llm.cli.ProcessRunner.run', self.run)
        monkeypatch.setattr('app.llm.plugins.shutil.which', lambda name: 'git.exe')

    async def run(self, argv, cwd, **kwargs):
        self.calls.append(argv[1:])
        if argv[0] == 'git.exe':
            if isinstance(self.origin, Exception): raise self.origin
            return (0, self.origin+'\n', '') if self.origin else (1, '', '')
        if '--help' in argv: return 0, self.help_text, ''
        if argv[2:5] == ['marketplace', 'list', '--json']:
            return 0, json.dumps({'marketplaces': self.markets} if self.client == 'codex' else self.markets), ''
        if argv[2:4] == ['marketplace', 'add']: self.markets.append({'name': 'catalog', 'source': 'github', 'repo': REPO})
        return 0, '{}', ''

    def install(self, tmp_path, specification=SPEC):
        asyncio.run(Plugins().install('cli.exe', self.client, tmp_path, specification))
        return self.calls[-1]


@pytest.mark.parametrize('market', [
    {'source': 'github', 'repo': REPO}, {'source': 'git', 'url': f'https://github.com/{REPO}.git'},
    {'marketplaceSource': {'sourceType': 'git', 'source': f'https://github.com/{REPO}'}}, {'root': 'C:/market'}])
def test_install_uses_a_known_marketplace_after_checking_its_source(tmp_path, monkeypatch, market):
    fake = Cli(monkeypatch, markets=[{'name': 'catalog', **market}], origin=f'git@github.com:{REPO}.git')
    assert fake.install(tmp_path) == ['plugin', 'install', 'sample@catalog', '--scope', 'user', '--json']
    assert not any(call[1:3] == ['marketplace', 'add'] for call in fake.calls)


@pytest.mark.parametrize('client,flags,last', [
    ('claude', ['--scope', 'user'], ['plugin', 'install', 'sample@catalog', '--scope', 'user', '--json']),
    ('codex', ['--json'], ['plugin', 'add', 'sample@catalog', '--json'])])
def test_install_registers_a_missing_marketplace_once(tmp_path, monkeypatch, client, flags, last):
    fake = Cli(monkeypatch, client)
    assert fake.install(tmp_path) == last
    added = [call for call in fake.calls if call[1:3] == ['marketplace', 'add'] and '--help' not in call]
    assert added == [['plugin', 'marketplace', 'add', f'https://github.com/{REPO}.git', *flags]]


@pytest.mark.parametrize('market,origin', [
    ({'source': 'github', 'repo': 'someone/else'}, None), ({'marketplaceSource': {'sourceType': 'local', 'source': REPO}}, None),
    ({'root': 'C:/market'}, 'https://github.com/someone/else'), ({'root': 'C:/market'}, None), ({'root': 'C:/market'}, OSError()), ({}, None)])
def test_install_stops_when_the_marketplace_source_differs_or_is_unknown(tmp_path, monkeypatch, market, origin):
    fake = Cli(monkeypatch, markets=[{'name': 'catalog', **market}], origin=origin)
    with pytest.raises(ValueError, match='출처'): fake.install(tmp_path)
    assert not any(call[1] == 'install' and '--help' not in call for call in fake.calls)


@pytest.mark.parametrize('specification', [{'id': '--all', 'repo': REPO}, {'id': 'sample@catalog', 'repo': 'https://github.com/owner/tools'}])
def test_install_refuses_malformed_catalog_entries_before_running_anything(tmp_path, monkeypatch, specification):
    fake = Cli(monkeypatch)
    with pytest.raises(ValueError, match='설치 출처'): fake.install(tmp_path, specification)
    assert fake.calls == []


def test_install_needs_cli_support_and_one_matching_marketplace(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match='자동 설치'): Cli(monkeypatch, help_text='--json').install(tmp_path)
    twice = [{'name': 'catalog', 'source': 'github', 'repo': REPO}]*2
    with pytest.raises(ValueError, match='등록 결과'): Cli(monkeypatch, markets=twice).install(tmp_path)
    with pytest.raises(ValueError, match='마켓플레이스 목록'): Cli(monkeypatch, markets=[{'title': 'no name'}]).install(tmp_path)
    fake = Cli(monkeypatch)
    async def without_registration(argv, cwd, **kwargs):
        if argv[2:] == ['marketplace', 'add', '--help']: return 0, 'Usage', ''
        return await Cli.run(fake, argv, cwd, **kwargs)
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', staticmethod(without_registration))
    with pytest.raises(ValueError, match='자동 등록'): fake.install(tmp_path)


# Listing and changing ---------------------------------------------------------

def test_list_skips_other_projects_and_explains_synced_plugins(tmp_path):
    rows = [{'id': 'here@catalog', 'scope': 'project', 'projectPath': str(tmp_path), 'enabled': True},
            {'id': 'there@catalog', 'scope': 'project', 'projectPath': str(tmp_path/'other')}, {'id': 'account@synced', 'scope': 'user', 'enabled': False}]
    here, account = normalize('claude', rows, tmp_path)
    assert here['id'] == 'here@catalog' and all(here['actions'].values())
    assert account['actions'] == {'enable': True, 'disable': True, 'update': False, 'remove': False} and '동기화' in account['reason']
    with pytest.raises(ValueError, match='식별자'): normalize('claude', [{'scope': 'user'}], tmp_path)


def test_metadata_never_reads_outside_the_plugin_folder_or_oversized_files(tmp_path):
    package, outside = tmp_path/'package', tmp_path/'outside'
    for folder in (package/'.claude-plugin', package/'.codex-plugin', outside): folder.mkdir(parents=True)
    (outside/'plugin.json').write_text('{"description": "outside"}')
    (package/'.codex-plugin/plugin.json').write_text(json.dumps({'description': 'x'*140000}))
    (package/'.claude-plugin/plugin.json').write_text('[1]')
    (package/'plugin.json').write_text('{"description": 7}')
    (package/'.mcp.json').write_text('{"mcpServers": [1]}')
    result = metadata(str(package))
    assert result['description'] == '' and result['components']['mcp'] == []
    if os.name == 'nt':
        import _winapi
        (package/'.codex-plugin/plugin.json').unlink(); (package/'.codex-plugin').rmdir()
        _winapi.CreateJunction(str(outside), str(package/'.codex-plugin'))
        assert metadata(str(package))['description'] == ''


def test_change_reports_cli_failures_without_claiming_success(plugins, monkeypatch):
    client, rows, *_ = plugins
    answers = {'help': '--json', 'after': None}
    async def run(self, argv, cwd, **kwargs):
        if '--help' in argv: return 0, answers['help'], ''
        if argv[2] == 'list':
            if answers['after'] and answers.get('changed'): return answers['after']
            return 0, json.dumps(rows), ''
        if answers.get('crash'): raise OSError('private path')
        answers['changed'] = True
        return 0, '{}', ''
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    item = client.get(BASE).json()['plugins'][0]
    body = {'id': item['id'], 'scope': 'user', 'revision': item['revision'], 'action': 'remove'}
    unsupported = client.post(BASE, json=body)
    assert unsupported.status_code == 400 and '지원하지 않습니다' in unsupported.text
    answers.update(help='--json --scope --keep-data', crash=True)
    crashed = client.post(BASE, json=body)
    assert crashed.status_code == 400 and 'private' not in crashed.text
    answers.update(crash=False, after=(0, 'not json', ''))
    unknown = client.post(BASE, json=body)
    assert unknown.status_code == 409 and '새로고침' in unknown.text


def test_update_without_a_newer_version_says_the_version_was_checked(plugins, monkeypatch):
    client, rows, *_ = plugins
    async def run(self, argv, cwd, **kwargs): return 0, '--json --scope' if '--help' in argv else json.dumps(rows), ''
    monkeypatch.setattr('app.llm.cli.ProcessRunner.run', run)
    item = client.get(BASE).json()['plugins'][0]
    response = client.post(BASE, json={'id': item['id'], 'scope': 'user', 'revision': item['revision'], 'action': 'update'})
    assert response.json()['message'].startswith('현재 버전을 확인했습니다.')


def test_antigravity_plugins_read_local_inventory_and_block_mutations(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    user_plugin = home / '.gemini' / 'config' / 'plugins' / 'stitch'
    (user_plugin / 'skills' / 'explore-designs').mkdir(parents=True)
    (user_plugin / 'skills' / 'explore-designs' / 'SKILL.md').write_text('design skill')
    (user_plugin / 'plugin.json').write_text(json.dumps({
        'name': 'stitch', 'displayName': 'Stitch', 'version': '2.1.0',
        'description': 'Design canvas plugin', 'category': 'Design',
    }), encoding='utf-8')
    (user_plugin / 'mcp_config.json').write_text(json.dumps({
        'mcpServers': {'StitchMCP': {'command': 'stitch', 'env': {'API_KEY': 'secret-value'}}},
    }), encoding='utf-8')
    (user_plugin / 'hooks.json').write_text(json.dumps({'hooks': {'PreToolUse': []}}), encoding='utf-8')
    (home / '.gemini' / 'config' / 'plugins' / 'not-a-dir.txt').write_text('ignore')
    (home / '.gemini' / 'config' / 'config.json').write_text(json.dumps({
        'plugins': {'stitch': {'enabled': True, 'installedFrom': 'antigravity-marketplace'}},
    }), encoding='utf-8')

    monkeypatch.setattr('pathlib.Path.home', classmethod(lambda cls: home))
    app = create_app(tmp_path / 'workspaces')
    with TestClient(app) as client:
        client.post('/api/projects', json={'name': 'demo'})
        project_root = app.state.harness.projects.select('demo')
        local_plugin = project_root / '.gemini' / 'plugins' / 'local-helper'
        local_plugin.mkdir(parents=True)
        (local_plugin / 'plugin.json').write_text(json.dumps({'name': 'local-helper', 'category': 'Local'}), encoding='utf-8')

        response = client.get('/api/projects/demo/plugins/antigravity')
        assert response.status_code == 200
        payload = response.json()
        assert payload['client'] == 'antigravity'
        assert 'secret-value' not in response.text
        by_id = {item['id']: item for item in payload['plugins']}
        assert set(by_id) == {'stitch', 'local-helper'}
        stitch = by_id['stitch']
        assert stitch['name'] == 'Stitch' and stitch['version'] == '2.1.0'
        assert stitch['enabled'] is True and stitch['marketplace'] == 'antigravity-marketplace'
        assert stitch['components']['skills'] == ['explore-designs']
        assert stitch['components']['mcp'] == ['StitchMCP']
        assert stitch['components']['hooks'] == ['PreToolUse']
        assert not any(stitch['actions'].values())
        assert by_id['local-helper']['scope'] == 'project' and by_id['local-helper']['marketplace'] == 'Local'

        change = client.post('/api/projects/demo/plugins/antigravity', json={
            'id': 'stitch', 'scope': 'user', 'revision': stitch['revision'], 'action': 'disable',
        })
        assert change.status_code == 403 and 'Antigravity' in change.text


def test_antigravity_plugins_handle_missing_or_corrupt_config(tmp_path, monkeypatch):
    home = tmp_path / 'empty-home'
    (home / '.gemini' / 'config').mkdir(parents=True)
    (home / '.gemini' / 'config' / 'config.json').write_text('{broken', encoding='utf-8')
    monkeypatch.setattr('pathlib.Path.home', classmethod(lambda cls: home))
    app = create_app(tmp_path / 'workspaces')
    with TestClient(app) as client:
        client.post('/api/projects', json={'name': 'demo'})
        response = client.get('/api/projects/demo/plugins/antigravity')
        assert response.status_code == 200
        assert response.json()['plugins'] == []
