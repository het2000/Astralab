import json
from pathlib import Path
import re

apps = []
for app in sorted(Path('apps').iterdir()):
    if not app.is_dir():
        continue
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', app.name):
        raise SystemExit(f'Invalid app folder: {app.name}')
    for name in ('AndroidManifest.xml', 'ui-test.py'):
        if not (app / name).is_file():
            raise SystemExit(f'Missing {app / name}')
    if not any((app / 'src').rglob('*.java')):
        raise SystemExit(f'No Java sources in {app / "src"}')
    apps.append(app.name)
if not apps:
    raise SystemExit('No applications found')
print('matrix=' + json.dumps(apps))
