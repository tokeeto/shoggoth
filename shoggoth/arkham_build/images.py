from collections.abc import Iterable
from pathlib import Path

from PIL import Image

from shoggoth.arkham_build.cards import ImageTarget
from shoggoth.arkham_build.thumbnails import THUMBNAIL_SIZE, extract_thumbnail
from shoggoth.arkham_build.upload_adapters import UploadAdapter
from shoggoth.card import Card
from shoggoth.renderer.card_renderer import CardRenderer, renderer_for_card, trim_dimensions

# arkham.build decides the format, like TTS does: card sides at full
# resolution without bleed, plus a small square thumbnail per side.
AB_IMAGE_FORMAT = "webp"
AB_IMAGE_QUALITY = 85
AB_THUMBNAIL_QUALITY = 95
# Pixel size of a vertical card side (render_card_side's defaults, no bleed).
AB_IMAGE_SIZE = trim_dimensions({"width": 1500, "trim": "mtg"})
AB_THUMBNAIL_SIZE = THUMBNAIL_SIZE


def export_card_images(
    card: Card,
    targets: Iterable[ImageTarget],
    adapter: UploadAdapter,
    renderer: CardRenderer,
    *,
    render: bool = True,
) -> None:
    """Save (or, with `render` off, reuse) each side's image and thumbnail
    and point the records at them. Without `render`, a side is still
    rendered when either of its files is missing."""
    renderer = renderer_for_card(renderer, card)

    for target in targets:
        filename = f"{card.id}{target.file_suffix}.{AB_IMAGE_FORMAT}"
        thumbnail_filename = f"{card.id}{target.file_suffix}_thumbnail.{AB_IMAGE_FORMAT}"
        image_path = adapter.export_file(filename)
        thumbnail_path = adapter.export_file(thumbnail_filename)

        if render or not (image_path.exists() and thumbnail_path.exists()):
            with renderer.render_card_side(card, target.face, include_bleed=False) as image:
                _save_webp(image, image_path, AB_IMAGE_QUALITY)

                with extract_thumbnail(image, target.face, target.card_type) as thumbnail:
                    _save_webp(thumbnail, thumbnail_path, AB_THUMBNAIL_QUALITY)

        prefix = target.field_prefix
        record = target.record

        record[f"{prefix}image_url"] = adapter.image_url(filename)
        record[f"{prefix}thumbnail_url"] = adapter.image_url(thumbnail_filename)


def _save_webp(image: Image.Image, path: Path, quality: int) -> None:
    image.save(path, format="WEBP", quality=quality, method=6)
