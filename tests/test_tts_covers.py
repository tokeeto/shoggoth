"""Box and pack covers: what they inherit, the tint, and how the TTS export
packs the project and its encounter sets in boxes wearing them."""
import json
from types import SimpleNamespace

import pytest
from PIL import Image

import shoggoth
from shoggoth import tts_covers, tts_lib, tts_sync
from shoggoth.project import Project

from conftest import card_data, project_data


def _project(tmp_path, **extra):
    data = project_data(
        cards=[card_data('c1', 'Ghoul', front={'type': 'enemy'}, back={'type': 'encounter'},
                         encounter_set='es1')],
        encounter_sets=[
            {'id': 'es1', 'name': 'The Gathering', 'icon': ''},
            {'id': 'es2', 'name': 'Rats', 'icon': ''},
        ],
        **extra,
    )
    return Project(str(tmp_path / 'project.shoggoth'), data)


def test_box_cover_uses_the_cover_art_and_repeats_it_on_the_bottom(tmp_path):
    project = _project(tmp_path, meta={'banner_url': 'https://example.com/banner.jpg'})
    cover = tts_covers.box_cover(project)
    assert cover['illustration'] == 'https://example.com/banner.jpg'
    assert cover['illustration_bottom'] == 'https://example.com/banner.jpg'
    assert cover['title'] == 'Test Project'
    assert cover['tint'] == tts_covers.NO_TINT

    project.data['box_cover'] = {'illustration': 'own.png', 'illustration_scale': 2,
                                 'illustration_bottom': 'bottom.png', 'title': 'Box'}
    cover = tts_covers.box_cover(project)
    assert (cover['illustration'], cover['illustration_bottom'], cover['title']) == ('own.png', 'bottom.png', 'Box')
    assert 'illustration_bottom_scale' not in cover

    # the bottom shows the illustration but doesn't take its placement
    project.data['box_cover'] = {'illustration': 'own.png', 'illustration_pan_x': 500}
    cover = tts_covers.box_cover(project)
    assert cover['illustration_bottom'] == 'own.png' and 'illustration_bottom_pan_x' not in cover


def test_pack_cover_inherits_the_box_tint_unless_it_has_its_own(tmp_path):
    project = _project(tmp_path, box_cover={'tint': [120, 0.5, 1.5]})
    gathering, rats = project.get_encounter_set('es1'), project.get_encounter_set('es2')
    rats.data['pack_cover'] = {'tint': [0, 1, 1], 'title': 'Swarm'}

    assert tts_covers.pack_cover(gathering)['tint'] == [120, 0.5, 1.5]
    assert tts_covers.pack_cover(gathering)['title'] == 'The Gathering'
    assert tts_covers.pack_cover(rats)['tint'] == [0, 1, 1]
    assert tts_covers.pack_cover(rats)['title'] == 'Swarm'


def test_tint_follows_strange_eons():
    red = Image.new('RGBA', (2, 2), (200, 0, 0, 128))
    assert tts_covers.tint_image(red, [0, 1, 1]) is red

    blue = tts_covers.tint_image(red, [240, 1, 1])
    r, g, b, a = blue.getpixel((0, 0))
    assert b > 190 and r < 10 and g < 10 and a == 128

    grey = tts_covers.tint_image(red, [0, 0, 0.5]).getpixel((0, 0))
    assert grey[0] == grey[1] == grey[2] and 95 <= grey[0] <= 105

    assert tts_covers.parse_tint('nonsense') == tts_covers.NO_TINT
    assert tts_covers.parse_tint([10, -1, 2]) == [10.0, 0.0, 2.0]


@pytest.fixture
def app(tmp_path, monkeypatch):
    """tts_lib names its output after shoggoth.app.current_project."""
    monkeypatch.setattr(tts_lib.files, 'tts_dir', None)
    monkeypatch.setattr(shoggoth, 'app', SimpleNamespace(current_project=None), raising=False)
    return shoggoth.app


def test_campaign_export_packs_encounter_sets_in_boxes(tmp_path, app):
    project = _project(tmp_path)
    app.current_project = project
    covers = {'box': str(tmp_path / 'box_cover.jpg'),
              'packs': {'es1': str(tmp_path / 'pack_cover_es1.jpg'),
                        'es2': str(tmp_path / 'pack_cover_es2.jpg')}}

    _status, path = tts_lib.export_campaign(project, tmp_path, sync=False, covers=covers)
    wrapper = json.loads(path.read_text(encoding='utf-8'))

    box = wrapper['ObjectStates'][0]
    assert box['Name'] == 'Custom_Model_Bag' and box['Nickname'] == 'Test Project'
    assert box['CustomMesh']['MeshURL'] == tts_lib.BOX_MESH_URL
    assert box['CustomMesh']['DiffuseURL'] == f"file:///{covers['box']}"

    packs = {bag['Nickname']: bag for bag in box['ContainedObjects']}
    assert packs['The Gathering']['Name'] == 'Custom_Model_Bag'
    assert packs['The Gathering']['CustomMesh']['MeshURL'] == tts_lib.PACK_MESH_URL
    assert packs['The Gathering']['CustomMesh']['DiffuseURL'] == f"file:///{covers['packs']['es1']}"
    assert len(packs['The Gathering']['ContainedObjects']) == 1

    # publishing rewrites the cover textures like the card images
    changed = tts_sync.rewrite_urls(wrapper, {covers['box']: 'https://cloud/box.jpg'})
    assert changed == 1 and box['CustomMesh']['DiffuseURL'] == 'https://cloud/box.jpg'


def test_without_covers_the_bags_stay_bags(tmp_path, app):
    project = _project(tmp_path)
    app.current_project = project
    _status, path = tts_lib.export_campaign(project, tmp_path, sync=False)
    wrapper = json.loads(path.read_text(encoding='utf-8'))
    assert wrapper['ObjectStates'][0]['Name'] == 'Bag'
    assert {bag['Name'] for bag in wrapper['ObjectStates'][0]['ContainedObjects']} == {'Bag'}


@pytest.mark.assets
def test_covers_render_at_the_size_the_box_models_expect(tmp_path):
    from shoggoth.renderer import CardRenderer
    project = _project(tmp_path, box_cover={'tint': [200, 1, 1]})
    covers = tts_lib.export_covers(project, CardRenderer(), tmp_path / 'tts')

    with Image.open(covers['box']) as image:
        assert image.size == (2500, 1250)
    assert set(covers['packs']) == {'es1', 'es2'}
    for path in covers['packs'].values():
        with Image.open(path) as image:
            assert image.size == (2400, 1800)
    assert len(tts_lib.cover_paths(covers)) == 3
