"""Read-only Antigravity model discovery via `agy models`."""
import os
import subprocess

EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')


def parse_models(stdout):
    models = []
    seen = set()
    for raw in (stdout or '').splitlines():
        line = raw.strip('\r\n')
        if not line.strip() or '\t' not in line:
            continue
        model_id, display = (part.strip() for part in line.split('\t', 1))
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        models.append({
            'model': model_id,
            'displayName': display or model_id,
            'available': True,
            'supportedReasoningEfforts': [{'reasoningEffort': effort} for effort in EFFORTS],
        })
    return models


def antigravity_options(path):
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    try:
        result = subprocess.run([path, 'models'], capture_output=True, encoding='utf-8',
                                errors='replace', timeout=10, **flags)
    except (OSError, subprocess.TimeoutExpired):
        return {'state': 'unavailable', 'models': []}
    if result.returncode != 0:
        err = (result.stderr or '').lower()
        if 'auth' in err or 'login' in err:
            return {'state': 'unavailable', 'plan_type': 'unauthenticated', 'models': []}
        return {'state': 'unavailable', 'models': []}
    models = parse_models(result.stdout)
    return {'state': 'available' if models else 'unavailable', 'models': models}
