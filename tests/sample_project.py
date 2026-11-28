"""
Builds the project the asset-dependent tests run on: one card for every card
type the asset pack ships, plus a matrix of the awkward values a field can
hold (a level that is missing, "None", 0, "0", "Custom", ...). A new defaults
file or a new entry in a matrix is picked up by every test that uses this,
so coverage doesn't depend on anyone remembering to add a case.
"""
import json
from pathlib import Path

from shoggoth.files import defaults_dir
from shoggoth.project import Project

# Files in defaults/ that aren't card types.
NOT_CARD_TYPES = {'game'}

LEVELS = [None, 'None', '', 0, '0', 3, '5', 'Custom']
STATS = [None, '', '0', 3, '2', 'X', '-', '?', '2<per>']

PROJECT_ID = '00000000-0000-4000-8000-000000000000'
ENCOUNTER_ID = '00000000-0000-4000-8000-0000000000e5'


def card_type_names():
    """ Every card type the asset pack defines, as its `type` value. """
    names = []
    for path in sorted(defaults_dir.rglob('*.json')):
        name = path.relative_to(defaults_dir).with_suffix('').as_posix()
        if name in NOT_CARD_TYPES:
            continue
        try:
            json.loads(path.read_text(encoding='utf-8'))
        except ValueError:
            continue  # reported by test_assets.py
        names.append(name)
    return names


def _uuid(n):
    return f'00000000-0000-4000-8000-{n:012d}'


def _face(type_name, **values):
    return {
        'type': type_name,
        'name': f'Sample {type_name}',
        'subtitle': 'A subtitle',
        'traits': 'Trait. Other.',
        'text': '<b>Forced</b> - Test <willpower> (3). Permanent.',
        'flavor_text': 'Flavor.',
        **values,
    }


def build_data():
    cards = []

    def add(name, front, back=None, **card_values):
        cards.append({
            'name': name,
            'id': _uuid(len(cards) + 1),
            'front': front,
            'back': back or {'type': 'player'},
            **card_values,
        })

    types = card_type_names()
    for type_name in types:
        if type_name.endswith('_back'):
            continue
        back = f'{type_name}_back' if f'{type_name}_back' in types else 'player'
        add(f'type {type_name}', _face(type_name), _face(back), amount=2)
    # the same again inside an encounter set (the `encounter` variant tag)
    for type_name in ('asset', 'enemy', 'treachery', 'location', 'story'):
        if type_name in types:
            add(f'encounter {type_name}', _face(type_name), {'type': 'encounter'},
                encounter_set=ENCOUNTER_ID, encounter_number='1-2', amount=2)

    for level in LEVELS:
        front = _face('asset', classes=['guardian'], cost='2', slots=['hand'], icons='WWC')
        if level is not None:
            front['level'] = level
        add(f'level {level!r}', front)
    for stat in STATS:
        values = {} if stat is None else dict(cost=stat, health=stat, sanity=stat, victory=stat)
        add(f'asset stats {stat!r}', _face('asset', **values))
        values = {} if stat is None else dict(attack=stat, evade=stat, health=stat, damage=stat, horror=stat, victory=stat)
        add(f'enemy stats {stat!r}', _face('enemy', **values), {'type': 'encounter'})
        values = {} if stat is None else dict(shroud=stat, clues=stat, victory=stat)
        add(f'location stats {stat!r}', _face('location', connection='circle', connections=['square', 'moon_a'], **values),
            _face('location_back', name='Other name'))
        values = {} if stat is None else dict(doom=stat, clues=stat, stage=stat)
        add(f'agenda stats {stat!r}', _face('agenda', **values), _face('agenda_back'))
        add(f'act stats {stat!r}', _face('act', **values), _face('act_back'))
    for classes in ([], ['seeker'], ['guardian', 'rogue'], ['mystic', 'survivor', 'seeker'],
                    ['weakness'], ['basic weakness'], ['neutral']):
        add(f'classes {classes!r}', _face('asset', classes=classes, level=1))
        add(f'event classes {classes!r}', _face('event', classes=classes))
        add(f'skill classes {classes!r}', _face('skill', classes=classes, icons='AIQ'))
    for slots in ([], ['hand'], ['hands'], ['arcane', 'ally'], ['accessory', 'body']):
        add(f'slots {slots!r}', _face('asset', slots=slots))

    return {
        'name': 'Sample project',
        'id': PROJECT_ID,
        'code': 'SMP',
        'icon': '',
        'default_copyright': '© Test',
        'encounter_sets': [{'name': 'Sample set', 'id': ENCOUNTER_ID, 'icon': '', 'code': 'smp_set'}],
        'cards': cards,
    }


def build(folder):
    """ The sample project, backed by a file in *folder*. """
    path = Path(folder) / 'sample.json'
    path.write_text(json.dumps(build_data()), encoding='utf-8')
    return Project.load(str(path))
