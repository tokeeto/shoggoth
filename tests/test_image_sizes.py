"""Export/preview image sizes: presets, custom widths, and old settings."""
import pytest

from shoggoth import image_sizes
from shoggoth.renderer.card_renderer import trim_dimensions

OLD_SIZES = [  # what Shoggoth offered before, label -> render size
    ('FFG 1453×2079 px', {'width': 1500, 'bleed': (71, 71), 'trim': 'ffg'}),
    ('FFG 726×1039 px (Default)', {'width': 750, 'bleed': (36, 36), 'trim': 'ffg'}),
    ('FFG 363×519 px', {'width': 375, 'bleed': (18, 18), 'trim': 'ffg'}),
    ('MTG 1500×2079 px', {'width': 1500, 'bleed': (71, 71), 'trim': 'mtg'}),
    ('MTG 750×1039 px', {'width': 750, 'bleed': (36, 36), 'trim': 'mtg'}),
    ('MTG 375×519 px', {'width': 375, 'bleed': (18, 18), 'trim': 'mtg'}),
]


@pytest.mark.parametrize('label, size', OLD_SIZES)
def test_old_export_setups_keep_their_size(label, size):
    spec = image_sizes.spec_from_settings({'size_label': label, 'format': 'png', 'quality': 90})
    rendered = image_sizes.render_size(spec)
    assert {k: rendered[k] for k in size} == size
    assert (spec['format'], spec['quality']) == ('png', 90)


def test_old_settings_index():
    assert image_sizes.from_legacy_index(1)['width_px'] == 726
    assert image_sizes.from_legacy_index(17) is None


@pytest.mark.parametrize('key, pixels', [
    ('print_ffg', (1595, 2221)),
    ('print_mpc', (1644, 2223)),
    ('proof', (726, 1039)),
    ('mini', (363, 519)),
    ('photoshop', (1644, 2244)),
])
def test_presets(key, pixels):
    assert image_sizes.output_size(image_sizes.preset_spec(key)) == pixels


def test_tts_preset_is_what_the_tts_export_renders():
    from shoggoth.tts_lib import TTS_IMAGE_FORMAT, TTS_IMAGE_QUALITY, TTS_IMAGE_SIZE
    spec = image_sizes.preset_spec('tts')
    size = image_sizes.render_size(spec)
    assert {k: size[k] for k in ('width', 'trim')} == {k: TTS_IMAGE_SIZE[k] for k in ('width', 'trim')}
    assert (spec['format'], spec['quality']) == (TTS_IMAGE_FORMAT, TTS_IMAGE_QUALITY)
    assert size['bleed'] == (0, 0)   # TTS renders without bleed


@pytest.mark.parametrize('width', [100, 333, 726, 1000, 1453, 2906])
@pytest.mark.parametrize('trim', ['ffg', 'mtg'])
def test_a_custom_width_is_the_width_you_get(width, trim):
    size = image_sizes.render_size({'width_px': width, 'trim': trim})
    assert trim_dimensions(size)[0] == width


def test_matching_preset_and_normalize():
    spec = image_sizes.preset_spec('mini')
    assert image_sizes.matching_preset(spec) == 'mini'
    assert image_sizes.matching_preset(dict(spec, quality=81)) == image_sizes.CUSTOM
    odd = image_sizes.normalize({'width_px': 'x', 'trim': 'a4', 'format': 'gif', 'quality': 500})
    assert odd['trim'] == 'ffg' and odd['format'] == 'png' and odd['quality'] == 100


def test_old_setups_without_bleed_get_none():
    spec = image_sizes.spec_from_settings({'size_label': 'FFG 726×1039 px (Default)', 'bleed': False})
    assert spec['bleed_preset'] == 'none' and spec['bleed'] == [0, 0]
    spec = image_sizes.spec_from_settings({'size': {'preset': 'print_ffg'}, 'bleed': False})
    assert spec['bleed'] == [0, 0]
    assert image_sizes.spec_from_settings({'size': {'preset': 'print_ffg'}})['bleed'] == [71, 71]


