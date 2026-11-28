"""Line styles: `:::` lines that style whole lines / paragraphs.

Card text has two kinds of markup (project format 1 and later):

* text styles, `<tag>text</tag>` -- anything that can apply to some characters
  of a line and not others: `<b>`, `<i>`, `<font "x">`, `<size 30>`,
  `<color "red">`, icons, ...
* line styles, a line of its own starting with `:::` -- what applies to whole
  lines: alignment, indentation, blockquotes, rules, vertical spacing:

      ::: center, indent 40
      These lines are centered and indented.
      :::
      Back to normal.

  Options are separated by commas, an option's parameters by spaces. Most
  options open a block that lasts until a bare `:::` line closes it; blocks
  nest, like the guide format's `:::` blocks. `margin`, `hr` and `valign`
  happen once, where they are, and open nothing.

The tokenizer (parser.py) turns each `:::` line into layout tokens with
`line_style_tokens`. There are no tag spellings of line styles: the older
`<center>`, `<indent 40>`, `<hr>`, ... tags are rewritten by the format 1
upgrade (`legacy_to_line_styles`, used by shoggoth/version_upgrades.py) and
otherwise not understood.

No Qt in here.
"""
import logging
import re

from shoggoth.renderer.richtext.model import Align, Token, TokenType

logger = logging.getLogger('shoggoth')

LINE_STYLE_RE = re.compile(r'^[ \t]*:::(?P<options>[^\n]*)$')

_ALIGN_OPTIONS = {'left': Align.LEFT, 'center': Align.CENTER, 'right': Align.RIGHT}
_QUOTE_OPTIONS = ('blockquote', 'story')
_VALIGN_VALUES = ('top', 'center', 'bottom')

# Every option, for the editor's completion and highlighting.
LINE_STYLE_OPTIONS = ('left', 'center', 'right', 'indent', 'blockquote', 'story',
                      'margin', 'hr', 'valign')


def is_line_style(line):
    return LINE_STYLE_RE.match(line) is not None


def parse_options(text):
    """ '::: center, indent 40' (or just what follows the colons) ->
        [('center', []), ('indent', ['40'])]. """
    match = LINE_STYLE_RE.match(text)
    if match:
        text = match['options']
    options = []
    for part in text.split(','):
        words = part.split()
        if words:
            options.append((words[0].lower(), words[1:]))
    return options


def _number(params):
    if params and re.fullmatch(r'\d+', params[0]):
        return int(params[0])
    return None


def _translate(options):
    """ (opening tokens, closing tokens, one-off tokens, is_rule) for one
        line's options. Unknown or malformed options are skipped (and logged). """
    opening, closing, once, rule = [], [], [], False
    for name, params in options:
        if name in _ALIGN_OPTIONS:
            opening.append(Token(TokenType.ALIGN, _ALIGN_OPTIONS[name], start=True))
            closing.insert(0, Token(TokenType.ALIGN, _ALIGN_OPTIONS[name], start=False))
        elif name in _QUOTE_OPTIONS:
            opening.append(Token(TokenType.STORY, 'quote', start=True))
            closing.insert(0, Token(TokenType.STORY, 'quote', start=False))
        elif name == 'indent' and _number(params) is not None:
            opening.append(Token(TokenType.INDENT_PUSH, _number(params)))
            closing.insert(0, Token(TokenType.INDENT_POP))
        elif name == 'margin' and _number(params) is not None:
            once.append(Token(TokenType.MARGIN, _number(params)))
        elif name == 'valign':
            value = (params[0].lower() if params else 'center')
            if value in _VALIGN_VALUES:
                once.append(Token(TokenType.VALIGN, value))
            else:
                logger.debug('unknown valign value %r', value)
        elif name == 'hr':
            rule = True
        else:
            logger.debug('unknown line style %r', name)
    return opening, closing, once, rule


