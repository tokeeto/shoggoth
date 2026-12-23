"""
Project format versions: that old files are upgraded on load, that nothing is
written until the user saves, that a file from a newer Shoggoth is never
overwritten -- and that nobody can change a stored shape without deciding
whether old files need converting.
"""
import hashlib
import json
import re
from pathlib import Path

import pytest

from shoggoth import version_upgrades
from shoggoth.modification import ModificationProject
from shoggoth.project import Project
from shoggoth.schema import models

HERE = Path(__file__).parent
FINGERPRINT_FILE = HERE / 'schema_fingerprint.json'
CURRENT = version_upgrades.CURRENT_VERSION


def _project_data(**extra):
    return {
        'name': 'Old', 'code': 'OLD', 'icon': '', 'id': 'p1',
        'encounter_sets': [{'name': 'Set', 'icon': '', 'id': 's1'}],
        'cards': [{'name': 'Card', 'id': 'c1', 'front': {'type': 'asset', 'level': '2'}, 'back': {'type': 'player'}}],
        **extra,
    }


def _write(path, data):
    path.write_text(json.dumps(data), encoding='utf-8')
    return str(path)


# ── the mechanism ────────────────────────────────────────────────────────────

def test_upgrades_run_in_order_and_stamp_the_version():
    calls = []
    namespace = {
        'upgrade_cards_v1': lambda cards: calls.append(('cards', 1, len(cards))),
        'upgrade_project_v2': lambda data: calls.append(('project', 2, data['name'])),
        'upgrade_cards_v2': lambda cards: calls.append(('cards', 2, len(cards))),
        'upgrade_guides_v2': lambda guides: calls.append(('guides', 2, len(guides))),
        'upgrade_cards_v3': lambda cards: calls.append(('cards', 3, len(cards))),
    }
    data = _project_data()
    assert version_upgrades.upgrade(data, namespace=namespace, target=2) == [1, 2]
    # no guides in the project: that upgrade has nothing to do; v3 is past the target
    assert calls == [('cards', 1, 1), ('project', 2, 'Old'), ('cards', 2, 1)]
    assert data['version'] == 2

    calls.clear()
    assert version_upgrades.upgrade(data, namespace=namespace, target=2) == []
    assert calls == []


def test_data_from_a_newer_version_is_left_alone():
    data = _project_data(version=CURRENT + 5, future_key=1)
    before = json.dumps(data)
    assert version_upgrades.upgrade(data) == []
    assert json.dumps(data) == before
    assert version_upgrades.is_newer(data)


def _upgrade_functions():
    return {name: value for name, value in vars(version_upgrades).items()
            if name.startswith('upgrade_') and callable(value) and name != 'upgrades_for'}


def test_upgrade_functions_are_named_so_they_get_run():
    pattern = re.compile(rf'^upgrade_({"|".join(version_upgrades.KINDS)})_v(\d+)$')
    for name in _upgrade_functions():
        match = pattern.match(name)
        assert match, f'{name}: must be named upgrade_<{"|".join(version_upgrades.KINDS)}>_v<N>'
        assert 1 <= int(match.group(2)) <= CURRENT, (
            f'{name} is for a version above SCHEMA_VERSION ({CURRENT}) and would never run')


# (version 0 is every file from before versioning: nothing converts to it)
@pytest.mark.parametrize('version', range(1, CURRENT + 1) or [None])
def test_each_upgrade_has_a_worked_example(version):
    if version is None or not version_upgrades.upgrades_for(version):
        return
    before_file = HERE / 'upgrades' / f'v{version}_before.json'
    after_file = HERE / 'upgrades' / f'v{version}_after.json'
    assert before_file.exists() and after_file.exists(), (
        f'format {version} has upgrade functions but no tests/upgrades/v{version}_before.json '
        f'and v{version}_after.json showing what they do')
    data = json.loads(before_file.read_text(encoding='utf-8'))
    expected = json.loads(after_file.read_text(encoding='utf-8'))
    version_upgrades.upgrade(data, from_version=version - 1, target=version)
    assert data == expected
    # an upgrade may meet data that is already converted (see version_upgrades)
    version_upgrades.upgrade(data, from_version=version - 1, target=version)
    assert data == expected, f'the format {version} upgrades change data that is already upgraded'


# ── the history (format_versions.json) ───────────────────────────────────────

