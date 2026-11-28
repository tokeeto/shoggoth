"""Markup string -> layout pieces.

`_tokenize` scans the string into `Token`s (running the string/token pre- and
post-passes in `preprocess`). `_resolve_to_pieces` then folds every style-only
token (`<b>`, `<font>`, `<color>`, `<size>`, `<u>`, `<dbl>`, `<s>`, and the alignment/
indent/quote tokens of `:::` line styles) into the `Style` of the pieces it covers
and drops it, so
the layout engine only sees space-occupying pieces (`TEXT`, `SPACE`, `ICON`,
`IMAGE`, `HR`), flow breaks (`BREAK`, `PAR`, `HR_BREAK`, `VSPACE`) and the
`VALIGN` marker.
"""

from PIL import ImageColor

from shoggoth.renderer.richtext import preprocess
from shoggoth.renderer.richtext.line_styles import is_line_style, line_style_tokens
from shoggoth.renderer.richtext.model import (
    Align, Piece, PieceType, Style, Token, TokenType,
)
from shoggoth.renderer.richtext.tags import (
    COLOR_RE, FONT_RE, IMAGE_RE, SIZE_RE, SPACING_RE,
    parse_tag_attributes, trie_match,
)

_TAG_STARTS = ('<', '[', ']')
_RUN_STOPS = frozenset('<[] \n')


def parse_pieces(text, tags, resources, *, base_font='regular',
                 alignment=Align.LEFT, project=None, french_punctuation=False):
    tokens = _tokenize(text, tags, resources, project=project,
                       french_punctuation=french_punctuation)
    return _resolve_to_pieces(tokens, base_font, alignment)


def _tokenize(text, tags, resources, *, project, french_punctuation):
    text = preprocess.expand_bullet_shorthand(text)
    text = preprocess.apply_smart_quotes(text)
    for tag, replacement in tags.replacement_order:
        text = text.replace(tag, replacement)

    # One token list per source line. A `:::` line becomes a line of control
    # tokens only, which takes no vertical space (collapse_control_lines);
    # consecutive ones share one line, since a run of control-only lines at
    # the end would otherwise leave an empty paragraph behind.
    lines = []
    open_blocks = []
    after_line_style = False
    for line in text.split('\n'):
        if not is_line_style(line):
            lines.append(_tokenize_line(line, tags, resources, project))
            after_line_style = False
            continue
        for line_tokens, is_rule in line_style_tokens(line, open_blocks):
            if after_line_style and not is_rule:
                lines[-1].extend(line_tokens)
            else:
                lines.append(list(line_tokens))
            after_line_style = not is_rule

    tokens = []
    for index, line_tokens in enumerate(lines):
        if index:
            tokens.append(Token(TokenType.NEWLINE))
        tokens.extend(line_tokens)

    if french_punctuation:
        tokens = preprocess.merge_french_spacing(tokens)
    tokens = preprocess.collapse_control_lines(tokens)
    tokens = preprocess.merge_hr_breaks(tokens)
    return tokens


def _tokenize_line(text, tags, resources, project):
    formatting_trie = tags.formatting_trie
    icon_trie = tags.icon_trie
    tokens = []
    position = 0
    length = len(text)

    while position < length:
        character = text[position]

        if character == ' ':
            tokens.append(Token(TokenType.TEXT, ' '))
            position += 1
            continue

        if character in _TAG_STARTS:
            payload, matched_length = trie_match(formatting_trie, text, position)
            if payload is not None:
                tokens.append(payload)
                position += matched_length
                continue

            glyph, matched_length = trie_match(icon_trie, text, position)
            if glyph is not None:
                tokens.append(Token(TokenType.FONT_ICON, glyph))
                position += matched_length
                continue

            if character == '<':
                consumed = _match_parametric(text[position:], tokens, resources, project)
                if consumed:
                    position += consumed
                    continue

        start = position
        position += 1
        while position < length and text[position] not in _RUN_STOPS:
            position += 1
        tokens.append(Token(TokenType.TEXT, text[start:position]))
    return tokens


def _match_parametric(remaining, tokens, resources, project):
    """Try the argument-carrying `<...>` tags at the start of `remaining`.
    Appends a token and returns the consumed character count, or 0 for no match."""
    match = SIZE_RE.match(remaining)
    if match:
        tokens.append(Token(TokenType.SIZE, int(match[1])))
        return len(match[0])

    match = SPACING_RE.match(remaining)
    if match:
        tokens.append(Token(TokenType.LETTER_SPACING, float(match[1])))
        return len(match[0])

    match = FONT_RE.match(remaining)
    if match:
        font_key, missing = resources.resolve_font(match[1], project=project)
        tokens.append(Token(TokenType.FONT_PUSH, font=font_key, strike=missing))
        return len(match[0])

    match = COLOR_RE.match(remaining)
    if match:
        tokens.append(Token(TokenType.COLOR_PUSH, _parse_color(match[1])))
        return len(match[0])

    if remaining.startswith('</color>'):
        tokens.append(Token(TokenType.COLOR_POP))
        return len('</color>')

    if remaining.startswith('</font>'):
        tokens.append(Token(TokenType.FONT_POP))
        return len('</font>')

    if remaining.startswith('</size>'):
        tokens.append(Token(TokenType.SIZE_POP))
        return len('</size>')

    match = IMAGE_RE.match(remaining)
    if match:
        attributes = parse_tag_attributes(match[0])
        source = attributes.get('src')
        if source is not None:
            resolved = project.find_file(source) if project else None
            tokens.append(Token(TokenType.IMAGE_ICON,
                                value=str(resolved) if resolved else source,
                                color=attributes.get('color')))
        return len(match[0])

    return 0


