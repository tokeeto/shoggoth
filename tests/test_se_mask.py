"""SE mask mode: the art cut to its region with a short fade at the edges."""
import numpy as np
from PIL import Image

from shoggoth.util.shape_alpha import se_edge_fade


def test_cut_to_the_box_and_faded_at_the_edges():
    art = Image.new('RGB', (400, 300), (10, 200, 30))
    faded = se_edge_fade(art, 50, 40, 200, 100)
    assert faded.size == (200, 100) and faded.mode == 'RGBA'
    alpha = np.asarray(faded.getchannel('A'))
    assert alpha[50, 100] == 255                 # the middle is untouched
    assert alpha[0, 100] < 40 and alpha[50, 0] < 40 and alpha[0, 0] < 40   # edges fade out
    assert (alpha[:, 100] == 255).sum() > 80     # the fade is short
    assert faded.getpixel((100, 50))[:3] == (10, 200, 30)


def test_a_box_reaching_past_the_art_is_transparent_there():
    art = Image.new('RGB', (100, 100), 'red')
    faded = se_edge_fade(art, 50, 0, 100, 100)
    alpha = np.asarray(faded.getchannel('A'))
    assert alpha[50, 75] == 0 and alpha[50, 25] == 255