def line_style_tokens(line, stack):
    """ The tokens one `:::` line stands for, as a list of (tokens, is_rule)
        source lines: an `hr` is a line of its own (so it is drawn as a rule
        between paragraphs), everything else is a line of control tokens
        only, which takes no vertical space. `stack` holds the closing tokens
        of the blocks still open and is updated in place: a bare `:::` closes
        the innermost one (a stray one does nothing). """
    options = parse_options(line)
    if not options:
        return [(stack.pop(), False)] if stack else []
    opening, closing, once, rule = _translate(options)
    lines = []
    if rule:
        lines.append(([Token(TokenType.HR)], True))
    if once or opening:
        lines.append((once + opening, False))
    if opening:
        stack.append(closing)
    return lines


def export_line_styles(text, quote_tags=('<blockquote>', '</blockquote>'), rule='<hr>'):
    """ Text for exports with their own markup (arkham.build): `:::` lines
        removed, blockquotes as `quote_tags` glued to the first and last line
        they cover, `hr` as `rule` on its own line. Alignment, indents,
        margins and vertical alignment have no equivalent there and are
        dropped. """
    if not text or ':::' not in text:
        return text
    out = []            # finished lines
    pending = ''        # opening tags waiting for the next text line
    stack = []          # per open block: its closing tag ('' if none)
    for line in text.split('\n'):
        if not is_line_style(line):
            if line != '':
                line, pending = pending + line, ''
            out.append(line)
            continue
        options = parse_options(line)
        if not options:
            closing = stack.pop() if stack else ''
            if closing:
                if not pending and out and out[-1] != '':
                    out[-1] += closing
                else:
                    pending += closing
            continue
        names = [name for name, _ in options]
        if 'hr' in names:
            out.append(pending + rule)
            pending = ''
        quote = any(name in _QUOTE_OPTIONS for name in names)
        if quote:
            pending += quote_tags[0]
        if any(name in _ALIGN_OPTIONS or name in _QUOTE_OPTIONS
               or (name == 'indent' and _number(params) is not None)
               for name, params in options):
            stack.append(quote_tags[1] if quote else '')
    if pending:
        if out and out[-1] != '':
            out[-1] += pending
        else:
            out.append(pending)
    return '\n'.join(out)


def strip_line_styles(text):
    """ Text without its `:::` lines, for places that show plain text. """
    if not text or ':::' not in text:
        return text
    return '\n'.join(line for line in text.split('\n') if not is_line_style(line))


# ── Converting the older tags (the format 1 upgrade) ─────────────────────────

_LEGACY_RE = re.compile(
    r'<(?P<open>left|center|right|blockquote)>'
    r'|</(?P<close>left|center|right|blockquote|indent)>'
    r'|<indent (?P<indent>\d+)>'
    r'|<margin (?P<margin>\d+)(?:\s\d+)*>'
    r'|<(?P<hr>hr)>'
    r'|<align (?P<align>top|center|bottom)>'
    r'|<(?P<valign>valign)>',
    flags=re.IGNORECASE)


def has_legacy_line_tags(text):
    return isinstance(text, str) and _LEGACY_RE.search(text) is not None


def _close_block(kind, stack):
    """ `:::` lines for an older closing tag of `kind` ('center', 'indent',
        'blockquote', ...). The older tags closed by name, `:::` closes the
        innermost block: blocks opened inside the one being closed are closed
        too and opened again, and the other options of a block opened on the
        same line (`<center><blockquote>`) carry on. A closing tag with
        nothing of its kind open did nothing and gives nothing. """
    for index in range(len(stack) - 1, -1, -1):
        if any(option.split()[0] == kind for option in stack[index]):
            break
    else:
        return []
    block = stack[index]
    position = max(i for i, option in enumerate(block) if option.split()[0] == kind)
    rest = block[:position] + block[position + 1:]
    inner = stack[index + 1:]
    lines = [':::'] * (len(stack) - index)
    del stack[index:]
    for reopened in ([rest] if rest else []) + inner:
        lines.append('::: ' + ', '.join(reopened))
        stack.append(reopened)
    return lines


