"""The `hide_empty_categories` setting: groups without cards (an encounter
set's Story / Locations / Encounter, player card classes) are left out of the
project tree, or all shown -- in the classic tree and the folder view alike."""
import pytest

from tests.conftest import card_data, project_data

pytest.importorskip('PySide6.QtWidgets')

from shoggoth.i18n import tr

ALL_CLASSES = [tr(key) for key in ('TREE_INVESTIGATORS', 'CLASS_SEEKER', 'CLASS_ROGUE', 'CLASS_GUARDIAN',
                                   'CLASS_MYSTIC', 'CLASS_SURVIVOR', 'CLASS_NEUTRAL', 'CLASS_OTHER')]
CAMPAIGN, PLAYER, SEEKER = tr('TREE_CAMPAIGN_CARDS'), tr('TREE_PLAYER_CARDS'), tr('CLASS_SEEKER')
STORY, LOCATIONS, ENCOUNTER = tr('TREE_STORY'), tr('TREE_LOCATIONS'), tr('TREE_ENCOUNTER')


@pytest.fixture
def project(load_project, defaults):
    for name in ('asset', 'location', 'enemy', 'treachery', 'act'):
        defaults(name, {'card_type': name})
    for name in ('player', 'encounter', 'location_back', 'act_back'):
        defaults(name, {})
    sets = [{'id': f'set-{n}', 'name': f'Set {n}', 'icon': ''} for n in (1, 2, 3, 4)]
    return load_project(project_data(cards=[
        card_data('seeker-card', 'Magnifier', front={'type': 'asset', 'classes': ['seeker']}),
        # set 1: a location only
        card_data('loc', 'Study', front={'type': 'location'}, back={'type': 'location_back'},
                  encounter_set='set-1'),
        # set 2: encounter cards only
        card_data('enemy', 'Ghoul', front={'type': 'enemy'}, back={'type': 'encounter'},
                  encounter_set='set-2'),
        # set 3: story and encounter cards
        card_data('act', 'Trapped', front={'type': 'act'}, back={'type': 'act_back'},
                  encounter_set='set-3'),
        card_data('treachery', 'Rotting Remains', front={'type': 'treachery'}, back={'type': 'encounter'},
                  encounter_set='set-3'),
        # set 4: no cards
    ], encounter_sets=sets))


def builders():
    from shoggoth.ui.browser.folder_spec import build_folder_tree_spec
    from shoggoth.ui.browser.tree_spec import build_tree_spec
    return [build_tree_spec, build_folder_tree_spec]


def outline(spec):
    """{node text: outline of its non-card children}"""
    return {child['text']: outline(child) for child in spec['children'] if child['type'] != 'card'}


def card_texts(spec):
    return [child['text'] for child in spec['children'] if child['type'] == 'card']


@pytest.mark.parametrize('build', builders(), ids=['tree', 'folders'])
def test_hidden(project, build):
    tree = outline(build(project, hide_empty=True))
    sets = tree[CAMPAIGN]
    assert sets['Set 1'] == {LOCATIONS: {}}
    assert sets['Set 2'] == {}  # only encounter cards: shown directly in the set
    assert sets['Set 3'] == {STORY: {}, ENCOUNTER: {}}
    assert sets['Set 4'] == {}
    assert list(tree[PLAYER]) == [SEEKER]


@pytest.mark.parametrize('build', builders(), ids=['tree', 'folders'])
def test_shown(project, build):
    spec = build(project, hide_empty=False)
    tree = outline(spec)
    for name in ('Set 1', 'Set 2', 'Set 3', 'Set 4'):
        assert list(tree[CAMPAIGN][name]) == [STORY, LOCATIONS, ENCOUNTER]
    assert list(tree[PLAYER]) == ALL_CLASSES

    set_2 = next(c for c in spec['children'][0]['children'] if c['text'] == 'Set 2')
    assert card_texts(set_2['children'][2]) == ['Ghoul']


def test_no_empty_classes_without_player_cards(load_project, defaults):
    from shoggoth.ui.browser.tree_spec import build_tree_spec
    defaults('enemy', {'card_type': 'enemy'})
    defaults('encounter', {})
    project = load_project(project_data(cards=[
        card_data('enemy', 'Ghoul', front={'type': 'enemy'}, back={'type': 'encounter'}, encounter_set='set-1'),
    ], encounter_sets=[{'id': 'set-1', 'name': 'Set 1', 'icon': ''}]))
    assert list(outline(build_tree_spec(project, hide_empty=False))) == ['Set 1']


def test_browser_follows_setting(project):
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from shoggoth.ui.browser.file_browser import FileBrowser
    fb = FileBrowser()
    fb.add_project(project)

    def classes():
        root = fb.tree.topLevelItem(0)
        player = next(root.child(i) for i in range(root.childCount()) if root.child(i).text(0) == PLAYER)
        return [player.child(i).text(0) for i in range(player.childCount())]

    assert classes() == [SEEKER]
    fb.set_hide_empty_categories(False)
    assert classes() == ALL_CLASSES
    fb.set_hide_empty_categories(True)
    assert classes() == [SEEKER]
    fb.deleteLater()
    app.processEvents()
