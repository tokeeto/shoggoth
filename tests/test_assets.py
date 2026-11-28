"""
Checks the installed asset pack against the current code: every defaults
file must parse, every value must have the shape the code expects, and every
key must be one the code actually knows.

The asset pack lives in its own repository and reaches users without an app
release, so this is the place where "the assets and the code still agree" is
decided. Problems that already exist in the pack are listed in
known_asset_issues.json; anything not on that list fails, and so does an
entry that no longer applies (so the list can only shrink).
"""
import json
from pathlib import Path

import pytest

from shoggoth.files import defaults_dir
from shoggoth.schema import validate_defaults

import sample_project

pytestmark = pytest.mark.assets

KNOWN_ISSUES_FILE = Path(__file__).parent / 'known_asset_issues.json'


def current_issues():
    issues = []
    for path in sorted(defaults_dir.rglob('*.json')):
        name = path.relative_to(defaults_dir).with_suffix('').as_posix()
        if name in sample_project.NOT_CARD_TYPES:
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except ValueError as e:
            issues.append(f'{name}: not valid JSON ({e.msg})')
            continue
        inherited, parent = set(), data.get('parent')
        while parent:
            parent_path = defaults_dir / f'{parent}.json'
            if not parent_path.exists():
                issues.append(f'{name}: parent {parent!r} does not exist')
                break
            parent_data = json.loads(parent_path.read_text(encoding='utf-8'))
            inherited |= set(parent_data)
            for variant in parent_data.get('variants') or []:
                inherited |= set(variant.get('set') or {})
            parent = parent_data.get('parent')
        issues += [f'{problem.where}: {problem.message}'
                   for problem in validate_defaults(data, name, inherited_keys=inherited)]
    return sorted(set(issues))


def test_defaults_match_the_schema(request):
    issues = current_issues()
    if request.config.getoption('--snapshot-update'):
        KNOWN_ISSUES_FILE.write_text(json.dumps(issues, indent=2) + '\n', encoding='utf-8')
    known = json.loads(KNOWN_ISSUES_FILE.read_text(encoding='utf-8')) if KNOWN_ISSUES_FILE.exists() else []
    new = [issue for issue in issues if issue not in known]
    fixed = [issue for issue in known if issue not in issues]
    assert not new, (
        'The asset pack has problems the code does not expect. Fix the defaults file, '
        'or declare the key in shoggoth/schema/models.py:\n  ' + '\n  '.join(new))
    assert not fixed, (
        'These known asset issues are gone -- remove them from known_asset_issues.json '
        '(pytest --snapshot-update does it):\n  ' + '\n  '.join(fixed))
