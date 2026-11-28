"""Box and pack covers: the textures of the boxes Tabletop Simulator shows
for a project (a campaign box) and for each encounter set (a scenario pack).

Taken from the Strange Eons AHLCG plugin's Box Cover / Pack Cover
components, so they fit SCED's box models (see `tts_lib`): the illustration
painted into its area, a tintable frame on top, then the template and the
name.

Stored as plain dicts, `project.data['box_cover']` and
`encounter_set.data['pack_cover']`:

    illustration                image path or URL
    illustration_scale          image px -> texture px; unset = fill the area
    illustration_pan_x / _y     the image's top left on the texture, texture px
                                (as a card's pan); unset = centred in the area
    illustration_bottom(_...)   box only: the box's bottom, same keys
    tint                        [hue degrees, saturation, brightness], as SE
    title                       text drawn on it; unset = the element's name

What a cover doesn't set comes from elsewhere: a box's illustration is the
project's cover art (`meta.banner_url`), its bottom shows the same image
(placed on its own), and a pack's tint is the box's.
"""
from __future__ import annotations

import colorsys
from dataclasses import dataclass, field

from PIL import Image

from shoggoth.files import template_dir

NO_TINT = [0.0, 1.0, 1.0]
DEFAULT_TEXTURE = 'tts/default_texture.jpg'


@dataclass(frozen=True)
class CoverLayout:
    size: tuple[int, int]
    template: str
    tintable: str
    tint_region: tuple[int, int, int, int]
    # illustration key -> the area it fills
    areas: dict[str, tuple[int, int, int, int]] = field(default_factory=dict)
    name_region: tuple[int, int, int, int] = (0, 0, 0, 0)
    name_size: int = 80


# Regions from the SE plugin's AHLCG-PackCover/-BoxCover.settings
LAYOUTS = {
    'pack': CoverLayout(
        size=(2400, 1800),
        template='tts/pack_cover.png',
        tintable='tts/pack_cover_tintable.png',
        tint_region=(0, 0, 2400, 1800),
        areas={'illustration': (410, 666, 750, 650)},
        name_region=(428, 1347, 716, 94),
        name_size=80,
    ),
    'box': CoverLayout(
        size=(2500, 1250),
        template='tts/box_cover.png',
        tintable='tts/box_cover_tintable.png',
        tint_region=(420, 420, 781, 783),
        areas={
            'illustration': (420, 733, 781, 347),
            'illustration_bottom': (1630, 420, 785, 785),
        },
        name_region=(425, 1110, 767, 53),
        name_size=50,
    ),
}

def available() -> bool:
    """Whether the asset pack has the cover templates (older packs don't)."""
    return all(
        (template_dir / name).is_file()
        for layout in LAYOUTS.values()
        for name in (layout.template, layout.tintable)
    ) and (template_dir / DEFAULT_TEXTURE).is_file()


def _cover(element, key) -> dict:
    return element.data.get(key) or {}


def box_cover(project) -> dict:
    """The box cover with everything it inherits filled in."""
    cover = dict(_cover(project, 'box_cover'))
    if not cover.get('illustration'):
        banner = project.get_meta('banner_url')
        if banner:
            cover['illustration'] = banner
    if not cover.get('illustration_bottom') and cover.get('illustration'):
        # the image only: the placement belongs to the other area
        cover['illustration_bottom'] = cover['illustration']
    cover.setdefault('tint', NO_TINT)
    cover['title'] = cover.get('title') or project.name
    return cover


def pack_cover(encounter_set) -> dict:
    """The pack cover with everything it inherits filled in."""
    cover = dict(_cover(encounter_set, 'pack_cover'))
    if not cover.get('tint'):
        cover['tint'] = box_cover(encounter_set.project)['tint']
    cover['title'] = cover.get('title') or encounter_set.name
    return cover


def parse_tint(value) -> list[float]:
    """[hue degrees, saturation, brightness]; anything unreadable is no tint."""
    try:
        hue, saturation, brightness = (float(v) for v in value)
    except (TypeError, ValueError):
        return list(NO_TINT)
    return [hue, max(0.0, saturation), max(0.0, brightness)]


