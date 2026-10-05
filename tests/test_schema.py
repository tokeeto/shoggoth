""" The schema's own rules: how loose values read, and what validation reports. """
import json
from pathlib import Path

import pytest

from shoggoth import schema
from shoggoth.schema import strict
from shoggoth.schema.types import parse_level, parse_stat, as_int, per_value, parse_str_list

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize('stored, expected', [
    (None, None), ('', None), ('None', None), ('none', None),
    (0, 0), ('0', 0), (3, 3), ('5', 5),
    ('Custom', 'custom'), ('custom', 'custom'),
    ('II', 'II'),
])
def test_level_reads(stored, expected):
    assert parse_level(stored) == expected
    # the whole point: "no level" and "level 0" are different things
    assert (parse_level(stored) is None) == (expected is None)


@pytest.mark.parametrize('stored, text, number', [
    (None, None, None), ('', None, None), (0, '0', 0), ('0', '0', 0),
    (3, '3', 3), ('X', 'X', None), ('-', '-', None), ('2<per>', '2<per>', None),
])
def test_stat_reads(stored, text, number):
    assert parse_stat(stored) == text
    assert as_int(parse_stat(stored)) == number


def test_per_value():
    assert per_value('2<per>') == (2, True)
    assert per_value('3') == (3, False)
    assert per_value('X<per>') == (None, True)
    assert per_value(None) == (None, False)


def test_str_list():
    assert parse_str_list(None) == []
    assert parse_str_list('guardian, seeker') == ['guardian', 'seeker']
    assert parse_str_list(['guardian', '', None]) == ['guardian']


def test_face_validation_reports_shapes():
    problems = schema.validate_face({
        'type': 'asset',
        'name_region': {'x': 1, 'y': 2, 'width': 3, 'heigth': 4},   # typo
        'name_font': {'size': 'big'},
        'classes': 5,
        'made_up': 1,
        'extra': 'text', 'extra_region': {'x': 0, 'y': 0, 'width': 10, 'height': 10},
        'name_weakness': 'legacy',
        'image3': 'a.png',
    })
    where = {p.where: p.kind for p in problems}
    assert where.pop('face.made_up') == 'unknown'
    assert set(where.values()) == {'type'}
    assert any(w.startswith('face.name_region') for w in where)
    assert any(w.startswith('face.name_font') for w in where)
    assert any(w.startswith('face.classes') for w in where)
    assert not any('extra' in w or 'legacy' in w or 'image3' in w for w in where)


def test_shipped_projects_are_valid():
    for path in [ROOT / 'test_case' / 'test_case.json']:
        problems = schema.validate_project(json.loads(path.read_text(encoding='utf-8')))
        assert not problems, '\n'.join(map(str, problems))


def test_strict_mode_is_on():
    """ The rest of the suite relies on undeclared key access raising. """
    assert strict.enabled
