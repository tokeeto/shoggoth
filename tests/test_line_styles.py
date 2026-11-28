"""`:::` line styles (project format 1): parsing, what they render as, and
the upgrade from the older line-level tags (which the renderer no longer
reads). No asset pack needed: compared are the layout pieces, not pixels."""
import pytest

from shoggoth.renderer.richtext import parser
from shoggoth.renderer.richtext.line_styles import (
    export_line_styles, legacy_to_line_styles, parse_options, strip_line_styles,
)
from shoggoth.renderer.richtext.tags import TagTable

TAGS = TagTable({})


def pieces(text):
    return parser.parse_pieces(text, TAGS, None)


_BREAKS = ('PAR', 'BREAK', 'HR_BREAK')


def lines(text):
    """ What gets drawn, line by line, the way the layout engine decides it
        (layout._close_line): a line's alignment, indent and quote come from
        the break that ends it -- or, for the last line, its last piece. Each
        piece keeps the rest of its style. """
    result, items = [], []

    def close(style):
        style = style or (items[-1].style if items else None)
        result.append((style.align.value if style else 'left', style.indent if style else 0,
                       bool(style and style.quote) or any(i.style.quote for i in items),
                       [(i.type.name, i.text, i.glyph, i.px, i.valign, i.style._replace(align=None, indent=0, quote=False))
                        for i in items]))
    for piece in pieces(text):
        if piece.type.name in _BREAKS:
            close(piece.style)
            result.append(piece.type.name)
            items = []
        else:
            items.append(piece)
    if items:
        close(None)
    return result


def shape(text):
    """ (align, indent, quote, words) per drawn line, and the breaks between. """
    return [entry if isinstance(entry, str) else
            (entry[0], entry[1], entry[2], ' '.join(item[1] for item in entry[3] if item[0] == 'TEXT' and item[1].strip()))
            for entry in lines(text)]


def test_options_are_split_on_commas_and_spaces():
    assert parse_options('::: center, indent 40,  margin 10 20') == [
        ('center', []), ('indent', ['40']), ('margin', ['10', '20'])]
    assert parse_options(':::') == []


def test_a_block_styles_every_line_until_it_closes():
    assert shape('::: center\nA\nB\n:::\nC') == [
        ('center', 0, False, 'A'), 'PAR', ('center', 0, False, 'B'), 'PAR', ('left', 0, False, 'C')]


def test_a_block_left_open_lasts_to_the_end():
    assert shape('Before\n::: right\nRight') == [
        ('left', 0, False, 'Before'), 'PAR', ('right', 0, False, 'Right')]


def test_indent_blockquote_and_combined_options():
    assert shape('::: indent 40\nA\n:::\nB') == [('left', 40, False, 'A'), 'PAR', ('left', 0, False, 'B')]
    assert shape('::: center, indent 20\nBoth\n:::') == [('center', 20, False, 'Both')]
    assert shape('::: blockquote\nStory\n::: right\nauthor\n:::\n:::\nRules') == [
        ('left', 0, True, 'Story'), 'PAR', ('right', 0, True, 'author'), 'PAR', ('left', 0, False, 'Rules')]
    assert shape('::: story\nX') == shape('::: blockquote\nX')


def test_blocks_nest():
    assert shape('::: indent 20\nA\n::: center\nB\n:::\nC\n:::\nD') == [
        ('left', 20, False, 'A'), 'PAR', ('center', 20, False, 'B'), 'PAR',
        ('left', 20, False, 'C'), 'PAR', ('left', 0, False, 'D')]


def test_one_off_options():
    assert shape('A\n::: hr\nB') == [('left', 0, False, 'A'), 'HR_BREAK', ('left', 0, False, 'B')]
    margin = [p for p in pieces('::: margin 30\nSpaced') if p.type.name == 'VSPACE']
    assert [p.px for p in margin] == [30]
    valign = [p.valign for p in pieces('::: valign bottom\nLow') if p.type.name == 'VALIGN']
    assert valign == ['bottom']
    assert [p.valign for p in pieces('::: valign\nMid') if p.type.name == 'VALIGN'] == ['center']


def test_a_line_style_line_takes_no_space():
    assert shape('A\n::: center\nB') == [('left', 0, False, 'A'), 'PAR', ('center', 0, False, 'B')]
    assert shape('::: center\nB') == [('center', 0, False, 'B')]
    # several in a row, also at the end
    assert shape('A\n:::\n::: right\nB\n:::\n:::') == shape('A\n::: right\nB')
    assert shape('A\n::: center\n\nB') == [('left', 0, False, 'A'), 'PAR', ('center', 0, False, ''), 'PAR',
                                           ('center', 0, False, 'B')]


