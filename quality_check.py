"""Run local tests, coverage and SonarQube by hand when a full check is wanted.

uv run --locked --env-file .env.sonar python quality_check.py
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
from urllib.request import Request, urlopen

from scan_sonar import run_scanner, source_snapshot


def check_server():
    if not os.environ.get('SONAR_TOKEN'):
        raise RuntimeError('Set SONAR_TOKEN in the ignored .env.sonar file.')
    for executable in ('uv', 'node', 'pysonar'):
        if not shutil.which(executable):
            raise RuntimeError(f'{executable} is not installed or not on PATH.')
    host = os.environ.get('SONAR_HOST_URL', 'http://localhost:9000').rstrip('/')
    try:
        request = Request(f'{host}/api/authentication/validate', headers={
            'Authorization': f'Bearer {os.environ["SONAR_TOKEN"]}',
        })
        with urlopen(request, timeout=10) as response:
            valid = json.load(response).get('valid')
    except OSError as error:
        raise RuntimeError('Cannot reach SonarQube. Start the local Docker server and retry.') from error
    if not valid:
        raise RuntimeError('SonarQube rejected SONAR_TOKEN. Update the local token and retry.')


def verify(project: Path) -> int:
    with source_snapshot(project) as sources:
        config = tomllib.loads((sources / 'pyproject.toml').read_text(encoding='utf-8'))
        coverage = config.get('tool', {}).get('coverage', {})
        if not coverage.get('run', {}).get('source') or 'fail_under' not in coverage.get('report', {}):
            raise RuntimeError('pyproject.toml has no coverage configuration.')
        check_server()
        report = project / '.local/sonar/coverage.xml'
        with source_snapshot(sources) as tests:
            environment = os.environ.copy()
            environment.pop('SONAR_TOKEN', None)
            environment.pop('PYTEST_ADDOPTS', None)
            environment.pop('VIRTUAL_ENV', None)
            environment['UV_PROJECT_ENVIRONMENT'] = str(tests / '.venv')
            environment['PYTHONUTF8'] = '1'
            environment['UV_PYTHON'] = sys.executable
            result = subprocess.run(['uv', 'sync', '--locked'], cwd=tests, env=environment)
            if result.returncode:
                return result.returncode
            result = subprocess.run([
                'uv', 'run', '--locked', '--no-sync', 'python', '-m', 'pytest', '-q', '-ra',
                '--cov', '--cov-config=pyproject.toml', '--cov-report=term:skip-covered',
                '--cov-fail-under=0',
            ], cwd=tests, env=environment)
            if result.returncode:
                return result.returncode
            node_tests = sorted((tests / 'tests').glob('test_*.cjs'))
            result = subprocess.run(['node', '--test', *map(str, node_tests)], cwd=tests, env=environment)
            if result.returncode:
                return result.returncode
            # coverage.py applies configured precision; pytest-cov's summary compares raw floats.
            result = subprocess.run([
                'uv', 'run', '--locked', '--no-sync', 'python', '-m', 'coverage',
                'xml', '--rcfile=pyproject.toml',
            ], cwd=tests, env=environment)
            if result.returncode:
                return result.returncode
            generated = tests / '.local/sonar/coverage.xml'
            if not generated.is_file():
                raise RuntimeError('Tests did not generate a coverage report.')
            report.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(generated, report)
        return run_scanner(sources, project / '.scannerwork', [
            '--sonar-qualitygate-wait', '--sonar-qualitygate-timeout=300',
        ], coverage=report)


def main():
    try:
        return verify(Path(__file__).resolve().parent)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f'Quality check failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
