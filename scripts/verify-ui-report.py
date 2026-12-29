import json
from pathlib import Path
import sys

report = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
other = ('failures', 'errors', 'skipped', 'expected_failures', 'unexpected_successes')
if not all(type(report[key]) is int and report[key] >= 0 for key in ('total', *other)):
    raise SystemExit('Invalid UI test counts')
if report['total'] <= 0 or any(report[key] for key in other):
    raise SystemExit(f'UI test gate failed: {report}')
print(f'UI tests executed and passed: {report["total"]}')
