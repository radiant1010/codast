"""Explicit agent selection; these commands never invoke a shell."""
from app.llm.providers import PROVIDERS

COMMANDS = {'/' + name: provider.id for provider in PROVIDERS.values() for name in (provider.id, *provider.aliases)}


def parse_command(text):
    stripped = text.strip()
    if not stripped.startswith('/'):
        return None, text
    # Accept newlines and tabs between command and prompt as well.
    parts = stripped.split(maxsplit=1)
    command = parts[0]
    if command not in COMMANDS:
        raise ValueError('지원하는 명령은 ' + ', '.join(name + ' 요청' for name in COMMANDS) + '입니다.')
    if len(parts) < 2 or not parts[1].strip():
        raise ValueError(f'{command} 뒤에 처리할 요청을 입력하세요.')
    return COMMANDS[command], parts[1].strip()
