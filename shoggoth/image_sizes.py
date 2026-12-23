"""
Image sizes for exports and the preview: a custom resolution, with presets
for common uses that fill it in.

A size *spec* is what settings and export setups store:

    {'preset': 'print_ffg' | ... | 'custom',
     'width_px': 1453,        # width of the cut card, without bleed
     'trim': 'ffg' | 'mtg' | 'full',
     'bleed_preset': 'ffg' | 'mpc' | 'full' | 'none' | 'custom',
     'bleed': [71, 71],       # px added on each side: left/right, top/bottom
     'format': 'jpeg', 'quality': 95}       # (exports only)

`width_px`, `trim` and `bleed` decide the pixels; `preset` only records which
preset the values came from, for the UI. A bleed preset's pixels follow the
width (they are stored, but recomputed from the preset); only a custom bleed
keeps its numbers. Bleed is measured on a vertical card: on a horizontal one
the first number is the top/bottom bleed. `render_size(spec)` turns a spec
into the keyword arguments `CardRenderer.render_card_side` takes.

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

# Bleed presets: px per side (left/right, top/bottom) at full resolution
# (render width 1500). FFG asks for 3 mm; print shops like MakePlayingCards
# for the canvas' own 72 px (their 1/8 inch, as near as the canvas allows),
# the same as the full template canvas; Shuffled Ink for 1/16 inch.
BLEED_PRESETS = {
    'ffg': {'label': 'FFG', 'px': (71, 71)},
    'mpc': {'label': 'MPC', 'px': (72, 72)},
    'full': {'label': 'Full', 'px': (72, 72)},
    # 1/16 inch: 63.5 mm across 1500 px is 600 dpi
    'shuffled_ink': {'label': 'Shuffled Ink', 'px': (38, 38)},
    'none': {'label': 'None', 'px': (0, 0)},
}
# The bleed the template canvas has around the 1500 x 2100 card, at full
# resolution: no bleed can reach past it.
CANVAS_BLEED = 72

# key -> preset. 'scale' is the share of full resolution, 'bleed' its bleed
# preset.
PRESETS = {
    'print_ffg': {'label': 'Print, FFG format', 'scale': 1, 'trim': 'ffg', 'format': 'jpeg', 'quality': 95,
                  'use': 'Full resolution with bleed, cut to the size of official cards (61.5 × 88 mm).',
                  'bleed': 'ffg'},
    'print_mpc': {'label': 'Print, MPC format', 'scale': 1, 'trim': 'mtg', 'format': 'jpeg', 'quality': 95,
                  'use': 'Full resolution with bleed, in the slightly wider size most print shops '
                         'such as MakePlayingCards use (63.5 × 88 mm).',
                  'bleed': 'mpc'},
    'mpc_extension': {'label': 'MPC Chrome extension', 'scale': 1, 'trim': 'mtg', 'format': 'png', 'quality': 100,
                      'use': 'Lossless PNG for the MPC Chrome extension, which fills a MakePlayingCards '
                             'order from a folder of images: MPC size (1500 × 2079 px cut) with bleed.',
                      'bleed': 'mpc'},
    'proof': {'label': 'Proof read', 'scale': 0.5, 'trim': 'ffg', 'format': 'jpeg', 'quality': 80,
              'use': 'Half resolution without bleed: sharp enough to read and check, small enough to send around.',
              'bleed': 'none'},
    'tts': {'label': 'Tabletop Simulator', 'scale': 1, 'trim': 'full', 'format': 'webp', 'quality': 80,
            'use': 'What the Tabletop Simulator export uses: the full card without bleed.',
            'bleed': 'none'},
    'mini': {'label': 'Mini', 'scale': 0.25, 'trim': 'ffg', 'format': 'jpeg', 'quality': 80,
             'use': 'Quarter resolution without bleed, for thumbnails, web pages and chat.',
             'bleed': 'none'},
    'photoshop': {'label': 'Photoshop', 'scale': 1, 'trim': 'full', 'format': 'png', 'quality': 100,
                  'use': 'Lossless PNG of the full template canvas with bleed (1644 × 2244 px), '
                         'for editing in an image editor.',
                  'bleed': 'full'},
}
CUSTOM = 'custom'

DEFAULT_EXPORT_PRESET = 'proof'
DEFAULT_PREVIEW_PRESET = 'print_ffg'

MIN_WIDTH, MAX_WIDTH = 50, 6000


def preset_label(key):
    return tr(PRESETS[key]['label']) if key in PRESETS else tr('Custom')


def bleed_preset_label(key):
    return tr(BLEED_PRESETS[key]['label']) if key in BLEED_PRESETS else tr('Custom')


def default_bleed_preset(trim):
    """ The bleed that goes with a cut, for exports with no bleed setting of
        their own (PDF layouts). """
    return {'ffg': 'ffg', 'mtg': 'mpc'}.get(trim, 'full')


def preset_spec(key):
    """ The spec a preset stands for. """
    preset = PRESETS[key]
    spec = {'preset': key, 'width_px': round(TRIM_WIDTHS[preset['trim']] * preset['scale']),
            'trim': preset['trim'], 'bleed_preset': preset['bleed'],
            'format': preset['format'], 'quality': preset['quality']}
    spec['bleed'] = bleed_px(spec)
    return spec


def _scale(width_px, trim):
    """ Render scale (render width / 1500) for a cut width: the smallest whose
        cut is at least width_px (the renderer rounds the cut width down). """
    trim_width = TRIM_WIDTHS[trim]
    width = round(1500 * width_px / trim_width)
    while int(trim_width * width / 1500) < width_px:
        width += 1
    return width / 1500


def bleed_px(spec):
    """ [left/right, top/bottom] bleed in output px: the bleed preset's,
        scaled to the width, or the spec's own numbers for a custom bleed. """
    key = spec.get('bleed_preset')
    if key in BLEED_PRESETS:
        scale = _scale(spec['width_px'], spec['trim'])
        return [round(px * scale) for px in BLEED_PRESETS[key]['px']]
    return [int(px) for px in spec['bleed']]


