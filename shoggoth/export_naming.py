"""
File names for image exports that need to know about the other cards in the
export, not just the one being written.

`mpc_stems` builds the names the MPC Chrome extension (it fills a
MakePlayingCards order from a folder of images) reads:

    {order} {name}[-{conflict}][-x{copies}]-{side}.{format}

- order: the card's project number, three digits ("012"); 000 without one.
- name: the card's name. Acts and agendas are "Act 2" / "Agenda 1" instead,
  with the front's letter only when it isn't "a" ("Act 2c"). Old-style
  standalone rules cards (cards named "Rules") are "000 Rules p 1-2",
  "000 Rules p 3-4", ... in export order, two pages per card.
- conflict: 1, 2, ... on every card whose "{order} {name}" another card in
  the same export also has; left out otherwise.
- copies: the card's amount, only when more than 1 (and only when versions
  aren't exported separately: then each file is one copy).
- side: a (front) or b (back), added by the renderer (see
  CardRenderer._filename_base).

No Qt in here.
"""
import re

_INDEX_RE = re.compile(r'\s*(\d+)\s*([a-zA-Z]*)')
_TAG_RE = re.compile(r'<[^>]*>')
# not allowed in file names on Windows, or a path separator anywhere
_UNSAFE_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _clean(text):
    text = _TAG_RE.sub('', str(text))
    text = _UNSAFE_RE.sub('_', text)
    return ' '.join(text.split()).strip(' .') or 'Unnamed card'


def _order(card):
    """ The card's project number as three digits; a span ("5-6") counts
        from its first number. """
    match = re.match(r'\s*(\d+)', str(card.project_number or ''))
    return f'{int(match.group(1)):03d}' if match else '000'


def is_rules_card(card):
    return _clean(card.name).lower() == 'rules'


def _act_agenda_name(card):
    """ "Act 2" / "Agenda 1c", or None when the card isn't an act or agenda
        or has no index to number it by. """
    kind = card.card_type
    if kind not in ('act', 'agenda'):
        return None
    match = _INDEX_RE.match(str(card.front.get('index') or ''))
    if not match:
        return None
    number, letter = match.group(1), match.group(2).lower()
    return f'{kind.capitalize()} {number}{letter if letter not in ("", "a") else ""}'


def _amount(card):
    try:
        return max(1, int(card.amount or 1))
    except (TypeError, ValueError):
        return 1


def mpc_stems(cards, separate_versions=False):
    """ {(card id, version index): file name without "-{side}.{format}"},
        for cards in export order. """
    entries = []  # (key, base, copies)
    rules_page = 1
    for card in cards:
        variants = card.versions if separate_versions else [card]
        for index, variant in enumerate(variants):
            if is_rules_card(card):
                base = f'000 Rules p {rules_page}-{rules_page + 1}'
                rules_page += 2
            else:
                name = _act_agenda_name(variant) or _clean(variant.name)
                base = f'{_order(variant)} {name}'
            copies = 1 if separate_versions else _amount(card)
            entries.append(((card.id, index), base, copies))

    counts = {}
    for _, base, _ in entries:
        counts[base.lower()] = counts.get(base.lower(), 0) + 1
    seen = {}
    stems = {}
    for key, base, copies in entries:
        stem = base
        if counts[base.lower()] > 1:
            seen[base.lower()] = seen.get(base.lower(), 0) + 1
            stem += f'-{seen[base.lower()]}'
        if copies > 1:
            stem += f'-x{copies}'
        stems[key] = stem
    return stems