def test_every_format_has_a_history_entry():
    """ Bumping SCHEMA_VERSION needs an entry in shoggoth/format_versions.json
        (with "release": null -- scripts/release.py fills it in). """
    entries = json.loads(version_upgrades.FORMAT_VERSIONS_FILE.read_text(encoding='utf-8'))
    versions = [entry['version'] for entry in entries]
    assert versions == list(range(CURRENT + 1)), 'one entry per format, 0 to the current one, in order'
    for entry in entries:
        assert set(entry) == {'version', 'release', 'description'}, entry
        assert isinstance(entry['description'], str) and entry['description'].strip(), entry
        assert entry['release'] is None or re.fullmatch(r'\d+\.\d+\.\d+', entry['release']), entry
    released = [tuple(map(int, entry['release'].split('.'))) for entry in entries if entry['release']]
    assert released == sorted(released), 'later formats come with later releases'
    unreleased = [entry['version'] for entry in entries if not entry['release']]
    assert unreleased == versions[len(versions) - len(unreleased):], 'only the newest formats can be unreleased'


def test_format_steps_run_from_the_files_format_to_the_current_one():
    steps = version_upgrades.format_steps(0)
    assert [step['version'] for step in steps] == list(range(CURRENT + 1))
    assert version_upgrades.format_steps(CURRENT) == [version_upgrades.format_history()[CURRENT]]


