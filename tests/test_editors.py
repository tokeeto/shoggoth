"""
Opens the card editor for every sample card (so: every card type) with strict
field checking on. An editor that binds a widget to a field the schema
doesn't declare, or that fails to build for some card type, fails here
instead of in front of a user.
"""
import pytest

from shoggoth.schema import is_face_key, strict

import sample_project

pytestmark = pytest.mark.assets


@pytest.fixture(scope='module')
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def project(tmp_path_factory):
    return sample_project.build(tmp_path_factory.mktemp('sample'))


def test_editors_open_for_every_card_type(qapp, project):
    from shoggoth.ui.card_editor import CardEditor

    seen, undeclared, failures = set(), set(), []
    for card in project.get_all_cards():
        kinds = (card.front.get('type'), card.back.get('type'))
        if kinds in seen:
            continue  # the value matrices repeat types; one editor each is enough
        seen.add(kinds)
        try:
            editor = CardEditor(card)
        except Exception as e:
            failures.append(f'{card.name}: {type(e).__name__}: {e}')
            continue
        for face_editor in (editor.front_editor, editor.back_editor):
            # a field the card type itself brings (a user-defined text field,
            # shown under "extra fields") needs no declaration
            for field in getattr(face_editor, 'fields', {}):
                if not is_face_key(field) and not strict.type_has_key(face_editor.face, field):
                    undeclared.add(f'{type(face_editor).__name__}.{field}')
        editor.cleanup()
        editor.deleteLater()
    assert not failures, 'Editors that failed to open:\n  ' + '\n  '.join(failures)
    assert not undeclared, (
        'Editor fields the schema does not declare (shoggoth/schema/models.py): '
        + ', '.join(sorted(undeclared)))


def test_editing_does_not_dirty_or_change_the_card(qapp, project):
    """ Opening an editor must never write to the card. """
    from shoggoth.ui.card_editor import CardEditor
    import copy

    card = next(c for c in project.get_all_cards() if c.name == 'type asset')
    before = copy.deepcopy(card.data)
    editor = CardEditor(card)
    editor.cleanup()
    assert card.data == before