def test_unknown_options_and_stray_closings_are_ignored():
    assert pieces('::: sparkle\nText\n:::\n:::') == pieces('Text')


def test_old_line_tags_are_plain_text_now():
    words = [p.text for p in pieces('<center>X</center>') if p.type.name == 'TEXT']
    assert ''.join(words) == '<center>X</center>'


def test_export_line_styles():
    assert export_line_styles('::: center\nA\n:::\nB') == 'A\nB'
    assert export_line_styles('A\n::: hr\nB') == 'A\n<hr>\nB'
    assert export_line_styles('::: blockquote\nStory\nmore\n:::\nRules') == (
        '<blockquote>Story\nmore</blockquote>\nRules')
    assert export_line_styles('::: blockquote, center\nS\n::: right\n- a\n:::\n:::') == (
        '<blockquote>S\n- a</blockquote>')
    text = '<b>Bold</b> and <i>italic</i>'
    assert export_line_styles(text) == text


def test_strip_line_styles():
    assert strip_line_styles('::: center\nA\n:::\nB') == 'A\nB'


# (old text, what the format 1 upgrade makes of it). Each pair was checked to
# lay out identically while the renderer still read the old tags. A line
# takes the alignment in effect where it *ends*, so `<center>B</center>`
# followed by a newline was drawn left-aligned: those tags simply go. A
# blockquote is different: a line was quoted when any of its text was.
LEGACY = [
    ('<center>Centered</center>', '::: center\nCentered\n:::'),
    ('<center>Only', '::: center\nOnly'),
    ('<indent 20>\nA\nB\n</indent>\nC', '::: indent 20\nA\nB\n:::\nC'),
    ('A\n<hr>\nB', 'A\n::: hr\nB'),
    ('<blockquote>Story\n<right>— author</right></blockquote>',
     '::: blockquote\nStory\n::: right\n— author\n:::\n:::'),
    ('<align bottom>Text', '::: valign bottom\nText'),
    ('<valign>Middle', '::: valign center\nMiddle'),
    ('<center><b>Bold</b></center>', '::: center\n<b>Bold</b>\n:::'),
    ('<margin 20>Hi', '::: margin 20\nHi'),
    ('<CENTER>Upper case</CENTER>', '::: center\nUpper case\n:::'),
    ('<center>\n\nB', '::: center\n\nB'),
    ('<center>\nA\n</center>\nB', '::: center\nA\n:::\nB'),
    ('<center>Centered</center>\nAfter', 'Centered\nAfter'),
    ('A\n<center>B</center>\nC', 'A\nB\nC'),
    ('Left <center>middle', '::: center\nLeft middle'),
    ('Play: <center>Not today.</center>', '::: center\nPlay: Not today.\n:::'),
    ('<center>X\n<right>Y</right>\nZ</center>', '::: center\nX\nY\nZ\n:::'),
    ('Line one\n<center>Two</center>\n\n<right>Three</right>', 'Line one\nTwo\n\n::: right\nThree\n:::'),
    ('A <hr> B', 'A\n::: hr\nB'),
    ('<blockquote>Story</blockquote>\nRules', '::: blockquote\nStory\n:::\nRules'),
    ('<blockquote>A\nB</blockquote>\nC', '::: blockquote\nA\nB\n:::\nC'),
    ('<blockquote>Story </blockquote>Rules\nMore', '::: blockquote\nStory Rules\n:::\nMore'),
    ('A\n</blockquote>B', 'A\nB'),
    ('<center><blockquote>A</blockquote></center>\nB', '::: blockquote\nA\n:::\nB'),
    ('<blockquote><center>A\nB</blockquote>\nC</center>', '::: blockquote, center\nA\nB\n:::\n::: center\nC\n:::'),
]


@pytest.mark.parametrize('legacy, expected', LEGACY)
def test_upgrade(legacy, expected):
    assert legacy_to_line_styles(legacy) == expected
    # running it again changes nothing
    assert legacy_to_line_styles(expected) == expected


def test_upgrade_leaves_text_styles_alone():
    text = '<b>Bold</b> and <i>italic</i> <action> <size 30>small</size>'
    assert legacy_to_line_styles(text) == text
