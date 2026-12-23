"""Card numbers are brought up to date on every save -- except in a
modification, which keeps the numbers of the project it modifies."""
import json

from shoggoth.modification import ModificationProject
from shoggoth.project import Project

from conftest import card_data, project_data


def numbered_project():
    location = {'type': 'location'}
    return project_data(
        cards=[
            card_data('player', 'Player'),
            card_data('b', 'Beta', front=location, encounter_set='set', amount=2),
            card_data('a', 'Alpha', front=location, encounter_set='set'),
        ],
        encounter_sets=[{'id': 'set', 'name': 'Set', 'icon': ''}],
    )


def stored_numbers(path):
    data = json.loads(open(path, encoding='utf-8').read())
    return {c['id']: (c.get('project_number'), c.get('encounter_number')) for c in data['cards']}


def test_saving_numbers_the_cards(defaults, load_project):
    project = load_project(numbered_project())
    project.save()
    assert stored_numbers(project.file_path) == {'a': (1, '1'), 'b': (2, '2-3'), 'player': (3, None)}
    assert not project.dirty
    assert not project.has_external_changes()


def test_saving_follows_a_changed_order(defaults, load_project):
    project = load_project(numbered_project())
    project.save_all()
    project.get_card('a').set('name', 'Zeta')
    project.save_all()
    assert stored_numbers(project.file_path) == {'b': (1, '1-2'), 'a': (2, '3'), 'player': (3, None)}


def test_manual_and_ignored_numbers_are_left_alone(defaults, load_project):
    data = numbered_project()
    data['cards'][0].update(enumerated='ignored', project_number='P')
    data['cards'][1].update(enumerated='manual', project_number='1', encounter_number='1-2')
    project = load_project(data)
    project.save_all()
    assert stored_numbers(project.file_path) == {'b': ('1', '1-2'), 'a': (2, '3'), 'player': ('P', None)}


def test_numbering_failure_does_not_prevent_saving(load_project, monkeypatch):
    project = load_project(numbered_project())
    monkeypatch.setattr(project, 'update_numbers', lambda: 1 / 0)
    project.get_card('a').set('name', 'Kept')
    project.save_all()
    assert Project.load(project.file_path).get_card('a').name == 'Kept'


def test_modification_keeps_the_parents_numbers(defaults, load_project, tmp_path):
    parent = load_project(numbered_project())
    parent.save_all()
    mod_path = tmp_path / 'mod.shoggoth'
    mod = ModificationProject.create(mod_path, parent.file_path)
    mod.get_card('a').set('name', 'Zeta')  # sorts after Beta now
    mod.save_all()

    assert json.loads(mod_path.read_text(encoding='utf-8'))['cards'] == {'a': {'name': 'Zeta'}}
    assert Project.load(mod_path).get_card('a').encounter_number == '1'

    mod.get_card('a').set('encounter_number', '9')
    mod.save_all()
    assert Project.load(mod_path).get_card('a').encounter_number == '9'