def _parse_color(value):
    """A `<color "...">` value (any Pillow color: name, hex, `rgb(...)`, ...)
    as '#rrggbb' or '#rrggbbaa', which both Pillow and CSS (PDF text overlays)
    understand. None for something that isn't a color: the text keeps the
    color it had."""
    try:
        rgb = ImageColor.getrgb(value.strip())
    except ValueError:
        print(f'Unknown text color: {value!r}')
        return None
    return '#' + ''.join(f'{channel:02x}' for channel in rgb)


def _resolve_to_pieces(tokens, base_font, base_align):
    # Scoped style state. <b>/<i>/... push `font` alone; <font "..."> pushes
    # `font` and `strike` together (a found font leaves an outer <s> in effect).
    state = {'font': base_font, 'strike': False, 'underline': False,
             'align': base_align, 'indent': 0, 'size': None, 'color': None}
    stacks = {key: [] for key in state}

    def push(key, value):
        stacks[key].append(state[key])
        state[key] = value

    def pop(key, default):
        state[key] = stacks[key].pop() if stacks[key] else default

    def set_scope(key, value, start, default):
        push(key, value) if start else pop(key, default)

    quote = False
    dbl_armed = False          # </dbl> seen; twin underline goes under this line
    line_start = 0             # index in `pieces` of this line's first entry

    pieces = []

    def current_style():
        return Style(state['font'], state['size'], state['underline'], dbl_armed,
                     state['strike'], state['align'], state['indent'], quote,
                     state['color'])

    def add(piece_type, **fields):
        pieces.append(Piece(piece_type, current_style(), **fields))

    def line_break(piece_type):
        nonlocal dbl_armed, line_start
        pieces.append(Piece(piece_type, current_style()))
        dbl_armed = False
        line_start = len(pieces)

    for token in tokens:
        kind = token.type

        if kind is TokenType.NEWLINE:
            line_break(PieceType.PAR)
        elif kind is TokenType.HR_BREAK:
            line_break(PieceType.HR_BREAK)
        elif kind is TokenType.BREAK:
            line_break(PieceType.BREAK)
        elif kind is TokenType.TEXT:
            add(PieceType.SPACE) if token.value == ' ' else add(PieceType.TEXT, text=token.value)
        elif kind is TokenType.FONT_ICON:
            add(PieceType.ICON, glyph=token.value)
        elif kind is TokenType.IMAGE_ICON:
            add(PieceType.IMAGE, src=token.value, color=token.color)
        elif kind is TokenType.HR:
            add(PieceType.HR)
        elif kind is TokenType.MARGIN:
            pieces.append(Piece(PieceType.VSPACE, px=token.value))
        elif kind is TokenType.LETTER_SPACING:
            pieces.append(Piece(PieceType.LETTER_SPACING, spacing=token.value))
        elif kind is TokenType.VALIGN:
            if token.value != 'top':    # top is where text goes anyway
                pieces.append(Piece(PieceType.VALIGN, valign=token.value))
        elif kind is TokenType.FORMAT:
            set_scope('font', token.value, token.start, base_font)
        elif kind is TokenType.ALIGN:
            set_scope('align', token.value, token.start, base_align)
        elif kind is TokenType.STORY:
            push('font', 'italic') if token.start else pop('font', base_font)
            quote = token.start
        elif kind is TokenType.UNDERLINE:
            set_scope('underline', True, token.start, False)
        elif kind is TokenType.STRIKE:
            set_scope('strike', True, token.start, False)
        elif kind is TokenType.DBL_UNDERLINE:
            # </dbl> arms a twin underline for its line: retro-mark every piece
            # already on the line, and keep it armed for any that still follow.
            if not token.start:
                dbl_armed = True
                for index in range(line_start, len(pieces)):
                    pieces[index] = pieces[index]._replace(
                        style=pieces[index].style._replace(dbl_underline=True))
        elif kind is TokenType.FONT_PUSH:
            push('font', token.font)
            push('strike', token.strike or state['strike'])
        elif kind is TokenType.FONT_POP:
            pop('font', base_font)
            pop('strike', False)
        elif kind is TokenType.SIZE:
            push('size', token.value)
        elif kind is TokenType.SIZE_POP:
            pop('size', None)
        elif kind is TokenType.INDENT_PUSH:
            push('indent', token.value)
        elif kind is TokenType.INDENT_POP:
            pop('indent', 0)
        elif kind is TokenType.COLOR_PUSH:
            # an invalid color keeps the current one, but still pairs with </color>
            push('color', token.value or state['color'])
        elif kind is TokenType.COLOR_POP:
            pop('color', None)

    return pieces
