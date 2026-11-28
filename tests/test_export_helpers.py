"""SCED GMNotes metadata built from card data (export_helpers.build_gm_notes)."""
import pytest

from shoggoth.export_helpers import build_gm_notes
from shoggoth.project import Project

from conftest import card_data, project_data


def gm_notes_for(text):
    project = Project('unused.shoggoth', project_data(cards=[
        card_data('a', front={'type': 'asset', 'text': text}),
    ]))
    return build_gm_notes(project.get_card('a'))


AMMO = [{'count': 3, 'type': 'Ammo', 'token': 'resource'}]


@pytest.mark.parametrize('text', [
    'Uses (3 ammo).',
    # Uses after a keyword on the same line (reported bug: only found at the start)
    'Fast. Uses (3 ammo).',
])
def test_uses_are_found_in_card_text(defaults, text):
    defaults('asset', {})
    defaults('player', {})
    assert gm_notes_for(text).get('uses') == AMMO


@pytest.mark.parametrize('text, value', [
    ('Dreaming 2.', 2),
    ('Dreaming 0.', 0),
    ('Dreaming 12.', 12),
    ('Dreaming X.', -2),
    ('Fast. Dreaming 3.', 3),
    ('<b>Dreaming 1.</b>\n<action>: Draw 1 card.', 1),
])
def test_dreaming_is_found_in_card_text(defaults, text, value):
    defaults('asset', {})
    defaults('player', {})
    assert gm_notes_for(text).get('dreaming') == value


@pytest.mark.parametrize('text', [
    'Dreaming.',
    'Dreaming Y.',
    'Dreaming 2',
    'Daydreaming 2.',
    'You are dreaming 2.',
    '<action>: Draw 1 card.',
])
def test_no_dreaming_without_the_keyword(defaults, text):
    defaults('asset', {})
    defaults('player', {})
    assert 'dreaming' not in gm_notes_for(text)
