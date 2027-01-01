"""Show whether optional tools are installed in each client. CODAST itself installs and connects none of them."""
import json
from pathlib import Path

from app.llm import cli

ROOT = Path(__file__).resolve().parents[2]
CATALOG = json.loads((ROOT / 'app/defaults/tool-catalog.json').read_text(encoding='utf-8'))


def installed(tool, client, rows):
    available = {row['id']: row for row in rows if row['scope'] in ('user', 'cli', 'managed')}
    groups = tool['clients'][client]['reuse']
    found = max(([available[key] for key in group if key in available] for group in groups), key=len)
    complete = any(all(key in available for key in group) for group in groups)
    state = ('disabled' if any(row['enabled'] is False for row in found) else 'installed') if complete else 'partial' if found else 'missing'
    return {'state': state, 'versions': [row['version'] for row in found], 'ids': [row['id'] for row in found]}


class ToolCatalog:
    def __init__(self, plugins):
        self.plugins = plugins

    async def read(self, paths):
        clients, inventories = {}, {}
        for client in ('codex', 'claude'):
            observed = await cli.probe(client, paths.get(client, ''))
            clients[client] = {key: observed[key] for key in ('state', 'auth') if key in observed}
            try:
                inventories[client] = (await self.plugins.read(client, paths.get(client, ''), ROOT))['plugins']
            except (OSError, ValueError):
                inventories[client] = None
        tools = []
        for item in CATALOG['tools']:
            row = {key: item[key] for key in ('id', 'name', 'description', 'url')}
            row['clients'] = {}
            for client, inventory in inventories.items():
                status = {'state': 'unknown'} if inventory is None else installed(item, client, inventory)
                status['connection'] = 'not_verified' if item.get('account') else 'not_required'
                status['guide'] = item['clients'][client]['guide']
                row['clients'][client] = status
            tools.append(row)
        return {'clients': clients, 'tools': tools}
