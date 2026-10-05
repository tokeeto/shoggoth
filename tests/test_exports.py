"""
What the exporters produce for every card of the sample project (one per card
type, plus the value matrices). The output is compared to a stored snapshot,
so any change to what TTS or arkham.build receives -- intended or not -- has
to be looked at and accepted before it can ship.
"""
import pytest

from shoggoth import arkham_build, export_helpers, tts_lib
from shoggoth.project import sort_cards
from shoggoth.ui.browser.tree_spec import card_display_name

import sample_project

pytestmark = pytest.mark.assets


@pytest.fixture(scope='module')
def project(tmp_path_factory):
    return sample_project.build(tmp_path_factory.mktemp('sample'))


def test_gm_notes(project, snapshot):
    snapshot('tts_gm_notes', {card.name: export_helpers.build_gm_notes(card) for card in project.get_all_cards()})


def test_tts_objects(project, snapshot):
    result = {}
    for card in project.get_all_cards():
        data = tts_lib.card_to_tts(card, 1, project.folder)
        deck = data['CustomDeck'][1]
        result[card.name] = {
            'Nickname': data['Nickname'],
            'Description': data.get('Description'),
            'Tags': data['Tags'],
            'HideWhenFaceDown': data.get('HideWhenFaceDown'),
            'scale': [round(data['Transform']['scaleX'], 4), round(data['Transform']['scaleZ'], 4)],
            # default backs are shared images; anything else is this card's own file
            'FaceURL': deck['FaceURL'] if deck['FaceURL'].startswith('http') else 'file',
            'BackURL': deck['BackURL'] if deck['BackURL'].startswith('http') else 'file',
        }
    snapshot('tts_objects', result)


def test_arkham_build_cards(project, snapshot):
    result = {}
    for position, card in enumerate(project.get_all_cards(), start=1):
        result[card.name] = arkham_build._export_card(
            card, project, None, position, image_pattern='https://example.com/{code}.png')
    snapshot('arkham_build_cards', result)


def test_arkham_build_project(project):
    data = arkham_build.export_project(project, None, image_pattern='https://example.com/{code}.png')
    assert len(data['data']['cards']) == len(project.get_all_cards())


def test_classification(project, snapshot):
    snapshot('classification', {
        card.name: {
            'card_types': card.card_types,
            'export': export_helpers.get_card_export_type(card),
            'player': export_helpers.is_player_card(card),
            'folder': card.folder,
            'tree_name': card_display_name(card, include_level=True),
        }
        for card in project.get_all_cards()
    })


def test_sorting(project, snapshot):
    cards = [card for card in project.get_all_cards() if not card.encounter]
    sort_cards(cards)
    snapshot('sort_order', [card.name for card in cards])
