"""Export/preview image sizes: presets, custom widths, and old settings."""
import pytest

from shoggoth import image_sizes
from shoggoth.renderer.card_renderer import trim_dimensions

OLD_SIZES = [  # what Shoggoth offered before, label -> render size
    ('FFG 1453×2079 px', {'width': 1500, 'bleed': 71, 'trim': 'ffg'}),
    ('FFG 726×1039 px (Default)', {'width': 750, 'bleed': 36, 'trim': 'ffg'}),
    ('FFG 363×519 px', {'width': 375, 'bleed': 18, 'trim': 'ffg'}),
    ('MTG 1500×2079 px', {'width': 1500, 'bleed': 71, 'trim': 'mtg'}),
    ('MTG 750×1039 px', {'width': 750, 'bleed': 36, 'trim': 'mtg'}),
    ('MTG 375×519 px', {'width': 375, 'bleed': 18, 'trim': 'mtg'}),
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
    ('print_mpc', (1642, 2221)),
    ('proof', (798, 1111)),
    ('mini', (399, 555)),
    ('photoshop', (1644, 2244)),
])
def test_presets(key, pixels):
    assert image_sizes.output_size(image_sizes.preset_spec(key)) == pixels


def test_tts_preset_is_what_the_tts_export_renders():
    from shoggoth.tts_lib import TTS_IMAGE_FORMAT, TTS_IMAGE_QUALITY, TTS_IMAGE_SIZE
    spec = image_sizes.preset_spec('tts')
    size = image_sizes.render_size(spec)
    assert {k: size[k] for k in ('width', 'bleed', 'trim')} == {k: TTS_IMAGE_SIZE[k] for k in ('width', 'bleed', 'trim')}
    assert (spec['format'], spec['quality']) == (TTS_IMAGE_FORMAT, TTS_IMAGE_QUALITY)
    assert image_sizes.PRESETS['tts']['bleed'] is False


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
