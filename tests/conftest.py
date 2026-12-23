"""Shared fixtures for the test suite.

Most tests need no asset pack, network connection or display: the defaults
files a test relies on are written by the test itself (see the `defaults`
fixture), so results don't change when the asset pack does. Those are what the
build on GitHub runs.

Tests marked `assets` run against the SHOGGOTH_ASSET_DIR folder (usually set in
.env), never the installed pack, and skip when it isn't set. Rendering against
the real asset pack is the visual check's job (scripts/visual_check.py).

`uv run python scripts/release_check.py` runs everything with
SHOGGOTH_REQUIRE_ASSETS set (a missing pack fails instead of skipping) and
records that it passed for this exact code; the build checks that record.
"""
import copy
import difflib
import json
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

# before anything imports shoggoth: undeclared field access must raise
os.environ['SHOGGOTH_STRICT_SCHEMA'] = '1'

# Never open windows, even if a test imports Qt modules.
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

# Both before anything imports shoggoth.files, which reads the variable once.
load_dotenv(Path(__file__).parent.parent / '.env')
if not os.environ.get('SHOGGOTH_ASSET_DIR'):
    # A folder that doesn't exist, so the installed pack is never picked up.
    os.environ['SHOGGOTH_ASSET_DIR'] = str(Path(__file__).parent / 'no_asset_pack')

import shoggoth.card  # noqa: E402
from shoggoth.project import Project  # noqa: E402


def card_data(card_id, name='Card', front=None, back=None, **extra):
    """A minimal stored card."""
    return {
        'id': card_id,
        'name': name,
        'front': front if front is not None else {'type': 'asset'},
        'back': back if back is not None else {'type': 'player'},
        **extra,
    }


def without_numbers(data):
    """A copy of a stored project without the card numbers, which every save
    brings up to date (see test_numbering.py)."""
    data = copy.deepcopy(data)
    for card in data['cards']:
        card.pop('project_number', None)
        card.pop('encounter_number', None)
    for encounter_set in data['encounter_sets']:
        encounter_set.pop('card_amount', None)
    return data


def project_data(cards=(), encounter_sets=(), **extra):
    """A minimal stored project, in the current format."""
    from shoggoth.version_upgrades import CURRENT_VERSION
    return {
        'name': 'Test Project',
        'id': 'project-id',
        'version': CURRENT_VERSION,
        'cards': list(cards),
        'encounter_sets': list(encounter_sets),
        **extra,
    }


@pytest.fixture
def write_project(tmp_path):
    """write_project(data, name='project.shoggoth') -> path of the written file."""
    def write(data, name='project.shoggoth'):
        path = tmp_path / name
        path.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding='utf-8')
        return path
    return write


@pytest.fixture
def load_project(write_project):
    """load_project(data) -> Project loaded from a freshly written file."""
    def load(data, name='project.shoggoth'):
        return Project.load(write_project(data, name))
    return load


@pytest.fixture
def defaults(tmp_path, monkeypatch):
    """defaults(name, content): writes a defaults file that faces of type
    `name` resolve against, instead of the asset pack's."""
    folder = tmp_path / 'defaults'
    folder.mkdir()
    monkeypatch.setattr(shoggoth.card, 'defaults_dir', folder)

    def write(name, content):
        (folder / f'{name}.json').write_text(json.dumps(content), encoding='utf-8')
    return write


def pytest_configure(config):
    config.addinivalue_line('markers', 'assets: needs the asset pack in SHOGGOTH_ASSET_DIR (fonts, templates, ...)')


def pytest_collection_modifyitems(config, items):
    """Tests marked `assets` skip without an asset pack in SHOGGOTH_ASSET_DIR
    (as in CI) -- unless SHOGGOTH_REQUIRE_ASSETS is set (the release scripts
    set it), which turns that skip into a failure."""
    from shoggoth.files import font_dir
    if font_dir.is_dir() and any(font_dir.iterdir()):
        return
    if os.environ.get('SHOGGOTH_REQUIRE_ASSETS'):
        raise pytest.UsageError(f'SHOGGOTH_REQUIRE_ASSETS is set, but there is no asset pack at {font_dir.parent}: set SHOGGOTH_ASSET_DIR in .env')
    skip = pytest.mark.skip(reason='no asset pack in SHOGGOTH_ASSET_DIR')
    for item in items:
        if 'assets' in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_leaked_listeners():
    """Project change listeners are class-level: keep tests from leaking them."""
    listeners = list(Project._change_listeners)
    yield
    Project._change_listeners[:] = listeners


SNAPSHOT_DIR = Path(__file__).parent / 'snapshots'


def pytest_addoption(parser):
    parser.addoption('--snapshot-update', action='store_true',
                     help='Accept the current output as the new snapshots.')
    parser.addoption('--release', action='store_true',
                     help='Release check: a skipped test counts as a failure.')


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if item.config.getoption('--release') and report.skipped and not hasattr(report, 'wasxfail'):
        report.outcome = 'failed'
        report.longrepr = f'skipped during a release check: {report.longrepr}'


@pytest.fixture(autouse=True)
def no_undeclared_fields():
    """ Fails a test during which code touched a card/face key the schema
        doesn't declare -- even if something caught the error on the way.
    """
    from shoggoth.schema import strict
    strict.violations.clear()
    yield
    found, strict.violations[:] = sorted(set(strict.violations)), []
    assert not found, (
        'Code used keys that shoggoth/schema/models.py does not declare '
        f'(declare them there, or fix the name): {found}')


@pytest.fixture
def snapshot(request):
    """ snapshot(name, data): compares JSON-serialisable *data* to the stored
        tests/snapshots/<name>.json. A difference fails the test until it is
        accepted with `pytest --snapshot-update` -- review the diff in git.
    """
    update = request.config.getoption('--snapshot-update')

    def check(name, data):
        path = SNAPSHOT_DIR / f'{name}.json'
        text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + '\n'
        if update:
            path.write_text(text, encoding='utf-8')
            return
        if not path.exists():
            pytest.fail(f'no snapshot {path.name} yet -- run pytest --snapshot-update and review it')
        expected = path.read_text(encoding='utf-8')
        if expected != text:
            diff = ''.join(difflib.unified_diff(
                expected.splitlines(True), text.splitlines(True), 'accepted', 'now', n=2))
            if len(diff) > 6000:
                diff = diff[:6000] + '\n... (diff truncated)'
            pytest.fail(
                f'{path.name} changed. If this is intended, run pytest --snapshot-update '
                f'and commit the result.\n{diff}', pytrace=False)

    return check