def tint_image(image: Image.Image, tint) -> Image.Image:
    """Strange Eons' TintFilter: shift the hue, multiply saturation and
    brightness (each capped at 1), keep alpha."""
    hue, saturation, brightness = parse_tint(tint)
    if abs(hue) < 0.5 and abs(saturation - 1) < 0.002 and abs(brightness - 1) < 0.002:
        return image
    image = image.convert('RGBA')
    alpha = image.getchannel('A')
    h, s, v = image.convert('RGB').convert('HSV').split()
    shift = round(hue / 360 * 256) % 256
    h = h.point(lambda x: (x + shift) % 256)
    s = s.point(lambda x: min(255, round(x * saturation)))
    v = v.point(lambda x: min(255, round(x * brightness)))
    tinted = Image.merge('HSV', (h, s, v)).convert('RGBA')
    tinted.putalpha(alpha)
    return tinted


def tint_color(tint) -> str:
    """What the tint does to the tintable frame's red, for swatches."""
    hue, saturation, brightness = parse_tint(tint)
    r, g, b = colorsys.hsv_to_rgb(
        (hue / 360) % 1.0, min(1.0, 0.85 * saturation), min(1.0, 0.45 * brightness)
    )
    return f'#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}'


def _number(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _paint_illustration(canvas, renderer, project, cover, key, area):
    x, y, width, height = area
    path = None
    if cover.get(key):
        path = project.find_file(cover[key])
    pan_x = pan_y = scale = None
    if path is None:
        path = template_dir / DEFAULT_TEXTURE
    else:
        scale = _number(cover.get(f'{key}_scale'))
        pan_x = _number(cover.get(f'{key}_pan_x'))
        pan_y = _number(cover.get(f'{key}_pan_y'))

    dims = renderer.get_illustration_cached(path)
    if not scale or scale <= 0:
        scale = max(width / dims.width, height / dims.height)
    size = (max(1, round(dims.width * scale)), max(1, round(dims.height * scale)))
    image = renderer.get_illustration_resized_cached(path, size).convert('RGBA')

    left = round(x + (width - size[0]) / 2 if pan_x is None else pan_x)
    top = round(y + (height - size[1]) / 2 if pan_y is None else pan_y)
    # cut to the area: the parts outside it would show on other box sides
    crop = (x - left, y - top, x - left + width, y - top + height)
    image = image.crop(crop)
    canvas.alpha_composite(image, (x, y))


def render_cover(kind: str, cover: dict, project, renderer) -> Image.Image:
    """The texture for a resolved cover (`box_cover`/`pack_cover`), RGB at
    the size SCED's model expects."""
    layout = LAYOUTS[kind]
    canvas = Image.new('RGBA', layout.size, (0, 0, 0, 255))

    for key, area in layout.areas.items():
        _paint_illustration(canvas, renderer, project, cover, key, area)

    x, y, width, height = layout.tint_region
    tintable = renderer.get_resized_cached(template_dir / layout.tintable, (width, height))
    tinted = tint_image(tintable, cover.get('tint'))
    canvas.alpha_composite(tinted.convert('RGBA'), (x, y))

    template = renderer.get_resized_cached(template_dir / layout.template, layout.size)
    canvas.alpha_composite(template.convert('RGBA'))

    title = cover.get('title')
    if title:
        from shoggoth.renderer.card_renderer import Region
        x, y, width, height = layout.name_region
        renderer.rich_text.render_text(
            canvas, str(title), Region({'x': x, 'y': y, 'width': width, 'height': height}),
            font='title', font_size=layout.name_size, min_font_size=layout.name_size // 3,
            fill='#ffffff', alignment='center', valignment='middle', project=project,
        )
    return canvas.convert('RGB')


def render_box_cover(project, renderer) -> Image.Image:
    return render_cover('box', box_cover(project), project, renderer)


def render_pack_cover(encounter_set, renderer) -> Image.Image:
    return render_cover('pack', pack_cover(encounter_set), encounter_set.project, renderer)