def test_print_presets_are_jpeg_95():
    for key in ('print_ffg', 'print_mpc'):
        spec = image_sizes.preset_spec(key)
        assert (spec['format'], spec['quality']) == ('jpeg', 95)


@pytest.mark.parametrize('preset, at_full, at_half', [
    ('ffg', [71, 71], [36, 36]), ('mpc', [72, 72], [36, 36]),
    ('full', [72, 72], [36, 36]), ('none', [0, 0], [0, 0]),
])
def test_bleed_presets_follow_the_width(preset, at_full, at_half):
    spec = {'width_px': 1453, 'trim': 'ffg', 'bleed_preset': preset}
    assert image_sizes.normalize(spec)['bleed'] == at_full
    assert image_sizes.normalize(dict(spec, width_px=726))['bleed'] == at_half


def test_custom_bleed_keeps_its_numbers():
    spec = image_sizes.normalize({'width_px': 726, 'trim': 'ffg', 'bleed_preset': 'custom', 'bleed': [20, 30]})
    assert spec['bleed'] == [20, 30]
    assert image_sizes.output_size(spec) == (726 + 40, 1039 + 60)
    # numbers that are a preset's are recognised as it
    assert image_sizes.matching_bleed_preset(dict(spec, bleed=[36, 36])) == 'ffg'
    assert image_sizes.matching_bleed_preset(spec) == image_sizes.CUSTOM
    # only numbers: custom
    assert image_sizes.normalize({'width_px': 726, 'bleed': [5, 6]})['bleed_preset'] == image_sizes.CUSTOM


@pytest.mark.parametrize('trim, limit', [('ffg', [95, 82]), ('mtg', [72, 82]), ('full', [72, 72])])
def test_max_bleed_is_what_the_template_canvas_has(trim, limit):
    spec = image_sizes.normalize({'width_px': image_sizes.TRIM_WIDTHS[trim], 'trim': trim, 'bleed_preset': 'none'})
    assert image_sizes.max_bleed(spec) == limit
    assert image_sizes.problem(dict(spec, bleed_preset='custom', bleed=limit)) is None
    too_much = image_sizes.problem(dict(spec, bleed_preset='custom', bleed=[limit[0], limit[1] + 1]))
    assert too_much and str(limit[0]) in too_much


def test_every_preset_fits():
    for key in image_sizes.PRESETS:
        assert image_sizes.problem(image_sizes.preset_spec(key)) is None, key


@pytest.mark.parametrize('orientation', ['vertical', 'horizontal'])
@pytest.mark.parametrize('spec', [
    {'preset': 'print_ffg'}, {'preset': 'print_mpc'}, {'preset': 'photoshop'}, {'preset': 'proof'},
    {'width_px': 726, 'trim': 'ffg', 'bleed_preset': 'custom', 'bleed': [95 // 2, 10]},
    {'width_px': 1000, 'trim': 'mtg', 'bleed_preset': 'custom', 'bleed': [0, 40]},
])
def test_the_renderer_cuts_the_bleed_asked_for(defaults, load_project, orientation, spec):
    from conftest import card_data, project_data
    from shoggoth.renderer.card_renderer import CardRenderer
    defaults('plain', {'card_type': 'asset'})
    project = load_project(project_data(cards=[card_data('c1', front={'type': 'plain', 'orientation': orientation})]))
    card = project.get_card('c1')
    spec = image_sizes.normalize(spec)
    size = image_sizes.render_size(spec)
    renderer = CardRenderer()
    expected = image_sizes.output_size(spec)
    cut = image_sizes.output_size(spec, bleed=False)
    if orientation == 'horizontal':
        expected, cut = expected[::-1], cut[::-1]
    assert renderer.render_card_side(card, card.front, include_bleed=True, **size).size == expected
    assert renderer.render_card_side(card, card.front, include_bleed=False, **size).size == cut


def test_a_size_without_bleed_preset_gets_its_presets_or_its_cuts():
    assert image_sizes.normalize({'preset': 'print_ffg', 'width_px': 1453, 'trim': 'ffg'})['bleed'] == [71, 71]
    assert image_sizes.normalize({'preset': 'custom', 'width_px': 1500, 'trim': 'full'})['bleed'] == [72, 72]
