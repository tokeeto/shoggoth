"""Modification projects (translations): only the difference is stored, and
the parent is never written."""
import json

import pytest

from shoggoth.modification import ModificationProject, apply, diff, element_change, ADDED
from shoggoth.project import Project

from conftest import card_data, project_data


@pytest.mark.parametrize('base, new', [
    ({}, {}),
    ({'a': 1}, {'a': 2}),
    ({'a': 1}, {}),
    ({}, {'a': {'b': 1}}),
    ({'a': {'b': 1, 'c': 2}}, {'a': {'b': 1, 'c': 3, 'd': 4}}),
    ({'a': {'b': 1}}, {'a': 'now a string'}),
    ({'a': [1, 2]}, {'a': [2, 1]}),
    ({'a': {'b': {'c': 1}}}, {'a': {'b': {}}}),
])
def test_apply_diff_roundtrip(base, new):
    changes = diff(base, new)
    assert apply(json.loads(json.dumps(base)), changes) == new


def test_diff_only_lists_changes():
    assert diff({'a': 1, 'b': {'c': 1, 'd': 2}}, {'a': 1, 'b': {'c': 1, 'd': 3}}) == {'b': {'d': 3}}


def test_element_change():
    assert element_change({'a': 1}, {'a': 1}) is ...
    assert element_change({'a': 1}, None) is None
    assert element_change(None, None) is ...
    assert element_change(None, {'a': 1}) == {'a': 1, ADDED: True}


@pytest.fixture
def parent(write_project):
    data = project_data(
        cards=[
            card_data('a', 'Original A', front={'type': 'asset', 'text': 'Hello'}),
            card_data('b', 'Original B'),
        ],
        encounter_sets=[{'id': 'set', 'name': 'Set', 'icon': ''}],
    )
    return write_project(data, 'parent.shoggoth')


def test_create_edit_save_reload(parent, tmp_path):
    parent_text = parent.read_text(encoding='utf-8')
    mod_path = tmp_path / 'translation.shoggoth'
    mod = ModificationProject.create(mod_path, parent, name='Oversat', language='da')
    assert isinstance(Project.load(mod_path), ModificationProject)

    mod.get_card('a').front.set('text', 'Hej')
    mod.save_all()

    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    assert stored['type'] == 'modification'
    assert stored['parent'] == 'parent.shoggoth'
    assert stored['cards'] == {'a': {'front': {'text': 'Hej'}}}
    assert stored['project'] == {'name': 'Oversat', 'meta': {'language': 'da'}}

    reloaded = Project.load(mod_path)
    assert reloaded.get_card('a').front['text'] == 'Hej'
    assert reloaded.get_card('a').name == 'Original A'
    assert reloaded.original_card('a').front['text'] == 'Hello'
    assert parent.read_text(encoding='utf-8') == parent_text


def test_parent_is_read_only(parent, tmp_path):
    mod = ModificationProject.create(tmp_path / 'mod.shoggoth', parent)
    with pytest.raises(PermissionError):
        mod.parent.save_all()