def max_bleed(spec):
    """ [left/right, top/bottom]: the most bleed the template canvas can give
        at this width and cut. Past it there is no card image left. """
    scale = _scale(spec['width_px'], spec['trim'])
    canvas = round(CANVAS_BLEED * scale)
    cut_width = int(TRIM_WIDTHS[spec['trim']] * scale)
    cut_height = int(TRIM_HEIGHTS[spec['trim']] * scale)
    return [(int(1500 * scale) + 2 * canvas - cut_width) // 2,
            (int(2100 * scale) + 2 * canvas - cut_height) // 2]


def problem(spec):
    """ A message saying why spec can't be exported, or None. """
    spec = normalize(spec)
    limit = max_bleed(spec)
    if any(b > m for b, m in zip(spec['bleed'], limit)):
        return tr("Too much bleed: at this width and cut the card has at most {x} × {y} px "
                  "of bleed (left/right × top/bottom). Lower the bleed or pick a wider cut."
                  ).format(x=limit[0], y=limit[1])
    return None


def has_bleed(spec):
    return any(normalize(spec)['bleed'])


def _parse_bleed(value):
    if isinstance(value, (int, float)):
        value = [value, value]
    try:
        x, y = (max(0, int(v)) for v in value)
        return [x, y]
    except (TypeError, ValueError):
        return None


def normalize(spec, default=DEFAULT_EXPORT_PRESET):
    """ A complete, valid spec from a stored (maybe partial or old) one. """
    result = preset_spec(default)
    spec = dict(spec or {})
    if spec.get('preset') in PRESETS and 'width_px' not in spec:
        result.update(preset_spec(spec['preset']))
    for key in ('preset', 'width_px', 'trim', 'bleed_preset', 'format', 'quality'):
        if spec.get(key) is not None:
            result[key] = spec[key]
    if result['trim'] not in TRIMS:
        result['trim'] = 'ffg'
    try:
        result['width_px'] = max(MIN_WIDTH, min(MAX_WIDTH, int(result['width_px'])))
    except (TypeError, ValueError):
        result['width_px'] = preset_spec(default)['width_px']
    bleed = _parse_bleed(spec.get('bleed'))
    if spec.get('bleed_preset') is None:
        if bleed is not None:
            result['bleed_preset'] = CUSTOM     # only numbers given
        elif spec.get('preset') in PRESETS:
            result['bleed_preset'] = PRESETS[spec['preset']]['bleed']
        else:
            result['bleed_preset'] = default_bleed_preset(result['trim'])
    if result['bleed_preset'] not in BLEED_PRESETS:
        if bleed is None:
            result['bleed_preset'] = default_bleed_preset(result['trim'])
        else:
            result['bleed_preset'] = CUSTOM
            result['bleed'] = bleed
    result['bleed'] = bleed_px(result)
    if result['format'] not in FORMATS:
        result['format'] = 'png'
    try:
        result['quality'] = max(1, min(100, int(result['quality'])))
    except (TypeError, ValueError):
        result['quality'] = 95
    if result['preset'] not in PRESETS:
        result['preset'] = CUSTOM
    return result


_MATCHED = ('width_px', 'trim', 'bleed_preset', 'format', 'quality')


def matching_preset(spec, keys=_MATCHED):
    """ The preset whose values spec has (format and quality included), or CUSTOM. """
    for key in PRESETS:
        expected = preset_spec(key)
        if all(spec.get(k) == expected[k] for k in keys):
            return key
    return CUSTOM


def matching_bleed_preset(spec):
    """ The bleed preset giving spec's bleed numbers at its width, or CUSTOM. """
    for key in BLEED_PRESETS:
        if bleed_px(dict(spec, bleed_preset=key)) == list(spec['bleed']):
            return key
    return CUSTOM


def render_size(spec):
    """ The size keyword arguments render_card_side takes, for a spec. """
    spec = normalize(spec)
    scale = _scale(spec['width_px'], spec['trim'])
    width = round(1500 * scale)
    return {'width': width, 'height': round(2100 * scale), 'bleed': tuple(spec['bleed']),
            'trim': None if spec['trim'] == 'full' else spec['trim']}


def output_size(spec, bleed=True):
    """ (width, height) in px of a vertical standard card exported with spec. """
    spec = normalize(spec)
    scale = _scale(spec['width_px'], spec['trim'])
    width = int(TRIM_WIDTHS[spec['trim']] * scale)
    height = int(TRIM_HEIGHTS[spec['trim']] * scale)
    if bleed:
        width, height = width + 2 * spec['bleed'][0], height + 2 * spec['bleed'][1]
    return width, height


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


def from_legacy_label(label, format=None, quality=None, bleed=True):
    """ A spec for an export setup saved with an old `size_label`; `bleed`
        is the old include-bleed option. """
    for old_label, trim, width in LEGACY_SIZES:
        if old_label == label:
            spec = {'preset': CUSTOM, 'width_px': width, 'trim': trim,
                    'bleed_preset': 'ffg' if bleed else 'none',
                    'format': format or 'png', 'quality': quality if quality is not None else 95}
            spec['preset'] = matching_preset(spec)
            return normalize(spec)
    return None


def from_legacy_index(index, format=None, quality=None, bleed=True):
    """ A spec for the old `export_size`/`preview_resolution` index settings. """
    if isinstance(index, int) and 0 <= index < len(LEGACY_SIZES):
        return from_legacy_label(LEGACY_SIZES[index][0], format, quality, bleed)
    return None


def spec_from_settings(settings, default=DEFAULT_EXPORT_PRESET):
    """ The spec of an export entry's settings dict: its `size` if it has one,
        else converted from an older `size_label` + format + quality. An
        older entry's include-bleed option (`bleed`) off means no bleed. """
    bleed = settings.get('bleed', True) is not False
    size = settings.get('size')
    if isinstance(size, dict):
        if not bleed and 'bleed_preset' not in size:
            size = dict(size, bleed_preset='none')
        return normalize(size, default)
    legacy = from_legacy_label(settings.get('size_label'), settings.get('format'), settings.get('quality'), bleed)
    if legacy:
        return legacy
    spec = preset_spec(default)
    for key in ('format', 'quality'):
        if settings.get(key) is not None:
            spec[key] = settings[key]
    if not bleed:
        spec['bleed_preset'] = 'none'
    spec['preset'] = matching_preset(spec)
    return normalize(spec, default)


# ── The app settings (SettingsManager) ───────────────────────────────────────

def _config_spec(config, prefix, legacy_key, default, format=None, quality=None, bleed=True):
    width = config.get('Shoggoth', f'{prefix}_width_px', None)
    if width in (None, ''):
        index = config.getint('Shoggoth', legacy_key, -1)
        legacy = from_legacy_index(index, format, quality, bleed)
        if legacy:
            return legacy
        spec = preset_spec(default)
        if format:
            spec['format'] = format
        if quality is not None:
            spec['quality'] = quality
        if not bleed:
            spec['bleed_preset'] = 'none'
        return normalize(spec, default)
    bleed_preset = config.get('Shoggoth', f'{prefix}_bleed_preset', None) or None
    if bleed_preset is None and not bleed:
        bleed_preset = 'none'
    return normalize({'preset': config.get('Shoggoth', f'{prefix}_preset', CUSTOM), 'width_px': width,
                      'trim': config.get('Shoggoth', f'{prefix}_trim', 'ffg'),
                      'bleed_preset': bleed_preset,
                      'bleed': [config.get('Shoggoth', f'{prefix}_bleed_x', None),
                                config.get('Shoggoth', f'{prefix}_bleed_y', None)]
                      if bleed_preset == CUSTOM else None,
                      'format': format, 'quality': quality}, default)


def export_spec(config):
    """ The quick exports' size spec (File -> Settings -> Export). """
    return _config_spec(config, 'export_size', 'export_size', DEFAULT_EXPORT_PRESET,
                        config.get('Shoggoth', 'export_format', None),
                        config.getint('Shoggoth', 'export_quality', 95),
                        config.getboolean('Shoggoth', 'export_bleed', True))


def preview_spec(config):
    """ The preview's size spec (File -> Settings -> Display). Only its
        width counts: the preview dock decides the cut, and the bleed is
        the one that goes with it. """
    spec = _config_spec(config, 'preview_size', 'preview_resolution', DEFAULT_PREVIEW_PRESET)
    return normalize(dict(spec, trim='ffg', bleed_preset='ffg'))


def preview_render_size(spec, trim):
    """ render_size for the preview, cut to the preview dock's `trim`
        ('ffg', 'mtg' or None for the full canvas). """
    key = {'ffg': 'ffg', 'mtg': 'mtg'}.get(trim, 'full')
    size = render_size(normalize(dict(spec, trim='ffg', bleed_preset=default_bleed_preset(key))))
    return dict(size, trim=trim)


PREVIEW_PRESETS = ('print_ffg', 'proof', 'mini')


def save_spec(config, prefix, spec):
    """ prefix: 'export_size' or 'preview_size'. """
    config.set('Shoggoth', f'{prefix}_preset', spec['preset'])
    config.set('Shoggoth', f'{prefix}_width_px', spec['width_px'])
    config.set('Shoggoth', f'{prefix}_trim', spec['trim'])
    if prefix == 'export_size':
        config.set('Shoggoth', f'{prefix}_bleed_preset', spec['bleed_preset'])
        config.set('Shoggoth', f'{prefix}_bleed_x', spec['bleed'][0])
        config.set('Shoggoth', f'{prefix}_bleed_y', spec['bleed'][1])
        config.set('Shoggoth', 'export_format', spec['format'])
        config.set('Shoggoth', 'export_quality', spec['quality'])
