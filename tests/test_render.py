"""
Renders both sides of every sample card (one per card type the asset pack
ships, plus the value matrices) with strict field checking on, and compares a
coarse fingerprint of each image to the accepted one.

It answers two questions without anyone having to look: "does every card type
still render at all" and "did this change alter how something looks". The
fingerprint is a tiny greyscale thumbnail, so anti-aliasing noise passes and a
moved or missing element doesn't (a pure change of hue can slip through). When it fails, the images are
written to tests/render_output/ for a look.
"""
import json
import logging
from pathlib import Path

import pytest
from PIL import Image

from shoggoth.files import asset_dir
from shoggoth.renderer import CardRenderer

import sample_project

pytestmark = pytest.mark.assets

FINGERPRINT_FILE = Path(__file__).parent / 'snapshots' / 'render_fingerprints.json'
OUTPUT_DIR = Path(__file__).parent / 'render_output'
GRID = (12, 16)
# how far (0-255) the brightness of any one cell may drift before two renders
# count as different
TOLERANCE = 8
SIZE = dict(width=375, height=525, bleed=9)


def fingerprint(image):
    return image.convert('L').resize(GRID, Image.Resampling.BOX).tobytes().hex()


def difference(a, b):
    """ The largest brightness difference between matching cells. """
    a, b = bytes.fromhex(a), bytes.fromhex(b)
    if len(a) != len(b):
        return 255
    return max(abs(x - y) for x, y in zip(a, b))


@pytest.fixture(scope='module')
def rendered(tmp_path_factory):
    project = sample_project.build(tmp_path_factory.mktemp('sample'))
    renderer = CardRenderer()
    failures, images = [], {}

    # The renderer logs a failing step and carries on with the rest of the
    # card, which is right for users and would hide every problem here.
    class Collect(logging.Handler):
        def emit(self, record):
            detail = f': {record.exc_info[1]!r}' if record.exc_info else ''
            failures.append(f'{key}: {record.getMessage()}{detail}')

    handler = Collect(level=logging.ERROR)
    logging.getLogger().addHandler(handler)
    try:
        for card in project.get_all_cards():
            for side_name in ('front', 'back'):
                key = f'{card.name} / {side_name}'
                try:
                    images[key] = renderer.render_card_side(card, getattr(card, side_name), **SIZE)
                except Exception as e:  # collect them all: one broken type shouldn't hide another
                    failures.append(f'{key}: {type(e).__name__}: {e}')
    finally:
        logging.getLogger().removeHandler(handler)
    return images, sorted(set(failures))


def test_every_card_type_renders(rendered, snapshot):
    """ No render step may fail. The steps that already fail for some sample
        card are listed in snapshots/render_failures.json -- each is a real
        defect waiting to be fixed; a new one fails this test.
    """
    images, failures = rendered
    assert images
    snapshot('render_failures', [failure.replace(str(asset_dir), '<assets>') for failure in failures])


def test_renders_look_the_same(rendered, request):
    images, _ = rendered
    current = {key: fingerprint(image) for key, image in images.items()}
    if request.config.getoption('--snapshot-update'):
        FINGERPRINT_FILE.write_text(json.dumps(current, sort_keys=True, indent=0) + '\n', encoding='utf-8')
        return
    if not FINGERPRINT_FILE.exists():
        pytest.fail('no render fingerprints yet -- run pytest --snapshot-update')
    accepted = json.loads(FINGERPRINT_FILE.read_text(encoding='utf-8'))

    changed = []
    for key in sorted(set(current) | set(accepted)):
        if key not in accepted:
            changed.append(f'{key}: new')
        elif key not in current:
            changed.append(f'{key}: no longer rendered')
        else:
            amount = difference(current[key], accepted[key])
            if amount > TOLERANCE:
                changed.append(f'{key}: differs by {amount}')
    if changed:
        OUTPUT_DIR.mkdir(exist_ok=True)
        for line in changed:
            key = line.split(':')[0]
            if key in images:
                images[key].save(OUTPUT_DIR / (key.replace(' / ', '__').replace('/', '_') + '.png'))
        pytest.fail(
            f'{len(changed)} render(s) changed (images in tests/render_output/). If intended, '
            'run pytest --snapshot-update.\n  ' + '\n  '.join(changed), pytrace=False)
