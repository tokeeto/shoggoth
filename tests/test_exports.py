"""
What the exporters produce for every card of the sample project (one per card
type, plus the value matrices). The output is compared to a stored snapshot,
so any change to what TTS or arkham.build receives -- intended or not -- has
to be looked at and accepted before it can ship.
"""
from contextlib import contextmanager
from enum import Enum

import pytest
from PIL import Image

from shoggoth import arkham_build, export_helpers, tts_lib
from shoggoth.arkham_build.card_types import resolve_card_types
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


class _BlankRenderer:
    """ Every face renders as a blank card: what's compared is the data. """
    locale = 'en'

    @contextmanager
    def render_card_side(self, card, side, include_bleed=True):
        horizontal = side.get('orientation', 'vertical') == 'horizontal'
        yield Image.new('RGB', (2100, 1500) if horizontal else (1500, 2100))


def _arkham_build(project):
    data = arkham_build.export_project(
        project, {}, _BlankRenderer(),
        card_executor=lambda cards, export_card: [export_card(card) for card in cards])
    data['meta'].pop('date_updated', None)
    data['meta'].pop('generator', None)
    return data


def test_arkham_build_cards(project, snapshot):
    snapshot('arkham_build_cards', _arkham_build(project)['data']['cards'])


def _card_type(value):
    return value.name if isinstance(value, Enum) else list(value)


def test_classification(project, snapshot):
    result = {}
    for card in project.get_all_cards():
        front, back = resolve_card_types(card.front, card.back)
        result[card.name] = {
            'card_types': card.card_types,
            'arkham_build': [_card_type(front), _card_type(back)],
            'folder': card.folder,
            'tree_name': card_display_name(card, include_level=True),
        }
    snapshot('classification', result)


def test_sorting(project, snapshot):
    cards = [card for card in project.get_all_cards() if not card.encounter]
    sort_cards(cards)
    snapshot('sort_order', [card.name for card in cards])
