""" File names for the MPC Chrome extension (export_naming.mpc_stems). """
from shoggoth.export_naming import mpc_stems
from shoggoth.renderer import CardRenderer


class FakeFace(dict):
    pass


class FakeCard:
    def __init__(self, id, name, number=0, amount=1, card_type='asset', index=None, versions=None):
        self.id, self.name, self.project_number, self.amount = id, name, number, amount
        self.card_type = card_type
        self.front = FakeFace(index=index) if index is not None else FakeFace()
        self.back = FakeFace()
        self._versions = versions

    @property
    def versions(self):
        return self._versions or [self]


def test_plain_names_and_copies():
    stems = mpc_stems([FakeCard('a', 'Flashlight', 12, amount=2), FakeCard('b', 'Roland Banks', 1)])
    assert stems[('a', 0)] == '012 Flashlight-x2'
    assert stems[('b', 0)] == '001 Roland Banks'


def test_unsafe_characters_and_markup():
    stems = mpc_stems([FakeCard('a', '<i>Who/What?</i>  Me', 3)])
    assert stems[('a', 0)] == '003 Who_What_ Me'


def test_acts_and_agendas():
    stems = mpc_stems([
        FakeCard('a', 'Trapped', 1, card_type='agenda', index='1a'),
        FakeCard('b', 'Out of Time', 2, card_type='act', index='2c'),
        FakeCard('c', 'No index', 3, card_type='act', index=''),
    ])
    assert stems[('a', 0)] == '001 Agenda 1'
    assert stems[('b', 0)] == '002 Act 2c'
    assert stems[('c', 0)] == '003 No index'


def test_rules_cards_number_pages_in_export_order():
    stems = mpc_stems([FakeCard('a', 'Rules'), FakeCard('b', 'Cultist', 5), FakeCard('c', 'rules')])
    assert stems[('a', 0)] == '000 Rules p 1-2'
    assert stems[('c', 0)] == '000 Rules p 3-4'


def test_conflicts_get_numbered_only_when_they_conflict():
    stems = mpc_stems([FakeCard('a', 'Ghoul', 0, amount=3), FakeCard('b', 'Ghoul', 0), FakeCard('c', 'Rat', 0)])
    assert stems[('a', 0)] == '000 Ghoul-1-x3'
    assert stems[('b', 0)] == '000 Ghoul-2'
    assert stems[('c', 0)] == '000 Rat'


def test_separate_versions_are_single_copies():
    v1, v2 = FakeCard('v', 'Acolyte', 7), FakeCard('v', 'Acolyte', 7)
    card = FakeCard('v', 'Acolyte', 7, amount=2, versions=[v1, v2])
    assert mpc_stems([card])[('v', 0)] == '007 Acolyte-x2'
    stems = mpc_stems([card], separate_versions=True)
    assert stems == {('v', 0): '007 Acolyte-1', ('v', 1): '007 Acolyte-2'}


def test_renderer_file_name_pattern():
    card = FakeCard('a', 'Odd {braces}', 4)
    stems = mpc_stems([card])
    base = CardRenderer._filename_base(card, 'mpc', stems, 0)
    assert base.format(face_letter='b', format='png') == '004 Odd {braces}-b.png'
