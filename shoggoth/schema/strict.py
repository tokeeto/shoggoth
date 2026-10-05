"""
Strict mode: with SHOGGOTH_STRICT_SCHEMA set, reading or writing a card or
face key the schema doesn't declare raises instead of quietly returning a
default. The test suite runs every renderer and exporter this way, so a
mistyped or renamed field fails a test instead of shipping.

Off in normal use: a user's own templates may use any key.
"""
import os

from shoggoth.schema.validate import CARD_FIELDS, CARD_META_FIELDS, is_face_key

enabled = bool(os.environ.get('SHOGGOTH_STRICT_SCHEMA'))


# Every violation, including the ones some `except Exception` swallowed on
# the way up: the test suite checks this is empty after each test.
violations: list[str] = []


class UndeclaredField(KeyError):
    """ Code used a key that shoggoth/schema/models.py doesn't declare. """

    def __init__(self, kind, key):
        violations.append(f'{kind} key {key!r}')
        super().__init__(
            f'{kind} key {key!r} is not declared in shoggoth/schema/models.py '
            f'(add it there, or fix the name)'
        )


def type_has_key(face, key):
    """ Whether the card or its type brings *key* along: stored on the face,
        or named anywhere in the type's defaults (inactive variants too).
        Such a key isn't a typo -- user-defined text fields and whatever a
        custom template uses need no declaration.
    """
    if key in face.data or key in face.fallback:
        return True
    return any(key in variant.get('set', {}) for variant in face.fallback.get('variants') or [])


def check_face_key(face, key):
    if not enabled or is_face_key(key) or type_has_key(face, key):
        return
    raise UndeclaredField('face', key)


def check_card_key(card, key):
    if enabled and key not in CARD_FIELDS and key not in card.data:
        raise UndeclaredField('card', key)


def check_card_meta_key(card, key):
    if enabled and key not in CARD_META_FIELDS and key not in card.data.get('meta', {}):
        raise UndeclaredField('card meta', key)
