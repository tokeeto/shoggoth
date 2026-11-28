"""`:::` line styles (project format 1): parsing, what they render as, and
the upgrade from the older line-level tags. No asset pack needed: compared
are the layout pieces, not pixels."""
import pytest

from shoggoth.renderer.richtext import parser
from shoggoth.renderer.richtext.line_styles import (
    expand_line_styles, legacy_to_line_styles, parse_options, strip_line_styles,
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


def test_options_are_split_on_commas_and_spaces():
    assert parse_options('::: center, indent 40,  margin 10 20') == [
        ('center', []), ('indent', ['40']), ('margin', ['10', '20'])]
    assert parse_options(':::') == []


@pytest.mark.parametrize('line_styles, tags', [
    ('::: center\nCentered\n:::\nAfter', '<center>\nCentered\n</center>\nAfter'),
    ('Before\n::: right\nRight', 'Before\n<right>Right'),
    ('::: indent 40\nA\nB\n:::\nC', '<indent 40>\nA\nB\n</indent>\nC'),
    ('::: blockquote\nStory\n::: right\n— author\n:::\n:::', '<blockquote>Story\n<right>— author</right></blockquote>'),
    ('::: center, indent 20\nBoth\n:::', '<center><indent 20>Both</indent></center>'),
    ('A\n::: hr\nB', 'A\n<hr>\nB'),
    ('::: valign bottom\nLow', '<align bottom>Low'),
    ('::: margin 30\nSpaced', '<margin 30>Spaced'),
    ('::: center\n\nAfter a blank line', '<center>\n\nAfter a blank line'),
])
def test_line_styles_lay_out_like_the_tags_they_replace(line_styles, tags):
    assert pieces(line_styles) == pieces(tags)


def test_every_line_of_a_block_gets_its_style():
    """ Unlike `<center>B</center>` + newline, which left B's line left-aligned
        (a line takes the alignment of the break that ends it). """
    result = pieces('::: center\nA\nB\n:::\nC')
    aligns = [(piece.type.name, piece.style.align.value) for piece in result]
    assert aligns == [('TEXT', 'center'), ('PAR', 'center'), ('TEXT', 'center'),
                      ('PAR', 'center'), ('TEXT', 'left')]


def test_glued_expansion_leaves_no_empty_lines():
    assert expand_line_styles('::: center\nA\n:::\nB', glue=True) == '<center>A</center>\nB'
    assert expand_line_styles('A\n::: hr\nB', glue=True) == 'A\n<hr>\nB'


def test_a_line_style_line_takes_no_space():
    assert pieces('A\n::: center\nB') == pieces('A\n<center>B')
    assert pieces('::: center\nB') == pieces('<center>B')


def test_unknown_options_and_stray_closings_are_ignored():
    assert pieces('::: sparkle\nText\n:::\n:::') == pieces('Text')


def test_text_styles_are_untouched():
    text = '<b>Bold</b> and <i>italic</i> <action> <size 30>small</size>'
    assert expand_line_styles(text) == text
    assert legacy_to_line_styles(text) == text


def test_strip_line_styles():
    assert strip_line_styles('::: center\nA\n:::\nB') == 'A\nB'


LEGACY = [
    '<center>Centered</center>',
    '<center>Only',
    '<indent 20>\nA\nB\n</indent>\nC',
    'A\n<hr>\nB',
    '<blockquote>Story\n<right>— author</right></blockquote>',
    '<align bottom>Text',
    '<valign>Middle',
    '<center><b>Bold</b></center>',
    '<margin 20>Hi',
    '<CENTER>Upper case</CENTER>',
    '<center>\n\nB',
    '<center>\nA\n</center>\nB',
    # a line takes the alignment in effect where it ends -- these quirks stay
    '<center>Centered</center>\nAfter',
    'A\n<center>B</center>\nC',
    'Left <center>middle',
    'Play: <center>Not today.</center>',
    '<center>X\n<right>Y</right>\nZ</center>',
    'Line one\n<center>Two</center>\n\n<right>Three</right>',
]


@pytest.mark.parametrize('legacy', LEGACY)
def test_upgrade_keeps_the_layout(legacy):
    converted = legacy_to_line_styles(legacy)
    assert '<center>' not in converted.lower() and '<hr>' not in converted
    assert lines(converted) == lines(legacy)
    # running it again changes nothing
    assert legacy_to_line_styles(converted) == converted


def test_upgrade_gives_an_hr_its_own_line():
    assert legacy_to_line_styles('A <hr> B') == 'A\n::: hr\nB'


def test_upgrade_drops_blocks_that_styled_nothing():
    # `</center>` before the newline: B was drawn left-aligned
    assert legacy_to_line_styles('<center>B</center>\nC') == 'B\nC'


def test_upgrade_puts_a_tag_in_the_middle_of_a_line_above_it():
    assert legacy_to_line_styles('Left <center>middle') == '::: center\nLeft middle'
