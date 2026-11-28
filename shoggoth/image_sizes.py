"""
Image sizes for exports and the preview: a custom resolution, with presets
for common uses that fill it in.

A size *spec* is what settings and export setups store:

    {'preset': 'print_ffg' | ... | 'custom',
     'width_px': 1453,        # width of the cut card, without bleed
     'trim': 'ffg' | 'mtg' | 'full',
     'format': 'jpeg', 'quality': 95}       # (exports only)

`width_px` and `trim` decide the pixels; `preset` only records which preset
the values came from, for the UI. `render_size(spec)` turns it into the
keyword arguments `CardRenderer.render_card_side` takes.

TTS and arkham.build exports don't use this: their platforms decide.

No Qt in here.
"""
from shoggoth.i18n import tr

# Pixel size of the cut card at full resolution (render width 1500), per trim
# -- the same numbers as renderer.card_renderer.TRIM_SIZES, plus the full,
# uncut template canvas.
TRIM_WIDTHS = {'ffg': 1453, 'mtg': 1500, 'full': 1500}
TRIM_HEIGHTS = {'ffg': 2079, 'mtg': 2079, 'full': 2100}
TRIMS = ('ffg', 'mtg', 'full')

FORMATS = ('png', 'jpeg', 'webp')

# key -> preset. 'scale' is the share of full resolution; 'bleed' (when
# present) is what the preset sets the bleed option to.
PRESETS = {
    'print_ffg': {'label': 'Print, FFG format', 'scale': 1, 'trim': 'ffg', 'format': 'jpeg', 'quality': 95,
                  'use': 'Full resolution with bleed, cut to the size of official cards (61.5 × 88 mm).',
                  'bleed': True},
    'print_mpc': {'label': 'Print, MPC format', 'scale': 1, 'trim': 'mtg', 'format': 'jpeg', 'quality': 95,
                  'use': 'Full resolution with bleed, in the slightly wider size most print shops '
                         'such as MakePlayingCards use (63.5 × 88 mm).',
                  'bleed': True},
    'proof': {'label': 'Proof read', 'scale': 0.5, 'trim': 'ffg', 'format': 'jpeg', 'quality': 80,
              'use': 'Half resolution: sharp enough to read and check, small enough to send around.'},
    'tts': {'label': 'Tabletop Simulator', 'scale': 1, 'trim': 'full', 'format': 'webp', 'quality': 80,
            'use': 'What the Tabletop Simulator export uses: the full card without bleed.',
            'bleed': False},
    'mini': {'label': 'Mini', 'scale': 0.25, 'trim': 'ffg', 'format': 'jpeg', 'quality': 80,
             'use': 'Quarter resolution, for thumbnails, web pages and chat.'},
    'photoshop': {'label': 'Photoshop', 'scale': 1, 'trim': 'full', 'format': 'png', 'quality': 100,
                  'use': 'Lossless PNG of the full template canvas with bleed (1644 × 2244 px), '
                         'for editing in an image editor.',
                  'bleed': True},
}
CUSTOM = 'custom'

DEFAULT_EXPORT_PRESET = 'proof'
DEFAULT_PREVIEW_PRESET = 'print_ffg'

MIN_WIDTH, MAX_WIDTH = 50, 6000


def preset_label(key):
    return tr(PRESETS[key]['label']) if key in PRESETS else tr('Custom')


def preset_spec(key):
    """ The spec a preset stands for. """
    preset = PRESETS[key]
    return {'preset': key, 'width_px': round(TRIM_WIDTHS[preset['trim']] * preset['scale']),
            'trim': preset['trim'], 'format': preset['format'], 'quality': preset['quality']}


def normalize(spec, default=DEFAULT_EXPORT_PRESET):
    """ A complete, valid spec from a stored (maybe partial or old) one. """
    result = preset_spec(default)
    spec = dict(spec or {})
    if spec.get('preset') in PRESETS and 'width_px' not in spec:
        result.update(preset_spec(spec['preset']))
    for key in ('preset', 'width_px', 'trim', 'format', 'quality'):
        if spec.get(key) is not None:
            result[key] = spec[key]
    if result['trim'] not in TRIMS:
        result['trim'] = 'ffg'
    try:
        result['width_px'] = max(MIN_WIDTH, min(MAX_WIDTH, int(result['width_px'])))
    except (TypeError, ValueError):
        result['width_px'] = preset_spec(default)['width_px']
    if result['format'] not in FORMATS:
        result['format'] = 'png'
    try:
        result['quality'] = max(1, min(100, int(result['quality'])))
    except (TypeError, ValueError):
        result['quality'] = 95
    if result['preset'] not in PRESETS:
        result['preset'] = CUSTOM
    return result


def matching_preset(spec):
    """ The preset whose values spec has (format and quality included), or CUSTOM. """
    for key in PRESETS:
        expected = preset_spec(key)
        if all(spec.get(k) == expected[k] for k in ('width_px', 'trim', 'format', 'quality')):
            return key
    return CUSTOM