def _directive_lines(tags, stack):
    """ `:::` lines for a run of older tags, in order: openings (and one-off
        options) gather on one line, closing tags close what they opened
        (`_close_block`). `stack` holds the open blocks (their options) and
        is updated in place. """
    lines, options, block = [], [], []

    def flush():
        if options:
            lines.append('::: ' + ', '.join(options))
            if block:
                stack.append(list(block))
        options.clear()
        block.clear()

    for match in tags:
        if match['close']:
            flush()
            lines.extend(_close_block(match['close'].lower(), stack))
        elif match['hr']:
            flush()
            lines.append('::: hr')
        elif match['open']:
            options.append(match['open'].lower())
            block.append(match['open'].lower())
        elif match['indent']:
            options.append(f'indent {match["indent"]}')
            block.append(f'indent {match["indent"]}')
        elif match['margin']:
            options.append(f'margin {match["margin"]}')
        elif match['align']:
            options.append(f'valign {match["align"].lower()}')
        else:
            options.append('valign center')
    flush()
    return lines


_ONE_OFF = ('margin', 'valign', 'hr')


def _drop_empty_blocks(lines):
    """ Removes blocks that close right after they open (`::: center` then
        `:::`): they style nothing. One-off options on such a line stay. """
    changed = True
    while changed:
        changed = False
        for index in range(len(lines) - 1):
            options = parse_options(lines[index]) if is_line_style(lines[index]) else []
            if options and lines[index + 1].strip() == ':::':
                once = [' '.join([name, *params]) for name, params in options if name in _ONE_OFF]
                if len(once) == len(options):
                    continue        # opened no block: the `:::` closes an earlier one
                lines[index:index + 2] = ['::: ' + ', '.join(once)] if once else []
                changed = True
                break
    return lines


def legacy_to_line_styles(text):
    """ Rewrites the older line-level tags (`<center>...</center>`,
        `<indent 40>...</indent>`, `<blockquote>`, `<margin N>`, `<hr>`,
        `<align X>`/`<valign>`) as `:::` lines, keeping the layout.

        The renderer gives a line the alignment and indent in effect where
        the line *ends*. So a line's tags go on `:::` lines above it, wherever
        in the line they were -- except on the last line, which ends at its
        last character: tags after that come below it. `<center>B</center>`
        followed by more lines therefore becomes plain `B`: that is how it
        was drawn (left-aligned). A blockquote is the exception: a line was
        quoted when any of its text was, so a `</blockquote>` after text goes
        below that line (`<blockquote>Story</blockquote>` stays quoted). An
        `<hr>` amid text gets a line of its own. Text without such tags comes
        back unchanged. """
    if not has_legacy_line_tags(text):
        return text
    lines = []
    for line in text.split('\n'):
        # an <hr> sharing its line with text gets a line of its own first
        parts = re.split(r'[ \t]*(<hr>)[ \t]*', line, flags=re.IGNORECASE)
        lines.extend([part for part in parts if part] if len(parts) > 1 else parts)
    out, stack = [], []
    for index, line in enumerate(lines):
        matches = list(_LEGACY_RE.finditer(line))
        if not matches:
            out.append(line)
            continue
        plain = _LEGACY_RE.sub('', line)
        if not plain:                       # a line of tags only: no line drawn
            out.extend(_directive_lines(matches, stack))
            continue
        if index == len(lines) - 1:
            # ends at its last character: what comes after styles nothing here
            last_text = max(i for i in range(len(line)) if not any(m.start() <= i < m.end() for m in matches))
            before = [m for m in matches if m.start() < last_text]
            after = [m for m in matches if m.start() > last_text]
        else:
            before, after = matches, []
        # a line with quoted text is quoted: closing after text waits for the line's end
        first_text = min(i for i in range(len(line)) if not any(m.start() <= i < m.end() for m in matches))
        late_quotes = [m for m in before if (m['close'] or '').lower() == 'blockquote' and m.start() > first_text]
        before = [m for m in before if m not in late_quotes]
        after = late_quotes + after
        out.extend(_directive_lines(before, stack))
        out.append(plain)
        out.extend(_directive_lines(after, stack))
    return '\n'.join(_drop_empty_blocks(out))