def test_saving_one_card(parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    mod = ModificationProject.create(mod_path, parent)
    mod.get_card('a').set('name', 'A!')
    mod.get_card('b').set('name', 'B!')
    mod.get_card('a').save()
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    assert stored['cards'] == {'a': {'name': 'A!'}}  # b's edit is not saved yet


def test_added_and_removed_elements(parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    mod = ModificationProject.create(mod_path, parent)
    mod.data['cards'] = [c for c in mod.data['cards'] if c['id'] != 'b']
    mod.data['cards'].append(card_data('c', 'Added'))
    mod.save_all()

    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    assert stored['cards']['b'] is None
    assert stored['cards']['c'][ADDED] is True

    reloaded = Project.load(mod_path)
    assert sorted(c['id'] for c in reloaded.data['cards']) == ['a', 'c']


def test_parent_change_shows_through(parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    mod = ModificationProject.create(mod_path, parent)
    mod.get_card('a').front.set('text', 'Hej')
    mod.save_all()

    data = json.loads(parent.read_text(encoding='utf-8'))
    data['cards'][1]['name'] = 'Renamed in parent'
    parent.write_text(json.dumps(data), encoding='utf-8')

    reloaded = Project.load(mod_path)
    assert reloaded.get_card('b').name == 'Renamed in parent'
    assert reloaded.get_card('a').front['text'] == 'Hej'


def test_change_to_card_missing_from_parent_is_kept(parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    raw = {'type': 'modification', 'id': 'm', 'parent': 'parent.shoggoth', 'project': {},
           'cards': {'gone': {'name': 'orphan'}}, 'encounter_sets': {}, 'guides': {}}
    mod_path.write_text(json.dumps(raw), encoding='utf-8')
    mod = Project.load(mod_path)
    mod.save_all()
    assert json.loads(mod_path.read_text(encoding='utf-8'))['cards'] == {'gone': {'name': 'orphan'}}


def test_legacy_translation_sidecar_loads(parent, tmp_path):
    sidecar = tmp_path / 'old_translation.json'
    sidecar.write_text(json.dumps({
        'language': 'fr', 'project': 'parent.shoggoth', 'project_name': 'Français',
        'cards': {'a': {'front': {'text': 'Bonjour'}}}, 'encounter_sets': {},
    }), encoding='utf-8')
    mod = Project.load(sidecar)
    assert isinstance(mod, ModificationProject)
    assert mod.get_card('a').front['text'] == 'Bonjour'


# ── Populating a new modification ─────────────────────────────────────────

@pytest.fixture
def rich_parent(write_project):
    data = project_data(
        cards=[
            card_data('a', 'Original A', front={
                'type': 'asset', 'classes': ['guardian'], 'text': 'Hello', 'traits': 'Item.',
                'illustration': 'art/a.png', 'illustration_pan_x': 12, 'health': 3, 'cost': 'X',
                'checkbox_entries': ['One', 'Two'], 'text_region': {'x': 1, 'y': 2, 'width': 3, 'height': 4},
            }),
        ],
        encounter_sets=[{'id': 'set', 'name': 'Set', 'icon': 'icons/set.png'}],
    )
    return write_project(data, 'parent.shoggoth')


def test_populate_nothing_is_empty(rich_parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    ModificationProject.create(mod_path, rich_parent, populate_with='nothing')
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    assert stored['cards'] == {} and stored['encounter_sets'] == {}


def test_populate_strings(rich_parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    ModificationProject.create(mod_path, rich_parent, language='da', populate_with='strings')
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    card = stored['cards']['a']
    assert card['name'] == 'Original A'
    front = card['front']
    assert front['text'] == 'Hello' and front['traits'] == 'Item.'
    assert front['checkbox_entries'] == ['One', 'Two']
    for key in ('illustration', 'illustration_pan_x', 'health', 'cost', 'type', 'classes', 'text_region'):
        assert key not in front
    assert 'id' not in card
    assert stored['encounter_sets']['set'] == {'name': 'Set'}
    assert stored['project']['meta'] == {'language': 'da'}


def test_populate_everything_skips_defaults(rich_parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    ModificationProject.create(mod_path, rich_parent, populate_with='everything')
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    front = stored['cards']['a']['front']
    assert front['illustration'] == 'art/a.png'
    assert front['illustration_pan_x'] == 12 and front['health'] == 3
    parent_front = json.loads(rich_parent.read_text(encoding='utf-8'))['cards'][0]['front']
    assert front == parent_front  # nothing from the asset defaults
    assert stored['encounter_sets']['set']['icon'] == 'icons/set.png'


def test_populated_values_survive_save(rich_parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    mod = ModificationProject.create(mod_path, rich_parent, populate_with='strings')
    mod.get_card('a').front.set('text', 'Hej')
    mod.save_all()
    mod.get_card('a').front.set('text', 'Hello')  # back to the original: still stored
    mod.get_card('a').save()
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    assert stored['cards']['a']['front']['text'] == 'Hello'
    assert stored['cards']['a']['front']['traits'] == 'Item.'
    assert stored['encounter_sets']['set'] == {'name': 'Set'}

    reloaded = Project.load(mod_path)
    reloaded.save_all()
    assert json.loads(mod_path.read_text(encoding='utf-8')) == stored


def test_hand_edited_file_is_kept(rich_parent, tmp_path):
    """A translator edits the populated file directly; the app keeps it."""
    mod_path = tmp_path / 'mod.shoggoth'
    ModificationProject.create(mod_path, rich_parent, populate_with='strings')
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    stored['cards']['a']['front']['text'] = 'Hej'
    mod_path.write_text(json.dumps(stored), encoding='utf-8')
    mod = Project.load(mod_path)
    assert mod.get_card('a').front['text'] == 'Hej'
    mod.save_all()
    assert json.loads(mod_path.read_text(encoding='utf-8')) == stored


def test_populate_ids_lists_every_element(rich_parent, tmp_path):
    mod_path = tmp_path / 'mod.shoggoth'
    mod = ModificationProject.create(mod_path, rich_parent, populate_with='ids')
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    assert stored['cards'] == {'a': {}}
    assert stored['encounter_sets'] == {'set': {}}
    assert stored['project'] == {}

    mod.get_card('a').front.set('text', 'Hej')
    mod.save_all()
    mod.get_card('a').front.set('text', 'Hello')
    mod.get_card('a').save()
    stored = json.loads(mod_path.read_text(encoding='utf-8'))
    assert stored['cards'] == {'a': {'front': {'text': 'Hello'}}}
    Project.load(mod_path).save_all()
    assert json.loads(mod_path.read_text(encoding='utf-8'))['encounter_sets'] == {'set': {}}