def render_size(spec):
    """ The size keyword arguments render_card_side takes, for a spec. """
    spec = normalize(spec)
    trim_width = TRIM_WIDTHS[spec['trim']]
    width = round(1500 * spec['width_px'] / trim_width)
    while int(trim_width * width / 1500) < spec['width_px']:
        width += 1          # the renderer rounds the cut width down
    scale = width / 1500
    # bleed: 3 mm on a print trim, the canvas' own 72 px on the full canvas
    bleed = round((72 if spec['trim'] == 'full' else 71) * scale)
    return {'width': width, 'height': round(2100 * scale), 'bleed': bleed,
            'trim': None if spec['trim'] == 'full' else spec['trim']}


def output_size(spec, bleed=True):
    """ (width, height) in px of a vertical standard card exported with spec. """
    spec = normalize(spec)
    size = render_size(spec)
    scale = size['width'] / 1500
    width = int(TRIM_WIDTHS[spec['trim']] * scale)
    height = int(TRIM_HEIGHTS[spec['trim']] * scale)
    extra = 2 * size['bleed'] if bleed else 0
    return width + extra, height + extra


def describe(spec, bleed=True):
    width, height = output_size(spec, bleed)
    return f'{width} × {height} px'


# ── Older settings ───────────────────────────────────────────────────────────

# The fixed sizes Shoggoth offered before: (label, trim, width_px).
LEGACY_SIZES = [
    ('FFG 1453×2079 px', 'ffg', 1453),
    ('FFG 726×1039 px (Default)', 'ffg', 726),
    ('FFG 363×519 px', 'ffg', 363),
    ('MTG 1500×2079 px', 'mtg', 1500),
    ('MTG 750×1039 px', 'mtg', 750),
    ('MTG 375×519 px', 'mtg', 375),
]


def from_legacy_label(label, format=None, quality=None):
    """ A spec for an export setup saved with an old `size_label`. """
    for old_label, trim, width in LEGACY_SIZES:
        if old_label == label:
            spec = {'preset': CUSTOM, 'width_px': width, 'trim': trim,
                    'format': format or 'png', 'quality': quality if quality is not None else 95}
            spec['preset'] = matching_preset(spec)
            return normalize(spec)
    return None


def from_legacy_index(index, format=None, quality=None):
    """ A spec for the old `export_size`/`preview_resolution` index settings. """
    if isinstance(index, int) and 0 <= index < len(LEGACY_SIZES):
        return from_legacy_label(LEGACY_SIZES[index][0], format, quality)
    return None


def spec_from_settings(settings, default=DEFAULT_EXPORT_PRESET):
    """ The spec of an export entry's settings dict: its `size` if it has one,
        else converted from an older `size_label` + format + quality. """
    if isinstance(settings.get('size'), dict):
        return normalize(settings['size'], default)
    legacy = from_legacy_label(settings.get('size_label'), settings.get('format'), settings.get('quality'))
    if legacy:
        return legacy
    spec = preset_spec(default)
    for key in ('format', 'quality'):
        if settings.get(key) is not None:
            spec[key] = settings[key]
    spec['preset'] = matching_preset(spec)
    return normalize(spec, default)


# ── The app settings (SettingsManager) ───────────────────────────────────────

def _config_spec(config, prefix, legacy_key, default, format=None, quality=None):
    width = config.get('Shoggoth', f'{prefix}_width_px', None)
    if width in (None, ''):
        index = config.getint('Shoggoth', legacy_key, -1)
        legacy = from_legacy_index(index, format, quality)
        if legacy:
            return legacy
        spec = preset_spec(default)
        if format:
            spec['format'] = format
        if quality is not None:
            spec['quality'] = quality
        return normalize(spec, default)
    return normalize({'preset': config.get('Shoggoth', f'{prefix}_preset', CUSTOM), 'width_px': width,
                      'trim': config.get('Shoggoth', f'{prefix}_trim', 'ffg'),
                      'format': format, 'quality': quality}, default)


def export_spec(config):
    """ The quick exports' size spec (File -> Settings -> Export). """
    return _config_spec(config, 'export_size', 'export_size', DEFAULT_EXPORT_PRESET,
                        config.get('Shoggoth', 'export_format', None),
                        config.getint('Shoggoth', 'export_quality', 95))


def preview_spec(config):
    """ The preview's size spec (File -> Settings -> Display). Only its
        width counts: the preview dock decides the cut. """
    spec = _config_spec(config, 'preview_size', 'preview_resolution', DEFAULT_PREVIEW_PRESET)
    return dict(spec, trim='ffg') if spec['trim'] != 'ffg' else spec


PREVIEW_PRESETS = ('print_ffg', 'proof', 'mini')


def save_spec(config, prefix, spec):
    """ prefix: 'export_size' or 'preview_size'. """
    config.set('Shoggoth', f'{prefix}_preset', spec['preset'])
    config.set('Shoggoth', f'{prefix}_width_px', spec['width_px'])
    config.set('Shoggoth', f'{prefix}_trim', spec['trim'])
    if prefix == 'export_size':
        config.set('Shoggoth', 'export_format', spec['format'])
        config.set('Shoggoth', 'export_quality', spec['quality'])
