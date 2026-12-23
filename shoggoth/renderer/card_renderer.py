from PIL import Image, ImageOps, ImageDraw
import numpy as np
import threading
from collections import OrderedDict
from contextlib import contextmanager
from io import BytesIO
from shoggoth.renderer.richtext import RichTextRenderer
from shoggoth.card_translations import load_card_translations
from shoggoth.files import template_dir, overlay_dir, icon_dir, asset_dir, defaults_dir, path_key
from shoggoth.perf import perf
from shoggoth.util.shape_alpha import apply_shape_mask, se_edge_fade, subject_mask, FADE_FLAT
from shoggoth.util.class_icon import tint_icon
from pathlib import Path
import pyvips
import pypdfium2 as pdfium
import re
import logging

logging.getLogger('PIL').setLevel(logging.ERROR)
logging.getLogger('pillow').setLevel(logging.ERROR)
logger = logging.getLogger('shoggoth')

card_value_pattern = re.compile(r'(<:(.*?) (.+?)>)')
_ILLUS_LRU_MAXSIZE = 24
# Finished (masked/shaped/rotated) illustration layers; up to card size each.
_ILLUS_LAYER_LRU_MAXSIZE = 8
# "Natural" pixel size of a PDF page (page points are 1/72"). Only fixes what
# illustration_scale=1.0 means for PDFs; actual rasterization is done at the
# requested output size, so PDFs stay vector-sharp at any scale.
_PDF_DPI = 300


def _render_pdf_page(path, size):
    """Rasterize the first page of a PDF to an RGBA PIL image of exactly `size`."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        page = pdf[0]
        w_pts, h_pts = page.get_size()
        scale = max(size[0] / w_pts, size[1] / h_pts)
        image = page.render(scale=scale, fill_color=(255, 255, 255, 0)).to_pil().convert('RGBA')
    finally:
        pdf.close()
    if image.size != tuple(size):
        image = image.resize(size)
    return image


def _pdf_page_dims(path):
    """Pixel dimensions of the first PDF page at the reference _PDF_DPI."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        w_pts, h_pts = pdf[0].get_size()
    finally:
        pdf.close()
    return _ImgDims(round(w_pts / 72 * _PDF_DPI), round(h_pts / 72 * _PDF_DPI))


# Named card sizes ("card_size" in the type defaults): the template/region
# design canvas at full render resolution, sharing one px/mm density (this is
# a deliberately oversized reference canvas, not the true trim size -- see
# TRIM_SIZES below).
CARD_SIZES = {
    'standard': {'width': 1500, 'height': 2100},
    'mini': {'width': 1001, 'height': 1504},
}

# True physical trim sizes (px, no bleed) for 'standard' cards, at the same
# px/mm density as CARD_SIZES (1500px = 63.5mm): FFG's official cards trim to
# 61.5x88mm, the MTG trim (63.5x88mm) is the convention used by most
# third-party print vendors. Both are narrower/shorter than
# CARD_SIZES['standard'] (a legacy mismatch), so rather than rescale the
# template/region layout itself, render_card_side applies these as a centered
# crop of the rendered canvas -- the same technique already used for the
# bleed cutout.
#
# Tabletop Simulator is a separate case, NOT covered by either entry here:
# TTS requires the untrimmed CARD_SIZES canvas at an exact multiple of
# 750x1050 (e.g. 1500x2100), with no bleed -- pass trim=None (see below) to
# get that raw, uncropped size instead of picking a TRIM_SIZES entry.
TRIM_SIZES = {
    'ffg': {'width': 1453, 'height': 2079},
    'mtg': {'width': 1500, 'height': 2079},
}


def trim_dimensions(size):
    """The true (no-bleed) output pixel size a size dict will actually
    produce. size['width'] is the render-resolution driver render_card_side
    expects, not necessarily the final width -- the 'ffg' trim (see
    TRIM_SIZES) crops narrower than that. Use this instead of reading
    size['width']/size['height'] directly for user-facing display."""
    trim = size.get('trim', 'mtg')
    s = size['width'] / 1500
    if not trim:
        size_px = CARD_SIZES['standard']
    else:
        size_px = TRIM_SIZES[trim]
    return int(size_px['width'] * s), int(size_px['height'] * s)

DEFAULT_TEXT_FIELDS = [
    'cost', 'name', 'traits', 'text', 'subtitle', 'label', 'index',
    'attack', 'evade', 'health', 'stamina', 'sanity', 'victory',
    'clues', 'doom', 'shroud', 'willpower', 'intellect',
    'combat', 'agility', 'illustrator', 'copyright', 'collection',
    'collection_icon', 'collection_number', 'difficulty',
    'text1', 'text2', 'text3', 'chaos_extra', 'tracking',
]
DEFAULT_IMAGE_FIELDS = [
    'template', 'illustration'
]

# Base names of '<name>_region' keys owned by specialized renderers.
# Any other '<name>_region' marks <name> as a user-defined text field.
NON_TEXT_REGION_RE = re.compile(
    r'^(illustration|level|encounter_icon|collection_portrait_clip'
    r'|icons|icons_box|connection(_\d+)?|chaos|class_symbol_\d+'
    r'|damage\d+|horror\d+|slot_\d+|image\d+)$'
)


def discovered_text_fields(side):
    """ User-defined text fields: every '<name>_region' key on the face
        (card data, active variants, or defaults) whose base name isn't
        claimed by a specialized renderer or by another field's magic
        '_overlay' suffix.
    """
    for key in side.visible_keys():
        if not key.endswith('_region'):
            continue
        field = key[:-len('_region')]
        if field in DEFAULT_TEXT_FIELDS or field.endswith('_overlay'):
            continue
        if NON_TEXT_REGION_RE.match(field):
            continue
        yield field


class _ImgDims:
    """Minimal stand-in returned by get_illustration_cached — holds only dimensions."""
    __slots__ = ('width', 'height')

    def __init__(self, w, h):
        self.width = w
        self.height = h


def scale(x: int | None, s: float):
    if not x:
        return x
    return int(x * s)


