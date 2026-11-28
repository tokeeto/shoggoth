"""
Reads the source instead of running it: every card/face key the code names
must be declared in shoggoth/schema/models.py, and every declared key must
still be named somewhere in the code.

The other tests only catch an undeclared key on a code path they happen to
run. This one covers the rest (dialogs, drag & drop, rarely used exports)
and the opposite mistake -- a field that was removed from the code but lives
on in the schema, the editors or the documentation.
"""
import ast
from pathlib import Path

from shoggoth.schema import models
from shoggoth.schema.validate import CARD_FIELDS, CARD_META_FIELDS, is_face_key

SOURCE = Path(__file__).parent.parent / 'shoggoth'

# Expressions that hold a Face (or a face's stored dict).
FACE_NAMES = {'face', 'side', 'front', 'back', 'other_side', 'source_face', 'target_face'}
FACE_ATTRS = {'front', 'back', 'face', 'other_side'}
# Expressions that hold a Card.
CARD_NAMES = {'card'}
CARD_ATTRS = {'card', 'current_card'}

# Keys of other things that happen to be called `card`/`front` in the source.
NOT_OURS = {
    'tts_lib.py': {'CardID', 'CustomDeck'},      # Tabletop Simulator objects
}


def _is(node, names, attrs):
    """ Whether *node* is one of the expressions above, or its `.data`. """
    if isinstance(node, ast.Attribute) and node.attr == 'data':
        node = node.value
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, ast.Attribute):
        return node.attr in attrs
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        # card['front'] / data['back'] on raw card dicts
        return node.slice.value in ('front', 'back') and attrs is FACE_ATTRS
    return False


def _uses():
    """ Yields (kind, key, 'file:line') for every literal key used on a face,
        a card or a card's meta.
    """
    for path in sorted(SOURCE.rglob('*.py')):
        if 'schema' in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding='utf-8'))
        skip = NOT_OURS.get(path.name, set())
        for node in ast.walk(tree):
            receiver = key = method = None
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                method, receiver, key = node.func.attr, node.func.value, node.args[0].value
                if method not in ('get', 'get_path', 'set', 'get_meta', 'set_meta', 'pop', 'setdefault'):
                    continue
            elif (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
                    and isinstance(node.slice.value, str)):
                receiver, key = node.value, node.slice.value
            if key is None or key in skip:
                continue
            where = f'{path.relative_to(SOURCE.parent)}:{node.lineno}'
            if _is(receiver, FACE_NAMES, FACE_ATTRS):
                yield 'face', key, where
            elif _is(receiver, CARD_NAMES, CARD_ATTRS):
                yield ('card meta' if method in ('get_meta', 'set_meta') else 'card'), key, where


def test_every_key_the_code_names_is_declared():
    declared = {'face': is_face_key, 'card': CARD_FIELDS.__contains__, 'card meta': CARD_META_FIELDS.__contains__}
    unknown = sorted({f'{kind} key {key!r} at {where}' for kind, key, where in _uses() if not declared[kind](key)})
    assert not unknown, (
        'The code names keys that shoggoth/schema/models.py does not declare. '
        'Declare them there (with their type), or fix the name:\n  ' + '\n  '.join(unknown))


def test_the_scan_finds_the_obvious():
    """ Guards the scan itself: if these aren't found, it has gone blind. """
    found = {(kind, key) for kind, key, _ in _uses()}
    assert {('face', 'level'), ('face', 'classes'), ('card', 'encounter_set'), ('card meta', 'tags')} <= found


def _words_in_source():
    """ Every string literal and attribute name in the code (outside the schema). """
    words = set()
    for path in SOURCE.rglob('*.py'):
        if 'schema' in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                words.add(node.value)
            elif isinstance(node, ast.Attribute):
                words.add(node.attr)
    return words


def test_every_declared_field_is_still_used():
    words = _words_in_source()
    unused = []
    for model in (models.DefaultsModel, models.CardModel, models.CardMeta, models.ResolvedFace,
                  models.EncounterSetModel, models.GuideModel, models.GuideSectionModel,
                  models.ProjectModel, models.ProjectMeta):
        unused += [f'{model.__name__}.{name}' for name in model.model_fields if name not in words]
    assert not unused, (
        'Declared in shoggoth/schema/models.py but no longer named anywhere in the code '
        '(remove them, or finish what uses them):\n  ' + '\n  '.join(sorted(unused)))