def _load_script(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, HERE.parent / 'scripts' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_stamps_unreleased_formats(tmp_path, monkeypatch):
    release = _load_script('release')
    path = tmp_path / 'format_versions.json'
    path.write_text(json.dumps([
        {'version': 0, 'release': '0.1.0', 'description': 'a'},
        {'version': 1, 'release': None, 'description': 'b'},
    ]), encoding='utf-8')
    monkeypatch.setattr(release, 'FORMAT_VERSIONS', path)
    assert release.unreleased_formats() == [1]
    assert release.record_format_releases('0.13.0') == [1]
    assert [entry['release'] for entry in json.loads(path.read_text(encoding='utf-8'))] == ['0.1.0', '0.13.0']
    assert release.record_format_releases('0.13.1') == []


def test_release_check_ignores_the_stamped_releases(tmp_path, monkeypatch):
    """ release_check.py runs before release.py stamps the releases: the
        stamp mustn't invalidate the check. Descriptions still count. """
    check = _load_script('release_check')
    path = tmp_path / 'format_versions.json'
    monkeypatch.setattr(check, 'FORMAT_VERSIONS', path)

    def content(release, description='b'):
        path.write_text(json.dumps([{'version': 1, 'release': release, 'description': description}]),
                        encoding='utf-8')
        return check._checked_content(path)

    assert content(None) == content('0.13.0')
    assert content(None) != content(None, 'changed')


def test_release_check_refuses_unreleased_or_future_formats(tmp_path, monkeypatch):
    check = _load_script('release_check')
    (tmp_path / 'shoggoth').mkdir()
    (tmp_path / 'pyproject.toml').write_text('[project]\nversion = "0.12.1"\n', encoding='utf-8')
    path = tmp_path / 'shoggoth' / 'format_versions.json'
    monkeypatch.setattr(check, 'ROOT', tmp_path)
    monkeypatch.setattr(check, 'FORMAT_VERSIONS', path)
    for release, problems in ((None, 1), ('0.13.0', 1), ('0.12.1', 0), ('0.9.0', 0)):
        path.write_text(json.dumps([{'version': 1, 'release': release, 'description': 'b'}]), encoding='utf-8')
        assert len(check.format_problems()) == problems, release


# ── projects ─────────────────────────────────────────────────────────────────

def test_unversioned_project_loads_as_current_without_touching_the_file(tmp_path):
    path = _write(tmp_path / 'old.json', _project_data())
    on_disk = Path(path).read_bytes()
    project = Project.load(path)
    assert project.version == CURRENT
    assert not project.is_newer_format
    assert not project.has_external_changes()
    assert Path(path).read_bytes() == on_disk

    project.save()
    assert json.loads(Path(path).read_text(encoding='utf-8'))['version'] == CURRENT
    assert not project.has_external_changes()


def test_new_projects_are_current():
    assert Project.new('New', 'NEW', '')['version'] == CURRENT


@pytest.fixture
def card_upgrade(monkeypatch):
    """ Pretends this Shoggoth writes the next format, which renamed a card
        field. Returns that format's number. """
    def upgrade(cards):
        for card in cards:
            if 'name' in card:
                card['title'] = card.pop('name')
    target = CURRENT + 1
    monkeypatch.setattr(version_upgrades, 'CURRENT_VERSION', target)
    monkeypatch.setitem(vars(version_upgrades), f'upgrade_cards_v{target}', upgrade)
    return target


def test_converted_project_keeps_a_copy_of_the_old_file_on_save(tmp_path, card_upgrade):
    original = _project_data(**({'version': CURRENT} if CURRENT else {}))
    path = Path(_write(tmp_path / 'old.json', original))
    project = Project.load(str(path))
    assert project.upgraded_from == CURRENT
    assert project.data['cards'][0]['title'] == 'Card'
    backup = tmp_path / f'old.json.v{CURRENT}.bak'
    assert not backup.exists(), 'loading must not write anything'

    project.save()
    assert json.loads(backup.read_text(encoding='utf-8')) == original
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['version'] == card_upgrade and saved['cards'][0]['title'] == 'Card'
    assert project.upgraded_from is None


def test_declined_upgrade_leaves_the_data_and_its_version(tmp_path, card_upgrade):
    """ "Ignore" in the open dialog: the project opens as it is and is saved
        in its old format, so the question comes up again next time. """
    path = Path(_write(tmp_path / 'old.json', _project_data(version=CURRENT)))
    project = Project.load(str(path), upgrade=False)
    assert project.needs_upgrade
    assert project.data['cards'][0]['name'] == 'Card'
    project.save()
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['version'] == CURRENT and saved['cards'][0]['name'] == 'Card'
    assert not list(tmp_path.glob('*.bak'))
    assert Project.load(str(path), upgrade=False).needs_upgrade


def test_upgrade_after_asking(tmp_path, card_upgrade):
    """ "Upgrade" in the open dialog: the same as loading with upgrade=True. """
    path = Path(_write(tmp_path / 'old.json', _project_data(version=CURRENT)))
    project = Project.load(str(path), upgrade=False)
    project.apply_upgrades()
    assert not project.needs_upgrade
    assert project.version == card_upgrade
    assert project.data['cards'][0]['title'] == 'Card'
    assert project.upgraded_from == CURRENT


def test_current_project_needs_no_upgrade(tmp_path):
    path = _write(tmp_path / 'p.json', _project_data(version=CURRENT))
    assert not Project.load(path, upgrade=False).needs_upgrade


def test_project_from_a_newer_shoggoth_opens_but_cannot_be_saved(tmp_path):
    path = Path(_write(tmp_path / 'new.json', _project_data(version=CURRENT + 1, future_key=1)))
    on_disk = path.read_bytes()
    project = Project.load(str(path))
    assert project.is_newer_format
    with pytest.raises(version_upgrades.NewerProjectError):
        project.save()
    assert path.read_bytes() == on_disk


def test_modification_changes_are_upgraded_over_an_upgraded_parent(tmp_path, card_upgrade):
    parent = _write(tmp_path / 'parent.json', _project_data(version=CURRENT))
    path = Path(_write(tmp_path / 'mod.json', {
        'type': 'modification', 'version': CURRENT, 'id': 'm1', 'parent': 'parent.json', 'project': {},
        'cards': {'c1': {'name': 'Karte'}}, 'encounter_sets': {}, 'guides': {},
    }))
    project = ModificationProject.load(str(path))
    card = project.data['cards'][0]
    assert card['title'] == 'Karte' and 'name' not in card

    project.save_all()
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['version'] == card_upgrade
    assert saved['cards'] == {'c1': {'title': 'Karte'}}
    assert json.loads(Path(parent).read_text(encoding='utf-8')) == _project_data(version=CURRENT), 'the parent is never written'


def test_declined_modification_upgrade_keeps_both_formats(tmp_path, card_upgrade):
    _write(tmp_path / 'parent.json', _project_data(version=CURRENT))
    path = Path(_write(tmp_path / 'mod.json', {
        'type': 'modification', 'version': CURRENT, 'id': 'm1', 'parent': 'parent.json', 'project': {},
        'cards': {'c1': {'name': 'Karte'}}, 'encounter_sets': {}, 'guides': {},
    }))
    project = ModificationProject.load(str(path), upgrade=False)
    assert project.needs_upgrade
    assert project.data['cards'][0]['name'] == 'Karte'
    project.save_all()
    assert json.loads(path.read_text(encoding='utf-8'))['version'] == CURRENT

    project = ModificationProject.load(str(path), upgrade=False)
    project.apply_upgrades()
    assert not project.needs_upgrade
    assert project.data['cards'][0]['title'] == 'Karte'


def test_modification_is_not_asked_about_its_parents_format(tmp_path, card_upgrade):
    """ Only the modification's own file can be saved after "Upgrade", so an
        older parent alone is converted in memory without asking -- asking
        would come back on every open. """
    parent = _write(tmp_path / 'parent.json', _project_data(version=CURRENT))
    _write(tmp_path / 'mod.json', {
        'type': 'modification', 'version': card_upgrade, 'id': 'm1', 'parent': 'parent.json', 'project': {},
        'cards': {'c1': {'title': 'Karte'}}, 'encounter_sets': {}, 'guides': {},
    })
    project = ModificationProject.load(str(tmp_path / 'mod.json'), upgrade=False)
    assert not project.needs_upgrade
    assert project.data['cards'][0]['title'] == 'Karte'
    assert json.loads(Path(parent).read_text(encoding='utf-8'))['version'] == CURRENT


def test_upgraded_modification_saved_once_is_not_asked_again(tmp_path, card_upgrade):
    """ "Upgrade" saves right away (see ui.main_window.projects.ask_to_upgrade):
        afterwards the modification opens without the question, even though
        its parent is still in the older format on disk. """
    _write(tmp_path / 'parent.json', _project_data(version=CURRENT))
    path = Path(_write(tmp_path / 'mod.json', {
        'type': 'modification', 'version': CURRENT, 'id': 'm1', 'parent': 'parent.json', 'project': {},
        'cards': {'c1': {'name': 'Karte'}}, 'encounter_sets': {}, 'guides': {},
    }))
    project = ModificationProject.load(str(path), upgrade=False)
    assert project.needs_upgrade
    project.apply_upgrades()
    project.save_all()
    assert (tmp_path / f'mod.json.v{CURRENT}.bak').exists()
    assert not ModificationProject.load(str(path), upgrade=False).needs_upgrade


def test_upgraded_project_saved_once_is_not_asked_again(tmp_path, card_upgrade):
    path = Path(_write(tmp_path / 'old.json', _project_data(version=CURRENT)))
    project = Project.load(str(path), upgrade=False)
    project.apply_upgrades()
    project.save_all()
    assert not Project.load(str(path), upgrade=False).needs_upgrade


def test_saving_changes_nothing_but_the_upgrade(tmp_path):
    """ Saving an old project writes exactly what the upgrades made of it
        (and current card numbers). """
    import copy
    from conftest import without_numbers
    source = json.loads((HERE.parent / 'test_case' / 'test_case.json').read_text(encoding='utf-8'))
    path = Path(_write(tmp_path / 'project.json', source))
    Project.load(str(path)).save()
    saved = json.loads(path.read_text(encoding='utf-8'))
    expected = copy.deepcopy(source)
    version_upgrades.upgrade(expected)
    assert saved.pop('version') == CURRENT
    expected.pop('version')
    expected.get('meta', {}).pop('dirty', None)
    saved.get('meta', {}).pop('dirty', None)
    assert without_numbers(saved) == without_numbers(expected)


# ── the tripwire ─────────────────────────────────────────────────────────────

def stored_shape():
    """ A plain description of everything the stored models declare. """
    stored = (models.ProjectModel, models.ProjectMeta, models.Requirements, models.AssetRequirement,
              models.EncounterSetModel, models.GuideModel, models.GuideSectionModel,
              models.CardModel, models.CardMeta, models.FaceModel)
    shape = {model.__name__: {name: str(field.annotation) for name, field in sorted(model.model_fields.items())}
             for model in stored}
    shape['face key families'] = {pattern: str(annotation) for pattern, annotation in models.FACE_KEY_FAMILIES}
    return shape


def test_schema_changes_come_with_a_decision_about_old_files(request):
    """ Fails whenever a stored model changes. That is the moment to decide:
        do existing project files need converting?

          yes -> bump SCHEMA_VERSION and add upgrade functions (the steps are
                 at the top of shoggoth/version_upgrades.py)
          no  -> (a new optional field, a wider type) nothing to convert

        Either way, record the decision with `pytest --snapshot-update`.
    """
    shape = stored_shape()
    digest = hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()
    current = {'schema_version': models.SCHEMA_VERSION, 'fingerprint': digest, 'shape': shape}
    if request.config.getoption('--snapshot-update'):
        FINGERPRINT_FILE.write_text(json.dumps(current, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        return
    assert FINGERPRINT_FILE.exists(), 'no schema fingerprint yet -- run pytest --snapshot-update'
    accepted = json.loads(FINGERPRINT_FILE.read_text(encoding='utf-8'))
    if accepted['fingerprint'] == digest and accepted['schema_version'] == models.SCHEMA_VERSION:
        return
    changes = []
    for model in sorted(set(shape) | set(accepted['shape'])):
        old, new = accepted['shape'].get(model, {}), shape.get(model, {})
        for name in sorted(set(old) | set(new)):
            if old.get(name) != new.get(name):
                changes.append(f'{model}.{name}: {old.get(name, "(new)")} -> {new.get(name, "(removed)")}')
    pytest.fail(
        'The stored data schema changed:\n  ' + ('\n  '.join(changes) or '(only the version number)') +
        f'\n\nDo project files saved before this need converting? If so, bump SCHEMA_VERSION '
        f'(now {models.SCHEMA_VERSION}, accepted {accepted["schema_version"]}) and add upgrade functions to '
        'shoggoth/version_upgrades.py. Then record the decision: pytest --snapshot-update', pytrace=False)