class Region:
    x: int
    y: int
    width: int
    height: int

    def __init__(self, data, scale: float = 1.0):
        if not data:
            data = {}
        self.x = int(data.get('x', 0) * scale)
        self.y = int(data.get('y', 0) * scale)
        self.width = int(data.get('width', 0) * scale)
        self.height = int(data.get('height', 0) * scale)
        self.is_attached = bool(data.get('is_attached', False))
        self.attach_before = data.get('attach_before')
        self.attach_after = data.get('attach_after')

    @staticmethod
    def unscaled(data):
        return Region(data, scale=1.0)

    @property
    def size(self):
        return (self.width, self.height)

    @property
    def pos(self):
        return (self.x, self.y)

    @property
    def center(self):
        return {'x': self.x + self.width // 2, 'y': self.y + self.height // 2}

    def __bool__(self):
        return self.width > 0 and self.height > 0 or self.is_attached

    def __repr__(self):
        return f'<Region pos({self.x},{self.y}) size({self.width},{self.height})>'


class CardRenderer:
    """Renders card images based on card data"""

    # Standard card dimensions
    CARD_WIDTH = 750
    CARD_HEIGHT = 1050
    CARD_BLEED = 72

    def __init__(self, locale='en', hyphenation_enabled=True, french_punctuation=False):
        # Base paths
        self.assets_path = asset_dir
        self.templates_path = template_dir
        self.overlays_path = overlay_dir
        self.icons_path = icon_dir
        self.defaults_path = defaults_dir
        self.cache = {}
        self.resized_cache = {}
        self.card_wo_illus_cache = {}
        self._illus_dims_cache = {}      # path → _ImgDims; cheap, never evicted
        self._illus_resized_lru = OrderedDict()  # (path, size) → PIL Image; bounded LRU
        self._illus_layer_lru = OrderedDict()    # render inputs → (layer, pos, files); see render_illustration
        self._illus_layer_lock = threading.Lock()  # preview and thumbnail threads share it
        self._file_tracking = threading.local()  # per-thread sink, see track_files()
        self.translations = {}
        self.locale = locale
        self.mask_cache = {}
        self.set_locale(locale)

        # Initialize rich text renderer
        self.hyphenation_enabled = hyphenation_enabled
        self.french_punctuation = french_punctuation
        self.rich_text = RichTextRenderer(self, hyphenation_enabled=hyphenation_enabled,
                                           french_punctuation=french_punctuation)

    def set_locale(self, locale: str):
        """Update the card rendering language on the fly (e.g. project language
        override, or a menu change) by reloading the locale's translation file."""
        self.locale = locale
        self.translations = {}
        if locale:
            with perf.span('Load translation file'):
                self.translations = load_card_translations(locale)
        # Absent during __init__: the rich-text renderer is built afterwards
        # and reads the translations/locale itself.
        if hasattr(self, 'rich_text'):
            self.rich_text.set_locale(locale)
            self.card_wo_illus_cache = {}

    def set_hyphenation_enabled(self, enabled: bool):
        """Update hyphenation on the fly (e.g. when the user toggles the setting)."""
        self.hyphenation_enabled = enabled
        self.rich_text.hyphenation_enabled = enabled

    def set_french_punctuation(self, enabled: bool):
        """Update French punctuation spacing on the fly (e.g. when the user toggles the setting)."""
        self.french_punctuation = enabled
        self.rich_text.french_punctuation = enabled

    @contextmanager
    def track_files(self, listener):
        """Report every file this renderer reads, on the calling thread, to
        `listener(path_str)` while the block runs.

        The report fires on cache hits too, so a fresh listener always learns
        the full set of files a card depends on. Scoped to a thread (and to the
        block) so background renders of *other* cards (thumbnails, exports)
        don't leak into the listener. `listener` runs on the rendering thread
        and must be cheap and thread-safe.
        """
        previous = getattr(self._file_tracking, 'listener', None)
        self._file_tracking.listener = listener
        try:
            yield
        finally:
            self._file_tracking.listener = previous

    def notify_file_used(self, path):
        """Tell the active track_files() listener (if any) that `path` was used.
        Also called by the rich-text renderer for inline images and fonts."""
        listener = getattr(self._file_tracking, 'listener', None)
        if listener is not None and path:
            listener(str(path))

    def get_illustration_cached(self, path) -> _ImgDims:
        """Return illustration dimensions without decoding pixels.

        Only .width and .height are meaningful on the returned object.
        pyvips reads just the image header, so this is cheap even for large JPEGs.
        """
        self.notify_file_used(path)
        if path not in self._illus_dims_cache:
            with perf.span('Read illustration dims (header only)'):
                if str(path).lower().endswith('.pdf'):
                    self._illus_dims_cache[path] = _pdf_page_dims(path)
                else:
                    vips_image = pyvips.Image.new_from_file(str(path), revalidate=True)
                    self._illus_dims_cache[path] = _ImgDims(vips_image.width, vips_image.height)
        return self._illus_dims_cache[path]

    def get_illustration_resized_cached(self, path, size) -> Image.Image:
        """Return a resized illustration, using vips thumbnail for fast shrink-on-load.

        Results are kept in a bounded LRU (_ILLUS_LRU_MAXSIZE entries) so that
        repeated renders of the same illustration (e.g. multiple copies of a card)
        hit the cache while old entries are evicted to keep RAM bounded.
        Full-resolution illustrations are never stored in self.cache.
        """
        self.notify_file_used(path)
        if size[0] * size[1] > 24_000_000:
            raise Exception('image too big, dangerous')
        key = (path, size)
        if key in self._illus_resized_lru:
            self._illus_resized_lru.move_to_end(key)
            return self._illus_resized_lru[key]

        if str(path).lower().endswith('.pdf'):
            with perf.span('Render PDF page to bitmap'):
                image = _render_pdf_page(path, size)
        elif str(path).endswith('.svg'):
            with perf.span('Load+rasterize SVG (vips)'):
                vips_image = pyvips.Image.new_from_file(str(path), revalidate=True)
                svg_scale = size[0] / vips_image.width
                if svg_scale > (size[1] / vips_image.height):
                    svg_scale = size[1] / vips_image.height
                vips_image = pyvips.Image.new_from_file(str(path), scale=svg_scale, revalidate=True)
            with perf.span('Convert vips buffer to PIL'):
                image = Image.frombytes('RGBA', (vips_image.width, vips_image.height), vips_image.write_to_memory())
        else:
            # thumbnail() uses JPEG shrink-on-load: decodes at 1/2, 1/4 or 1/8
            # native resolution, so large photos are decoded at a fraction of
            # their full size before the final resize step.
            with perf.span('Load+shrink illustration from disk (vips thumbnail)'):
                vips_image = pyvips.Image.thumbnail(str(path), size[0], height=size[1], size='force')
            with perf.span('Convert vips buffer to PIL'):
                mode = 'RGBA' if vips_image.bands == 4 else 'RGB'
                image = Image.frombytes(mode, (vips_image.width, vips_image.height), vips_image.write_to_memory())

        self._illus_resized_lru[key] = image
        if len(self._illus_resized_lru) > _ILLUS_LRU_MAXSIZE:
            self._illus_resized_lru.popitem(last=False)
        return image

    def get_cached(self, path) -> Image.Image:
        self.notify_file_used(path)
        if path not in self.cache:
            if str(path).lower().endswith('.pdf'):
                with perf.span('Render PDF page to bitmap'):
                    dims = _pdf_page_dims(path)
                    self.cache[path] = _render_pdf_page(path, (dims.width, dims.height))
            else:
                with perf.span('Load template/overlay from disk (vips)'):
                    vips_image = pyvips.Image.new_from_file(str(path), revalidate=True)
                with perf.span('Convert vips buffer to PIL'):
                    bands = vips_image.bands
                    mode = 'RGBA' if bands == 4 else 'RGB'
                    self.cache[path] = Image.frombytes(mode, (vips_image.width, vips_image.height), vips_image.write_to_memory())
        return self.cache[path]

    def get_resized_cached(self, path, size) -> Image.Image:
        self.notify_file_used(path)
        if (path, size) not in self.resized_cache:
            if str(path).lower().endswith('.pdf'):
                with perf.span('Render PDF page to bitmap'):
                    self.resized_cache[(path, size)] = _render_pdf_page(path, size)
            elif str(path).lower().endswith('.svg'):
                with perf.span('Load+rasterize SVG (vips)'):
                    vips_image = pyvips.Image.new_from_file(str(path), revalidate=True)
                    svg_scale = min(size[0] / vips_image.width, size[1] / vips_image.height)
                    vips_image = pyvips.Image.new_from_file(str(path), scale=svg_scale, revalidate=True)
                with perf.span('Convert vips buffer to PIL'):
                    image = Image.frombytes(
                        'RGBA',
                        (vips_image.width, vips_image.height),
                        vips_image.write_to_memory()
                    )

                # Center the SVG inside the requested size
                result = Image.new('RGBA', size, (0, 0, 0, 0))
                x = (size[0] - image.width) // 2
                y = (size[1] - image.height) // 2
                result.paste(image, (x, y), image)

                self.resized_cache[(path, size)] = result
            else:
                img = self.get_cached(path)
                if img.size == size:
                    return img
                with perf.span('Resize cached template/overlay (PIL resize)'):
                    self.resized_cache[(path, size)] = img.resize(size)
        return self.resized_cache[(path, size)]

    def clear_asset_caches(self):
        """Drop all caches that hold data derived from on-disk assets.

        Called after a background asset update so the next render picks up
        updated fonts, icons, and templates without restarting.
        """
        self.rich_text.clear_caches()
        self.cache = {}
        self.resized_cache = {}
        self.card_wo_illus_cache = {}
        with self._illus_layer_lock:
            self._illus_layer_lru.clear()

    def clear_illustration_caches(self):
        """Drop cached illustration pixels so edited image files are re-read from disk."""
        self._illus_dims_cache.clear()
        self._illus_resized_lru.clear()
        with self._illus_layer_lock:
            self._illus_layer_lru.clear()

    def invalidate_cache(self, path=None):
        """Invalidate cached images.

        Args:
            path: If provided, invalidate only entries for this path.
                  If None, clear the entire cache.
        """
        if path:
            self.invalidate_files([path])
        else:
            self.clear_asset_caches()
            self.clear_illustration_caches()

    def invalidate_files(self, paths):
        """Drop everything cached from the given files (images, icons, fonts,
        cached card layers) so the next render re-reads them from disk."""
        keys = {path_key(p) for p in paths}
        if not keys:
            return
        if len(keys) > 50:
            # e.g. an asset-pack update: cheaper and safer to start over
            self.invalidate_cache()
            return

        def stale(cache_key):
            path = cache_key[0] if isinstance(cache_key, tuple) else cache_key
            return path_key(path) in keys

        for cache in (self.cache, self.resized_cache,
                      self._illus_dims_cache, self._illus_resized_lru):
            for cache_key in [k for k in cache if stale(k)]:
                del cache[cache_key]
        with self._illus_layer_lock:
            for cache_key, (_, _, used_files) in list(self._illus_layer_lru.items()):
                if any(path_key(f) in keys for f in used_files):
                    del self._illus_layer_lru[cache_key]
        self.card_wo_illus_cache = {}
        self.rich_text.invalidate_files(keys)

    def get_rounded_mask(self, size, radius):
        key = (size, radius)
        if key in self.mask_cache:
            return self.mask_cache[key]

        mask = Image.new("L", size, 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle(
            (0, 0, size[0] - 1, size[1] - 1),
            radius=radius,
            fill=255,
        )
        self.mask_cache[key] = mask
        return self.mask_cache[key]

    def add_rounded_corners(self, img, radius):
        img = img.convert("RGBA")
        img.putalpha(self.get_rounded_mask(img.size, radius))
        return img

    def get_thumbnail(self, card):
        """ Renders a low res version of the front of a card """
        image = self.render_card_side(
            card,
            card.front,
            include_bleed=False,
            width=375,
            height=519,
            bleed=18,
            rounded=True
        )
        return image

    def get_card_textures(self, card, size, bleed=True, format='jpeg', quality=80, show_regions=False, rounded=False):
        """Render both sides of a card"""
        import time
        t = time.time()
        perf.reset()
        with perf.span('render_card_side'):
            front = self.render_card_side(card, card.front, include_bleed=bleed, show_regions=show_regions, rounded=rounded, **size)
        print('render front in', time.time()-t)
        with perf.span('render_card_side'):
            back = self.render_card_side(card, card.back, include_bleed=bleed, show_regions=show_regions, rounded=rounded, **size)
        print('render back in', time.time()-t)
        if perf.enabled:
            print(perf.report(title='--- get_card_textures breakdown ---'))
        print('render card in', time.time()-t)
        return front, back

    @staticmethod
    def _filename_base(variant, filename_format, file_stems=None, index=0):
        """Return the base filename stem for a card variant. `file_stems` is
        export_naming.mpc_stems for the whole export (filename_format 'mpc');
        without it, or for a card it doesn't name, the card is named alone."""
        import re
        def safe(s):
            return re.sub(r'[^\w\-.]', '_', str(s)).lower()

        if filename_format == 'name':
            # 1_cardname_back.png
            return f'{variant.project_number}_{safe(variant.name)}_{{face}}.{{format}}'
        if filename_format == 'mpc':
            # 012 Flashlight-x2-a.png -- see shoggoth.export_naming
            key = (variant.id, index)
            if not file_stems or key not in file_stems:
                from shoggoth.export_naming import mpc_stems
                file_stems = mpc_stems([variant])
                key = (variant.id, 0)
            stem = file_stems[key].replace('{', '{{').replace('}', '}}')
            return f'{stem}-{{face_letter}}.{{format}}'
        if filename_format == 'order':
            # 001-card-a.png
            return '{order:03d}-card-{face_letter}.{format}'
        if filename_format == 'code_name':
            # bow_skl_001_back.png
            project_code = variant.project.get('code', '')
            if variant.encounter:
                enc_code = variant.encounter.get('code', '') or safe(variant.encounter.name)
                return f'{project_code}_{enc_code}_{variant.encounter_number}_{{face}}.{{format}}'
            return f'{project_code}_{variant.project_number}_{{face}}.{{format}}'
        # default
        # abcd-012345-abcde-02442_cardname_back_0.png
        return f'{variant.id}_{safe(variant.name)}_{{face}}_{{index}}.{{format}}'

    def export_card_images(self, card, folder, size, include_backs=False, bleed=True, format='png', quality=100, separate_versions=True, rotate=False, filename_format='id', number=0, text_as_html=False, rounded=False, file_stems=None):
        try:
            lossless = quality == 100
            outputs = []

            # Ensure each file path is only written once per export
            exported_paths = set()

            # should each version (eg. 1/2 and 2/2) be printed seperately or as 1-2/2?
            faces = card.versions
            if not separate_versions:
                faces = [card]

            for index, variant in enumerate(faces):
                base = self._filename_base(variant, filename_format, file_stems, index)
                for face, name in ((variant.front, 'front'), (variant.back, 'back')):
                    # if this is a repeated card, only export it once
                    if face['type'] in ('player', 'encounter') and not include_backs:
                        file_path = Path(folder) / f'{face["type"]}.{format}'
                    else:
                        face_letter = 'a' if name == 'front' else 'b'
                        file_path = Path(folder) / base.format(face=name, order=(number + index), format=format, face_letter=face_letter, index=index)

                    outputs.append(str(file_path))

                    if file_path not in exported_paths:
                        self._export_side(variant, face, file_path, bleed, rotate, size, quality, lossless, text_as_html, rounded)
                        exported_paths.add(file_path)

            return outputs

        except Exception as e:
            print('failed to export card', card)
            print(e)
            logger.exception('failed to export card %s', card)

    def _export_side(self, variant, face, file_path, bleed, rotate, size, quality, lossless, text_as_html, rounded=False):
        """Render one face and save it, optionally writing an HTML text sidecar.

        With text_as_html, rich text is captured as a vector HTML overlay
        (written to <image name>.html next to the image, with @font-face rules
        merged into fonts.css in the same folder) and left out of the raster
        image. The PDF exporter overlays sidecars it finds next to the images.
        """
        file_path = Path(file_path)
        sidecar = file_path.with_suffix('.html')
        if text_as_html:
            self.rich_text.start_html_capture()
        try:
            image = self.render_card_side(variant, face, include_bleed=bleed, rotation=rotate, rounded=rounded, **size)
        finally:
            capture = self.rich_text.finish_html_capture() if text_as_html else None

        image.save(file_path, quality=quality, lossless=lossless, compress_level=1, method=6)
        if capture is not None:
            rotation = None
            if rotate and face.get('orientation', 'vertical') == 'horizontal':
                # must mirror the rotation applied at the end of render_card_side
                rotation = 'ccw' if face == variant.back else 'cw'
            sidecar.write_text(capture.fragment(image.width, image.height, rotation), encoding='utf-8')
            capture.merge_font_css_into(file_path.parent)
        elif sidecar.exists():
            # drop stale text layers so image-only exports stay consistent
            sidecar.unlink()

    @staticmethod
    def expected_export_paths(card, folder, size="", include_backs=False, format='png', separate_versions=True, filename_format='id', number=0, file_stems=None):
        """ Get the expected output paths from export_card_images without actually generating images """
        outputs = []
        faces = card.versions
        if not separate_versions:
            faces = [card]

        for index, variant in enumerate(faces):
            base = CardRenderer._filename_base(variant, filename_format, file_stems, index)
            for face, name in ((variant.front, 'front'), (variant.back, 'back')):
                # if this is a repeated card, only export it once
                if face['type'] in ('player', 'encounter') and not include_backs:
                    file_path = Path(folder) / f'{face["type"]}.{format}'
                    outputs.append(str(file_path))
                else:
                    face_letter = 'a' if name == 'front' else 'b'
                    file_path = Path(folder) / base.format(face=name, order=(number + index), format=format, face_letter=face_letter, index=index)
                    outputs.append(str(file_path))
        return outputs

    def pil_to_texture(self, pil_image):
        """Convert PIL image to buffer"""
        buffer = BytesIO()
        pil_image.save(buffer, format='jpeg', quality=50)
        buffer.seek(0)
        return buffer

    def card_value(self, project, id, field):
        path = field.split('.')
        element = project.get_by_id(id)
        if not element:
            return None
        data = element.data
        for key in path:
            data = data.get(key, {})

        return data or None

    def text_replacement(self, field, value, side):
        """ handles advanced text replacement fields """
        value = value.replace('<name>', side.card.name)
        value = value.replace('<copy>', side.other_side.get(field, '<copy>'))
        if side.card.project.icon:
            path = side.card.project.find_file(side.card.project.icon)
            value = value.replace('<exi>', f'<image src="{path}" color="inverted">')
            value = value.replace('<project.icon', f'<image src="{path}"')
        else:
            value = value.replace('<exi>', '')
            value = value.replace('<project.icon', '<image src=""')
        value = value.replace('<exn>', str(side.card.project_number))
        if side.card.encounter_number:
            value = value.replace('<esn>', str(side.card.encounter_number))
        else:
            value = value.replace('<esn>', '')

        if side.card.encounter and '<est>' in value:
            value = value.replace('<est>', str(side.card.encounter.total_cards))
        else:
            value = value.replace('<est>', '')
        if side.card.encounter and side.card.encounter.icon:
            path = side.card.project.find_file(side.card.encounter.icon)
            value = value.replace('<esi>', f'<image src="{path}" color="inverted">')
            value = value.replace('<encounter.icon', f'<image src="{path}"')
        else:
            value = value.replace('<esi>', '')
            value = value.replace('<encounter.icon', '<image src=""')

        value = value.replace('<copyright>', side.card.get('copyright') or '')

        # card reference
        references = re.findall(card_value_pattern, value)
        for match in references:
            value = value.replace(match[0], self.card_value(side.card.project, match[1] or side.card.id, match[2]))

        # translations
        for orig, trans in self.translations.items():
            value = value.replace(f'%:{orig}', trans)

        return value

    def render_card_side_without_illustration(self, card, side, include_bleed=True):
        from shoggoth.card import Card
        if card in self.card_wo_illus_cache[card]:
            return self.card_wo_illus_cache[card]

        c = Card(card.data, project=card.project, encounter=card.encounter)
        c.set('illustration', None)
        self.card_wo_illus_cache[card] = self.render_card_side(c, side, include_bleed)
        return self.card_wo_illus_cache[card]

    def render_card_side(
        self,
        card,
        side,
        include_bleed=True,
        width=1500,
        height=2100,
        bleed=72,
        rotation=False,
        show_regions=False,
        trim='mtg',
        rounded=False,
    ):
        """Render one side of a card.

        `trim` selects which physical trim size (see TRIM_SIZES).

        `bleed` is px per side: a number renders the canvas with that much
        bleed; an (x, y) pair -- left/right and top/bottom of a vertical
        card -- renders the canvas with its own bleed (72 px at full size,
        which bleed-including templates are drawn for) and cuts exactly x
        and y around the trimmed card, as far as the canvas reaches
        (image_sizes.max_bleed).
        """
        for path in side.fallback_files:
            self.notify_file_used(path)  # project-local defaults JSON
        s = width / 1500
        if isinstance(bleed, (tuple, list)):
            bleed_x, bleed_y = (int(b) for b in bleed)
            bleed = round(72 * s)
        else:
            bleed_x = bleed_y = bleed

        size_px = CARD_SIZES.get(side.get('card_size', 'standard'), CARD_SIZES['standard'])
        width = int(size_px['width'] * s)
        height = int(size_px['height'] * s)

        height, width = height + bleed * 2, width + bleed * 2
        if side.get('orientation', 'vertical') == 'horizontal':
            width, height = height, width

        card_image = Image.new('RGB', (width, height), (255, 255, 255))

        template_bleed = side.get('template_bleed', False)
        try:
            with perf.span('render_illustration (base layer)'):
                self.render_illustration(card_image, side, s)
        except Exception:
            logger.exception('Failed to render Illustration')

        try:
            with perf.span('render_template'):
                self.render_template(card_image, side, bleed, template_bleed)
        except Exception:
            logger.exception('Failed to render Template')

        if not template_bleed:
            with perf.span('Generate mirrored fake bleed'):
                # make fake mirror bleed
                source_img = card_image.crop((bleed, bleed, width - bleed, height - bleed))
                flip_lr = ImageOps.mirror(source_img)
                flip_ud = ImageOps.flip(source_img)
                flip_corners = ImageOps.flip(flip_lr)

                # right, left, top, bottom
                card_image.paste(flip_lr, (width - bleed, bleed))
                card_image.paste(flip_lr, (bleed - flip_lr.width, bleed))
                card_image.paste(flip_ud, (bleed, bleed - flip_ud.height))
                card_image.paste(flip_ud, (bleed, height - bleed))
                #corners, tl, tr, bl, br
                card_image.paste(flip_corners, (bleed-flip_corners.width, bleed-flip_corners.height))
                card_image.paste(flip_corners, (width-bleed, bleed-flip_corners.height))
                card_image.paste(flip_corners, (bleed-flip_corners.width, height-bleed))
                card_image.paste(flip_corners, (width-bleed, height-bleed))

        for func in [
            self.render_level,
            self.render_encounter_icon,
            self.render_project_icon,
            self.render_icons,
            self.render_connection_icons,
            self.render_tokens,
            self.render_health,
            self.render_class_symbols,
            self.render_enemy_stats,
            self.render_slots,
            self.render_chaos,
            self.render_tracking_box,
            self.render_customizable,
            self.render_text,
            self.render_images,
        ]:
            try:
                with perf.span(func.__name__, at=func):
                    func(card_image, side, s)
            except Exception as e:
                # logged (not just printed): the visual check fails on these
                logger.exception('Failed in %s', func.__name__)
                print(f'Failed in {func}: {e}')

        if side['type'] == 'investigator' or side.get('illustration_on_top', False):
            try:
                with perf.span('render_illustration (over-template layer)'):
                    self.render_illustration(card_image, side, s)
            except Exception:
                logger.exception('Failed to render Illustration second layer')

        # debug regions
        if show_regions:
            try:
                card_image = self.render_regions(card_image, side, scale=s)
            except Exception as e:
                print('render region failed', e)

        # trim to the true physical card size: center-crop the (possibly
        # oversized) CARD_SIZES canvas down to the requested TRIM_SIZES entry
        horizontal = side.get('orientation', 'vertical') == 'horizontal'
        trimmed = trim and side.get('card_size', 'standard') == 'standard'
        if trimmed or (bleed_x, bleed_y) != (bleed, bleed):
            target = TRIM_SIZES[trim] if trimmed else size_px
            target_width = int(target['width'] * s) + bleed_x * 2
            target_height = int(target['height'] * s) + bleed_y * 2
            if horizontal:
                target_width, target_height = target_height, target_width
            cur_width, cur_height = card_image.size
            target_width = min(target_width, cur_width)
            target_height = min(target_height, cur_height)
            if target_width < cur_width or target_height < cur_height:
                left = (cur_width - target_width) // 2
                top = (cur_height - target_height) // 2
                card_image = card_image.crop((left, top, left + target_width, top + target_height))
                width, height = card_image.size
                self.rich_text.shift_html_capture(left, top)

        # the bleed left around the card, per image axis
        edge_x, edge_y = (bleed_y, bleed_x) if horizontal else (bleed_x, bleed_y)

        # cut out bleed
        if not include_bleed:
            card_image = card_image.crop((
                edge_x,
                edge_y,
                card_image.width - edge_x,
                card_image.height - edge_y
            ))
            self.rich_text.shift_html_capture(edge_x, edge_y)

        # mark bleed area red
        if include_bleed == 'mark':
            mark_image = Image.new('RGBA', (width, height), (255, 255, 255, 0))
            draw = ImageDraw.Draw(mark_image)
            draw.polygon(
                [
                    # outer line
                    (0, 0),
                    (0, mark_image.height),
                    (mark_image.width, mark_image.height),
                    (mark_image.width, 0),
                    (0, 0),
                    # inner line
                    (edge_x, edge_y),
                    (mark_image.width - edge_x, edge_y),
                    (mark_image.width - edge_x, mark_image.height - edge_y),
                    (edge_x, mark_image.height - edge_y),
                    (edge_x, edge_y),
                ],
                fill=(255, 0, 0, 50),
            )
            card_image.paste(mark_image, mask=mark_image)

        if rotation == 'tts':
            if side is side.card.back and side.get('orientation', 'vertical') != side.other_side.get('orientation', 'vertical'):
                rotation = -90
                if side.get('orientation', 'vertical') == 'horizontal':
                    rotation = 90
                card_image = card_image.rotate(rotation, expand=True)
        elif rotation and side.get('orientation', 'vertical') == 'horizontal':
            degrees = -90
            if card.back == side:
                degrees = 90
            card_image = card_image.rotate(degrees, expand=True)

        # Round corners only when no bleed margin remains in the image
        if rounded and not include_bleed:
            card_image = self.add_rounded_corners(card_image, round(72 * s))
        return card_image

    def render_images(self, card_image, side, s: float = 1.0):
        for n in range(5):
            value = side.get(f'image{n}')
            if not value:
                continue
            region = Region(side.get(f'image{n}_region', None), s)
            if not region:
                continue

            value = side.card.project.find_file(value)
            image = self.get_illustration_resized_cached(value, region.size)
            card_image.paste(image, region.pos, image)

    def render_text(self, card_image, side, s: float = 1.0):
        for field in (*DEFAULT_TEXT_FIELDS, *discovered_text_fields(side)):
            value = side.get(field)
            if value and not isinstance(value, str):
                value = str(value)
            region = Region(side.get(f'{field}_region', None), 1)

            if region.is_attached or not region:
                # this field is part of another block, and doesn't render on its own.
                continue

            if region.attach_before:
                attachment = side.get(region.attach_before)
                if attachment:
                    format = side.get(f'{region.attach_before}_format', '{value}\n')
                    value = format.format(value=attachment) + value

            if region.attach_after:
                attachment = side.get(region.attach_after)
                if attachment:
                    format = side.get(f'{region.attach_after}_format', '\n{value}')
                    if not value:
                        format = format.strip('\n')
                    value = value + format.format(value=attachment)

            # Checkboxes - primarily for Customizable
            if field == 'text':
                cb_value = side.get('checkbox_entries')
                if cb_value:
                    lines = ''
                    for slots, name, text in cb_value:
                        lines += '☐'*slots + f' <b>{name}.</b> {text}\n'
                    value += lines

            if not value:
                continue

            # Replacements
            value = self.text_replacement(field, value, side)

            try:
                overlay = side.get(f'{field}_overlay')
                overlay_region = Region(side.get(f'{field}_overlay_region'), s)
                if overlay and overlay_region:
                    if not Path(overlay).exists():
                        overlay = overlay_dir / overlay
                    overlay_image = self.get_resized_cached(overlay, overlay_region.size)
                    card_image.paste(overlay_image, overlay_region.pos, overlay_image)
            except Exception as e:
                print(f"Error rendering field overlay: {field}\n {e}")

            try:
                font = side.get(f'{field}_font', {})
                polygon = side.get(f'{field}_polygon', None)

                if font.get('rotation'):
                    # Arbitrary rotation can't be expressed in the HTML text
                    # layer, so rotated fields always stay raster.
                    with self.rich_text.html_capture_paused():
                        temp_image = Image.new('RGBA', region.size, (0, 0, 0, 0))
                        with perf.span('rich_text.render_text (rotated field)'):
                            self.rich_text.render_text(
                                temp_image,
                                value,
                                Region({'x':0, 'y':0, 'width': region.width, 'height': region.height}),
                                font=font.get('font', 'regular'),
                                font_size=font.get('size', 20),
                                min_font_size=font.get('min_size', None),
                                fill=font.get('color', '#231f20'),
                                outline=font.get('outline', None),
                                outline_fill=font.get('outline_color'),
                                alignment=font.get('alignment', 'left'),
                                valignment=font.get('valignment', 'top'),
                                polygon=polygon,
                                scale=s,
                                project=side.card.project,
                            )
                        temp_image = temp_image.crop((0, 0, int(region.width*s), int(region.height*s)))
                        temp_image = temp_image.rotate(font.get('rotation'), expand=True)
                        card_image.paste(temp_image, (int(region.x*s), int(region.y*s)), temp_image)
                else:
                    with perf.span('rich_text.render_text'):
                        self.rich_text.render_text(
                            card_image,
                            value,
                            region,
                            font=font.get('font', 'regular'),
                            font_size=font.get('size', 20),
                            min_font_size=font.get('min_size', None),
                            fill=font.get('color', '#231f20'),
                            outline=font.get('outline'),
                            outline_fill=font.get('outline_color'),
                            alignment=font.get('alignment', 'left'),
                            valignment=font.get('valignment', 'top'),
                            polygon=polygon,
                            scale=s,
                            project=side.card.project,
                        )
            except Exception as e:
                print(f"Error rendering field: {field}\n {e}")
                continue

    def render_regions(self, card_image, side, scale=1.0):
        draw = ImageDraw.Draw(card_image)

        def string_to_color(s: str) -> str:
            import hashlib
            h = hashlib.md5(s.encode()).digest()
            return f"#{h[0]:02x}{h[1]:02x}{h[2]:02x}"

        for key in side.visible_keys():
            if '_region' in key:
                region = Region(side.get(key), scale)
                if not region:
                    continue
                draw.rectangle((region.x, region.y, region.x + region.width, region.y+region.height), None, string_to_color(key), 2)
                draw.text((region.x, region.y-22), key, font_size=20, fill=string_to_color(key))
            if '_polygon' in key:
                polygon = side.get(key)
                if not polygon:
                    continue
                draw.line([(n[0]*scale, n[1]*scale) for n in polygon], string_to_color(key), 5)
                draw.text((polygon[0][0], polygon[0][1]-22), key, font_size=20, fill=string_to_color(key))
        return card_image

    def render_tokens(self, card_image, side, s: float = 1.0):
        value = side.get('tokens')
        if not value:
            return

        region = Region(side['chaos_region'], s)
        entry_height = region.height//len(value)
        font = side.get('chaos_font', {})

        for index, icon in enumerate(value):
            text = value[icon]
            text_region = {
                'x': region.x+94,
                'y': region.y+(index*entry_height),
                'width': region.width-94,
                'height': entry_height,
            }
            self.rich_text.render_text(
                card_image,
                text,
                text_region,
                font=font.get('font', 'regular'),
                font_size=font.get('size', 20),
                fill=font.get('color', '#231f20'),
                outline=font.get('outline'),
                outline_fill=font.get('outline_color'),
                alignment=font.get('alignment', 'left'),
                project=side.card.project,
            )

            overlay_path = self.overlays_path/f"chaos_{icon}.png"
            native = self.get_cached(overlay_path)
            overlay_icon = self.get_resized_cached(overlay_path, (native.width * 2, native.height * 2))
            card_image.paste(overlay_icon, (region.x, region.y+(index*entry_height)), overlay_icon)

    def render_connection_icons(self, card_image, side, s: float = 1.0):
        # own icon
        try:
            value = side.get('connection')
            if value and value != "None":
                region = Region(side.get('connection_region'), s)
                connection_image = self.get_resized_cached(self.overlays_path / 'svg' / f"connection_{value}.svg", region.size)

                padding = int(24*s)
                base_image = self.get_resized_cached(
                    self.overlays_path / "location_hi_base.png",
                    (region.width + padding, region.height + padding)
                )
                card_image.paste(base_image, region.pos, base_image)
                card_image.paste(connection_image, (region.x+int(12*s), region.y+int(12*s)), connection_image)
        except Exception as e:
            logger.error('Error while rendering own connection', e)

        # outgoing connections
        try:
            value = side.get('connections')
            if not value:
                return

            # grab and paint each icon
            for index, icon in enumerate(value):
                if not icon or icon.lower() == "none":
                    continue
                region = Region(side.get(f'connection_{index+1}_region'), s)
                try:
                    connection_image = self.get_resized_cached(self.overlays_path / 'svg' / f"connection_{icon}.svg", region.size)
                except:
                    continue
                card_image.paste(connection_image, (region.x+int(12*s), region.y+int(12*s)), connection_image)
        except Exception as e:
            logger.error('Error while rendering connection icons:', e)

    def render_icons(self, card_image, side, s: float = 1.0):
        """ Renders commit icons """
        value = side.get('icons')
        if not value:
            return

        box_path = side.get('icons_box', 'skill_box_<class>.png').replace('<class>', side.get_class())
        box_path = self.overlays_path / box_path

        icon_region = Region(side.get('icons_region', {"x": 112, "y": 422, "width": 0, "height": 164}), s)
        box_region = Region(side.get('icons_box_region', {"x": -112, "y": -26, "width": 270, "height": 160}), s)
        box_image = self.get_resized_cached(box_path, box_region.size)

        for index, icon in enumerate(value):
            icon_pattern = side.get('icons_pattern', 'skill_icon_{icon}.svg')
            icon_path = side.card.project.find_file(icon_pattern.format(icon=icon))
            if icon_path is None:
                icon_path = self.overlays_path / 'svg' / icon_pattern.format(icon=icon)
            icon_image = self.get_resized_cached(icon_path, (scale(102, s), scale(106, s)))
            card_image.paste(box_image, (icon_region.x + box_region.x, index * icon_region.height + icon_region.y + box_region.y), box_image)
            card_image.paste(icon_image, (icon_region.x, index * icon_region.height + icon_region.y), icon_image)

    def render_health(self, card_image, side, s: float = 1.0):
        """ Add health and sanity overlay, if needed. """
        for stat in ['health', 'sanity']:
            if side.get(f'draw_{stat}_overlay', True) is False:
                continue
            value = side.get(stat, None)
            region = Region(side.get(f'{stat}_region'), s)
            if not side.get(f'draw_{stat}_overlay', False):
                if (not region) or value is None:
                    continue

            overlay_path = self.overlays_path/f"{stat}_base.png"
            overlay_icon = self.get_resized_cached(overlay_path, (region.width, region.height))
            center_x = region.x
            center_y = region.y - (scale(18, s) if stat == 'health' else scale(4, s))
            card_image.paste(overlay_icon, (center_x, center_y), overlay_icon)

    def render_project_icon(self, card_image, side, s: float = 1.0):
        """Render the encounter icon """
        region = Region(side.get('collection_portrait_clip_region'), s)
        if not region:
            return

        icon = side.card.project.icon
        if not icon:
            return

        icon = Image.open(side.card.project.icon, formats=['png', 'jpg'])
        if icon.width > icon.height:
            icon = icon.resize((region.width, int(region.height*(icon.height/icon.width))))
        else:
            icon = icon.resize((int(region.width*(icon.width/icon.height)), region.height))

        # invert
        alpha = icon.getchannel('A')
        icon = icon.convert('RGB')
        icon = ImageOps.invert(icon)
        icon.putalpha(alpha)
        card_image.paste(icon, (region.x, region.y), icon)

    def render_encounter_icon(self, card_image, side, s: float = 1.0):
        """Render the encounter icon """
        region = Region(side.get('encounter_icon_region'), s)
        if not region:
            return

        icon_path = side.get('encounter_icon')
        if not icon_path:
            if not side.card.encounter or not side.card.encounter.icon:
                return
            icon_path = side.card.encounter.icon


        overlay = side.get('encounter_overlay')
        if overlay:
            if not Path(overlay).is_file():
                overlay = overlay_dir / overlay
            overlay_region = Region(side.get('encounter_overlay_region'), s)
            overlay_image = self.get_resized_cached(Path(overlay), overlay_region.size)
            card_image.paste(overlay_image, overlay_region.pos, overlay_image)

        if not Path(icon_path).is_absolute():
            relative_path = Path(side.card.project.file_path).parent / Path(icon_path)
            if relative_path.exists():
                icon_path = relative_path
            else:
                icon_path = overlay_dir / icon_path
        icon_path = Path(icon_path).absolute()

        try:
            icon = self.get_cached(icon_path)
            icon_scale = min(region.width/icon.width, region.height/icon.height)
            icon = self.get_resized_cached(icon_path, (int(icon.width*icon_scale), int(icon.height*icon_scale)))
            card_image.paste(icon, region.pos, icon if icon.has_transparency_data else None)
        except Exception as e:
            logger.error('icon failure:', e, icon_path, side.card.name, exc_info=True)
            print('icon failure:', e, icon_path, side.card.name)

    def render_slots(self, card_image, side, s: float = 1.0):
        """Render the slot icons """
        slots = side.get('slots')
        slot = side.get('slot')
        if not slot and not slots:
            return
        if slot and not slots:
            slots = [slot]

        for index, slot in enumerate(slots):
            region = Region(side.get(f'slot_{index+1}_region', {}), s)
            if not region:
                continue

            path = self.overlays_path/f'slot_{slot}.png'
            slot_image = self.get_resized_cached(path, region.size)
            card_image.paste(slot_image, region.pos, slot_image)

    def render_enemy_stats(self, card_image, side, s: float = 1.0):
        """Render Damage and horror."""
        try:
            for token in ('damage', 'horror'):
                value = int(side.get(token, "0"))
                if not value:
                    continue
                icon_path = self.overlays_path/f"{token}.png"
                raw_icon = self.get_cached(icon_path)
                for i in range(value):
                    region = Region(side.get(f'{token}{i+1}_region'), s)
                    if not region:
                        continue
                    raw_icon = self.get_resized_cached(icon_path, region.size)
                    card_image.paste(raw_icon, (region.x, region.y), raw_icon)
        except Exception as e:
            print('error in enemy:', e)

    def render_template(self, card_image, side, bleed, include_bleed):
        """Render a template image onto a card"""
        template_value = side.get('template', '')
        if not template_value:
            return

        if '<class>' in template_value:
            side_class = side.get('classes', [])
            if len(side_class) > 1:
                card_class = 'multi'
            elif len(side_class) == 0:
                card_class = ''
            else:
                card_class = side_class[0]
            template_value = template_value.replace('<class>', card_class)
        if '<class_length>' in template_value:
            side_class = side.get('classes', [])
            template_value = template_value.replace('<class_length>', str(len(side_class)))
        if '<subtitle>' in template_value:
            sub = side.get('subtitle', '')
            template_value = template_value.replace('<subtitle>', '_subtitle' if sub else '')

        template_path = side.card.project.find_file(template_value)
        if not template_path:
            template_path = self.templates_path / (template_value + '.png')

        if not template_path.exists():
            return

        if not include_bleed:
            template = self.get_resized_cached(template_path, (card_image.width-bleed*2, card_image.height-bleed*2))
            card_image.paste(template, (bleed, bleed), template if template.has_transparency_data else None)
        else:
            template = self.get_resized_cached(template_path, (card_image.width, card_image.height))
            card_image.paste(template, (0, 0), template if template.has_transparency_data else None)

    def render_illustration(self, card_image, side, s: float = 1.0):
        """Render the illustration/portrait"""
        # Get illustration path
        illustration_path = side.get('illustration', None)
        if not illustration_path:
            return
        illustration_path = Path(illustration_path)
        if not illustration_path.is_absolute():
            illustration_path = side.card.project.find_file(illustration_path)
        if not illustration_path:
            return

        dims = self.get_illustration_cached(illustration_path)
        region = Region(side.get('illustration_region'), s)
        # Calculate scaling
        illustration_scale = float(side.get('illustration_scale', 0)) * s
        if not illustration_scale:
            illustration_scale = region.height / dims.height
            illustration_scale = max(illustration_scale, region.width / dims.width)
        new_width = int(dims.width * illustration_scale)
        new_height = int(dims.height * illustration_scale)

        # Apply panning
        if side.get('illustration_pan_x', None) is None:
            pan_x = region.x
        else:
            pan_x = int(side.get('illustration_pan_x', 0) * s)

        if side.get('illustration_pan_y', None) is None:
            pan_y = region.y
        else:
            pan_y = int(side.get('illustration_pan_y', 0) * s)

        mirror = bool(side.get('illustration_mirror', False))
        greyscale = bool(side.get('illustration_greyscale', False))
        rotation = float(side.get('illustration_rotation', 0) or 0)

        # Masks (mainly intended for investigator fronts)
        mask_mode = side.get('mask_template', None)
        if mask_mode is True:
            mask_mode = 'simple'
        if not isinstance(mask_mode, str):
            mask_mode = None

        shape_path = None
        shape_value = side.get('illustration_shape', None) if mask_mode not in ('simple', 'none', 'se') else None
        if shape_value:
            shape_path = Path(shape_value)
            if not shape_path.is_absolute():
                shape_path = side.card.project.find_file(shape_path)
        allow_overflow = bool(side.get('illustration_shape_overflow', False))
        fade_mode = side.get('illustration_fade_mode', None) or FADE_FLAT

        icon_class = side.get_class() if side.get('illustration_class_icon', False) else None

        plain = (not mirror and not greyscale and not rotation and mask_mode not in ('simple', 'se')
                 and not shape_path and icon_class is None)
        if plain:
            # Nothing to compute: the resized illustration is already cached
            illustration = self.get_illustration_resized_cached(illustration_path, (new_width, new_height))
            card_image.paste(illustration, (pan_x, pan_y),
                             illustration if illustration.has_transparency_data else None)
            return

        # Masking, shapes, fades and rotation are slow, and nothing about the
        # result depends on the rest of the card: cache the finished layer so
        # unrelated edits (text, stats, ...) reuse it.
        key = (path_key(illustration_path), new_width, new_height, pan_x, pan_y,
               (region.x, region.y, region.width, region.height), card_image.size,
               mirror, greyscale, rotation, mask_mode,
               path_key(shape_path) if shape_path else None, allow_overflow, str(fade_mode), icon_class)
        with self._illus_layer_lock:
            cached = self._illus_layer_lru.get(key)
            if cached is not None:
                self._illus_layer_lru.move_to_end(key)
        if cached is not None:
            layer, pos, used_files = cached
            for path in used_files:
                self.notify_file_used(path)
        else:
            used_files = []

            def note(path):
                used_files.append(path)
                return path

            with perf.span('Build illustration layer (masks)'):
                layer, pos = self._build_illustration_layer(
                    card_image.size, note(illustration_path), (new_width, new_height), (pan_x, pan_y),
                    region, mirror, greyscale, rotation, mask_mode,
                    note(shape_path) if shape_path else None, allow_overflow, fade_mode,
                    icon_class, note)
            with self._illus_layer_lock:
                self._illus_layer_lru[key] = (layer, pos, tuple(used_files))
                while len(self._illus_layer_lru) > _ILLUS_LAYER_LRU_MAXSIZE:
                    self._illus_layer_lru.popitem(last=False)

        # Position and paste
        card_image.paste(layer, pos, layer if layer.has_transparency_data else None)

    def _build_illustration_layer(self, card_size, illustration_path, size, pan, region,
                                  mirror, greyscale, rotation, mask_mode, shape_path,
                                  allow_overflow, fade_mode, icon_class, note):
        """The illustration with all its processing applied, and where to
        paste it. Every file read must go through `note` (cache invalidation
        and file tracking on cache hits depend on it)."""
        pan_x, pan_y = pan
        illustration = self.get_illustration_resized_cached(illustration_path, size)

        if mirror:
            illustration = ImageOps.mirror(illustration)

        if greyscale:
            illustration = illustration.convert('LA').convert('RGBA')

        if rotation:
            illustration = illustration.rotate(rotation, expand=True)

        if mask_mode == 'simple':
            temp = Image.new('RGBA', card_size, (0,0,0,0))
            filter = self.get_resized_cached(note(overlay_dir/'investigator_filter_1.png'), card_size)
            temp.paste(illustration, (pan_x, pan_y))
            temp2 = Image.new('RGBA', card_size, (0,0,0,0))
            temp2.paste(temp, (0, 0), filter)
            return temp2, (0, 0)

        if mask_mode == 'se':
            # Strange Eons style: the art is cut to its region, with a short
            # fade along the region's edges
            illustration = se_edge_fade(illustration, region.x - pan_x, region.y - pan_y,
                                        region.width, region.height)
            pan_x, pan_y = region.x, region.y

        shape = None
        if shape_path:
            shape = self.get_illustration_resized_cached(shape_path, size)
            if mirror:
                shape = ImageOps.mirror(shape)
            if rotation:
                shape = shape.rotate(rotation)
            illustration = apply_shape_mask(
                illustration, shape,
                region.x - pan_x, region.y - pan_y, region.width, region.height,
                allow_overflow=allow_overflow,
                fade_mode=fade_mode,
            )

        # Apply class icon
        if icon_class is not None:
            icon_path = asset_dir / 'set_icons' / f'{icon_class}.svg'
            if icon_path.exists():
                icon_width = max(1, int(region.width * 0.8))
                icon = self.get_resized_cached(note(icon_path), (icon_width, icon_width * 100))
                icon = tint_icon(icon, icon_class)

                icon_layer = Image.new('RGBA', illustration.size, (0, 0, 0, 0))
                icon_x = (region.x - pan_x) + (region.width - icon.width) // 2
                icon_y = (region.y - pan_y) + (region.height - icon.height) // 2
                icon_layer.paste(icon, (icon_x, icon_y), icon)

                if shape is not None:
                    subject = subject_mask(shape)
                    icon_alpha = np.array(icon_layer.getchannel('A'))
                    icon_alpha[subject] = 0
                    icon_layer.putalpha(Image.fromarray(icon_alpha, 'L'))

                illustration = Image.alpha_composite(illustration.convert('RGBA'), icon_layer)

        return illustration, (pan_x, pan_y)

    def render_level(self, card_image, side, s: float = 1.0):
        """Render the card level"""
        # Get level
        region = Region(side.get('level_region'), s)
        if not region:
            return

        level = side.get('level', None)
        if level is None or level == '' or level == 'None':
            level = 'no_level'
        if level == "Custom":
            level = 'custom'

        level_overlay_format = side.get('level_overlay', None)
        if not level_overlay_format:
            return

        card_class=side.get_class()
        if side.get('dreaming'):
            card_class = 'dreaming'
            region = Region(side.get('level_dream_region'), s)

        level_overlay_path = level_overlay_format.format(
            card_class=card_class,
            level=level
        )

        path = side.card.project.find_file(level_overlay_path)
        if not path:
            path = overlay_dir / 'levels' / level_overlay_path

        level_icon = self.get_resized_cached(path, region.size)
        card_image.paste(level_icon, region.pos, level_icon)

    def render_class_symbols(self, card_image, side, s: float = 1.0):
        """Render class symbols for multiclass cards"""
        classes = side.get('classes', [])
        if len(classes) < 2:
            return

        # Render each class symbol
        for index, cls in enumerate(classes[::-1]):
            region = Region(side.get(f"class_symbol_{index+1}_region"), s)
            if not region:
                # The template has no slot for it (e.g. ultimatums, where boon +
                # refraction picks the frame instead)
                continue
            symbol_path = self.overlays_path / f"class_symbol_{cls}.png"

            symbol = self.get_resized_cached(symbol_path, region.size)
            card_image.paste(symbol, (region.x, region.y), symbol)

    def render_chaos(self, card_image, side, s: float = 1.0):
        """ Renders the scenario reference cards.

            This could be handled in a lot of different ways,
            but this allows for easy json formatting of the card.
            It's essentially just a list of image and text.
        """
        entries = side.get('entries', [])
        region = Region(side.get('chaos_region'), s)
        if not region:
            return
        font = side.get("chaos_font", {})
        token_size = 200 * s  # pixel size of token icons
        surfaces = []

        for entry in entries:
            if not entry.get('token') and not entry.get('text'):
                continue
            tokens = entry.get('token')
            if not isinstance(tokens, list):
                tokens = [tokens]

            token_surface = Image.new('RGBA', (int(token_size), int(region.height)), (255, 255, 255, 0))
            for token_index, token in enumerate(tokens):
                token_path = side.card.project.find_file(token)
                if not token_path:
                    token_path = overlay_dir / f"chaos_{token}.png"
                if not token_path.exists():
                    continue
                token_image = self.get_resized_cached(token_path, (int(token_size), int(token_size)))
                token_surface.paste(token_image, (0, int(token_size*1.1) * token_index), token_image)

            text_surface = Image.new('RGBA', region.size, (255, 255, 255, 0))

            margin_left = 0
            line_surface = None
            if len(tokens) > 1:
                line_surface = Image.new('RGBA', region.size, (255, 255, 255, 0))
                draw = ImageDraw.Draw(line_surface)
                draw.line(
                    [0, 0, 0, int(len(tokens)*token_size*1.1)],
                    width=int(max(2*s, 1)),
                    fill=(0,0,0),
                )
                draw.line(
                    [int(7*s), 0, int(7*s), int(len(tokens)*token_size*1.1)],
                    width=int(max(2*s, 1)),
                    fill=(0,0,0),
                )
                margin_left = int(30*s)

            text_kwargs = {
                "font": font.get('font', 'regular'),
                "font_size": int(font.get('size', 32) * s),
                "fill": font.get('color', '#231f20'),
                "outline": int(font.get('outline', 0) * s),
                "outline_fill": font.get('outline_color'),
                "alignment": font.get('alignment', 'left'),
                "project": side.card.project,
            }

            # This is used for calculating the height of each entry,
            # it's thefore done even when the output goes to html.
            with self.rich_text.html_capture_paused():
                self.rich_text.render_text(
                    text_surface,
                    entry.get('text', ''),
                    Region.unscaled({'x': margin_left, 'y': 0, 'height': region.height, 'width': region.width-(token_size*1.3)}),
                    **text_kwargs,
                )
            surfaces.append((token_surface, text_surface, line_surface, entry.get('text', ''), margin_left, text_kwargs))

        weights = [max(n.getbbox()[3] if n.getbbox() else 0, m.getbbox()[3]if m.getbbox() else 0) for n, m, *_ in surfaces]
        weight_pixels = region.height/sum(weights)

        for index, weight in enumerate(weights):
            chaos, text, lines, entry_text, margin_left, text_kwargs = surfaces[index]
            height = weight_pixels * weight
            y = region.y + int(sum(weights[:index]) * weight_pixels)

            if chaos.getbbox():
                card_image.paste(chaos, (region.x, y + int(height/2 - chaos.getbbox()[3]/2)), chaos)
            if text.getbbox():
                text_y = y + int(height/2 - text.getbbox()[3]/2)
                if self.rich_text.is_html_capturing:
                    self.rich_text.render_text(
                        card_image,
                        entry_text,
                        Region.unscaled({
                            'x': region.x + int(token_size*1.3) + margin_left,
                            'y': text_y,
                            'height': region.height,
                            'width': region.width - token_size*1.3,
                        }),
                        **text_kwargs,
                    )
                else:
                    card_image.paste(text, (region.x + int(token_size*1.3), text_y), text)
            if lines:
                card_image.paste(lines, (region.x + int(token_size*1.3), y + int(height/2 - chaos.getbbox()[3]/2)), lines)

        # Token area
        token_region = Region(side.get('chaos_extra_region'), s)
        if not token_region:
            return
        draw = ImageDraw.Draw(card_image, "RGBA")
        draw.rounded_rectangle(
            [
                token_region.x, token_region.y-20*s,
                token_region.x + token_region.width, token_region.y + token_region.height
            ],
            25 * s,
            fill=(52, 42, 20, 50),
        )

    def render_tracking_box(self, card_image, side, s: float = 1.0):
        token_region = Region(side.get('tracking_region'), s)
        if not token_region:
            return
        draw = ImageDraw.Draw(card_image, "RGBA")
        draw.rounded_rectangle(
            [
                token_region.x, token_region.y-20*s,
                token_region.x + token_region.width, token_region.y + token_region.height
            ],
            25 * s,
            fill=(52, 42, 20, 50),
        )

    def render_customizable(self, card_image, side, s: float = 1.0):
        """ Renders the scenario reference cards.

            This could be handled in a lot of different ways,
            but this allows for easy json formatting of the card.
            It's essentially just a list of image and text.
        """
        if side.card_type != 'customizable':
            return

        entries = side.get('entries', [])
        if not entries:
            return

        region = Region(side['text_region'], s)
        font = side.get("text_font", {})
        parsed_text = ""
        for entry in entries:
            parsed_text += '\n' + int(entry[0]) * '☐'
            parsed_text += f' <b>{entry[1]}.</b> '
            parsed_text += entry[2]

        self.rich_text.render_text(
            card_image,
            parsed_text,
            region,
            font=font.get('font', 'regular'),
            font_size=font.get('size', 32),
            fill=font.get('color', '#231f20'),
            outline=font.get('outline'),
            outline_fill=font.get('outline_color'),
            alignment=font.get('alignment', 'left'),
            project=side.card.project,
        )

    def get_implicit_illustration_scale(self, side):
        """ Returns the implicit zoom level of a given illustration path for a given side.
        """
        illustration_scale = float(side.get('illustration_scale', 0))
        if illustration_scale:
            return illustration_scale

        illustration_path = side.get('illustration')
        if not illustration_path:
            return None
        illustration_path = Path(illustration_path)
        if not illustration_path.is_absolute():
            illustration_path = side.card.project.find_file(illustration_path)
        if not illustration_path:
            return None

        illustration = self.get_illustration_cached(illustration_path)
        region = Region(side.get('illustration_region'), 1)

        # Calculate scaling
        illustration_scale = max(
            region.height / illustration.height,
            region.width / illustration.width
        )
        return illustration_scale


def renderer_for_card(base_renderer, card):
    """A CardRenderer honoring `card`'s own language override, if any.

    Reuses `base_renderer` unchanged when the card has no override or it
    already matches the renderer's locale.
    """
    if not card.language or card.language == base_renderer.locale:
        return base_renderer
    return CardRenderer(
        locale=card.language,
        hyphenation_enabled=base_renderer.hyphenation_enabled,
        french_punctuation=base_renderer.french_punctuation
    )
