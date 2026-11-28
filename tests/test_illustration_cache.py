"""The finished (masked/shaped) illustration layer is cached between renders,
so edits that don't touch the illustration skip the masking work."""
from types import SimpleNamespace

from PIL import Image

from shoggoth.files import path_key
from shoggoth.renderer import CardRenderer


class FakeSide(dict):
    def __init__(self, folder, **values):
        super().__init__(values)
        project = SimpleNamespace(find_file=lambda p: folder / p)
        self.card = SimpleNamespace(project=project)

    def get_class(self):
        return 'guardian'


def _setup(tmp_path):
    Image.new('RGB', (200, 300), (200, 30, 30)).save(tmp_path / 'art.png')
    shape = Image.new('RGBA', (200, 300), (0, 0, 0, 255))
    shape.paste((255, 255, 255, 255), (50, 50, 150, 250))
    shape.save(tmp_path / 'shape.png')
    side = FakeSide(tmp_path, illustration='art.png', illustration_shape='shape.png',
                    illustration_region={'x': 10, 'y': 10, 'width': 100, 'height': 150})
    renderer = CardRenderer()
    builds = []
    original = renderer._build_illustration_layer

    def counting(*args, **kwargs):
        builds.append(args)
        return original(*args, **kwargs)

    renderer._build_illustration_layer = counting
    return renderer, side, builds


def _render(renderer, side):
    card = Image.new('RGB', (300, 400), 'white')
    renderer.render_illustration(card, side)
    return card


def test_unrelated_edits_reuse_the_layer(tmp_path):
    renderer, side, builds = _setup(tmp_path)
    first = _render(renderer, side)
    side['text'] = 'something else'
    second = _render(renderer, side)
    assert len(builds) == 1
    assert first.tobytes() == second.tobytes()


def test_illustration_changes_rebuild(tmp_path):
    renderer, side, builds = _setup(tmp_path)
    _render(renderer, side)
    side['illustration_pan_x'] = 5
    _render(renderer, side)
    side['illustration_mirror'] = True
    _render(renderer, side)
    assert len(builds) == 3


def test_changed_files_drop_the_layer(tmp_path):
    renderer, side, builds = _setup(tmp_path)
    _render(renderer, side)
    renderer.invalidate_files([tmp_path / 'shape.png'])
    _render(renderer, side)
    assert len(builds) == 2


def test_cache_hits_still_report_the_files_used(tmp_path):
    renderer, side, _ = _setup(tmp_path)
    _render(renderer, side)
    used = set()
    with renderer.track_files(lambda p: used.add(path_key(p))):
        _render(renderer, side)
    assert {path_key(tmp_path / 'art.png'), path_key(tmp_path / 'shape.png')} <= used
