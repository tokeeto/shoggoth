import hashlib
import json
import logging
import os
import re
import time
from uuid import uuid4
from pathlib import Path
from itertools import combinations

import shoggoth
from shoggoth import guide_file, url_images
from shoggoth.card import TEMPLATES, FACE_NAMES, Card
from shoggoth.encounter_set import EncounterSet, parse_number_span
from shoggoth.export_profile import ExportProfile
from shoggoth.guide import Guide
from shoggoth.project_writer import CloudWriter, Writer, atomic_write
from shoggoth import version_upgrades

logger = logging.getLogger(__name__)


type_order = {
    "scenario": 0,
    "chaos": 1,
    "agenda": 2,
    "act": 3,
    "location": 4,
    "story": 5,
    "key": 6,
    "treachery": 7,
    "enemy": 8,
    # "story": 9,
    "investigator": 10,
    "other": 11
}

class_order = {
    "guardian": 0,
    "seeker": 1,
    "rogue": 2,
    "mystic": 3,
    "survivor": 4,
    "multi": 5,
    "neutral": 6,
    "basic weakness": 7
}
multi_class_order = {
    frozenset(combo): i
    for i, combo in enumerate(
        combo for r in (2, 3) for combo in combinations(['guardian', 'seeker', 'rogue', 'mystic', 'survivor'], r)
    )
    # This generates the 20 combinations of two-class and three-class cards, and sorts them as normal for classes
    # The three-class sorting in EotE is a bit weird, and I don't know what to make of it
}

def class_sort_key(card):
    cls = card.get_class()
    if cls == 'multi':
        classes = frozenset(card.front.get('classes', []))
        return f'5_{multi_class_order.get(classes, 99):02d}'
    return str(class_order.get(cls, 15))

player_type_order = {
    "asset": 0,
    "event": 1,
    "skill": 2,
}


def level_sort_key(card):
    """ Orders cards by level: 0, 1, 2, ..., then anything a custom setup
        calls a level, and cards without a level last.
    """
    level = card.front.resolved.level
    if isinstance(level, int):
        return (0, level, '')
    if level is not None:
        return (1, 0, level)
    return (2, 0, '')


def sort_cards(cards):
    # Separate the linked and bonded cards
    linked, bonded, rest = [], [], []
    for card in cards:
        if card.get('meta', {}).get('investigator', card.get('investigator')):
            #TODO ^ This can be cleaned up once meta tags are implemented (assuming the linking will be a part of the meta tags)
            linked.append(card)
        elif card.get('meta', {}).get('bonded', card.get('bonded')):
            bonded.append(card)
        else:
            rest.append(card)

    # Sort cards normally
    rest.sort(key=lambda card: (
        not card.get('meta', {}).get('sorting', card.get('sorting', True)), # check if the card has sorting disabled, if it does - skip it. It will be placed at the end of the list
        #TODO ^ This can be cleaned up once meta tags are implemented
        type_order.get(card.card_type, 15),
        str(card.front.get('index', 15)),
        class_sort_key(card), # helper to sort the cards within the multi-colored segment if there are any, otherwise defaults to what was here before
        level_sort_key(card),
        str(player_type_order.get(card.card_type, 15)),
        str(card.name),
    ))

    # Group the linked cards
    linked_groups = {}
    for card in linked:
        key = card.get('investigator')
        linked_groups.setdefault(key, []).append(card)

    # Sort within the group in case of an investigator with multiple signatures
    for group in linked_groups.values():
        group.sort(key=lambda card: (
            0 if card.card_type == 'investigator' else
            2 if card.get_class() == 'weakness' else 1,
            player_type_order.get(card.card_type, 15),
            card.name,
        ))

    # Sort groups by class (checking the class of the investigator)
    def group_key(group):
        inv = next((c for c in group if c.card_type == 'investigator'), group[0])
        return class_order.get(inv.get_class(), 15)

    sorted_linked_groups = sorted(linked_groups.values(), key=group_key)

    # Group bonded cards together by the first ID of their parent
    bonded_groups = {}
    for card in bonded:
        bonded_val = card.get('meta', {}).get('bonded', card.get('bonded'))
        first_id = bonded_val[0] if isinstance(bonded_val, list) else bonded_val
        bonded_groups.setdefault(first_id, []).append(card)

    for group in bonded_groups.values():
        group.sort(key=lambda c: c.name)

    # Reassemble the linked cards and the rest
    sorted_main = [c for group in sorted_linked_groups for c in group] + rest

    # Add bonded cards after their first indicated parent
    result = []
    for card in sorted_main:
        result.append(card)
        if card.get('id') in bonded_groups:
            result.extend(bonded_groups[card.get('id')])

    cards[:] = result


# Beta-era, one-shot data fixup: old projects stored the collection footer as
# a single free-text field (an optional "<n>/<n>" set-total, whitespace, then
# icon markup and card number joined by triple-space padding). Newer defaults
# render those as three independent fields, so on load we offer to split any
# leftover legacy "collection" strings into them.
_LEGACY_COLLECTION_TOTAL_RE = re.compile(r'^(\d+/\d+)\s+')


def parse_legacy_collection(value):
    """ Split a legacy 'collection' string into collection_total (optional),
        collection_icon and collection_number.
    """
    result = {}
    remainder = value
    total_match = _LEGACY_COLLECTION_TOTAL_RE.match(remainder)
    if total_match:
        result['collection_total'] = total_match.group(1)
        remainder = remainder[total_match.end():]
    icon, _, number = remainder.strip().partition('   ')
    result['collection_icon'] = icon.strip()
    result['collection_number'] = number.strip()
    return result


def _dicts_with_legacy_collection(node):
    """ Recursively yield every dict within *node* that has a legacy string 'collection' field. """
    if isinstance(node, dict):
        if isinstance(node.get('collection'), str):
            yield node
        for value in node.values():
            yield from _dicts_with_legacy_collection(value)
    elif isinstance(node, list):
        for item in node:
            yield from _dicts_with_legacy_collection(item)


def has_legacy_collection_fields(data):
    """ Whether a project's raw JSON *data* still has any legacy 'collection' fields. """
    return any(True for _ in _dicts_with_legacy_collection(data))


def migrate_legacy_collection_fields(data):
    """ Split every legacy 'collection' field in a project's raw JSON *data*
        into collection_total/collection_icon/collection_number, in place.
        Returns the number of fields migrated.
    """
    targets = list(_dicts_with_legacy_collection(data))
    for node in targets:
        value = node.pop('collection')
        node.update(parse_legacy_collection(value))
    return len(targets)


def _fingerprint(data):
    """ Hash of the parts of a project's raw JSON *data* that matter to the
        user. Comparing parsed data (rather than file bytes or mtimes) makes
        formatting, key order and a plain `touch` irrelevant, and `meta.dirty`
        is bookkeeping of unsaved edits, not content of the file.
    """
    content = {key: value for key, value in data.items() if key != 'meta'}
    meta = {key: value for key, value in (data.get('meta') or {}).items() if key != 'dirty'}
    if meta:
        content['meta'] = meta
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _text_print(text):
    """ Hash of a guide file's text, line endings aside. """
    text = text.replace('\r\n', '\n')
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class Project:
    """ Class to handle project files

        Projects are ultimately just representations of json files.
    """

    # Observers of element changes -- see add_change_listener. Class-level
    # (not per-instance) so the UI registers once and hears about every open
    # project, instead of being wired up project by project.
    _change_listeners = []

    # card id -> card dict, see _card_data. Class-level defaults so subclasses
    # skipping __init__ (ModificationProject) have them; always reassigned,
    # never mutated, so instances don't share an index.
    _card_index = {}
    _card_index_key = None

    # Guides stored in their own files (see shoggoth.guide_file): guide id ->
    # hash of the file's text when we last read or wrote it, and guide id ->
    # path of files that couldn't be read. Class-level defaults for the same
    # reason; reassigned per instance by _load_guide_files.
    _guide_prints = {}
    missing_guide_files = {}

    def __init__(self, file_path, data, upgrade=True):
        """ upgrade=False leaves data from an older format as it is (see
            needs_upgrade / apply_upgrades): the UI asks before converting. """
        self.file_path = file_path
        self.data = data
        self.upgrade_declined = not upgrade
        if 'id' not in self.data:
            self.data['id'] = str(uuid4())
        self.id = data['id']
        self.writer = CloudWriter(self) if self.is_cloud_project else Writer(self)
        # Fingerprint of what the file on disk held when we last read or wrote
        # it (None: unknown, e.g. a project that hasn't been saved yet).
        self._disk_fingerprint = None
        self._load_guide_files()
        self._upgrade()

    # ── Format version ────────────────────────────────────────────────────

    # The file's format version when it was read, if upgrades had to convert
    # its data (None otherwise): the next save keeps a copy of the old file.
    upgraded_from = None
    # Saved by a newer Shoggoth than this one: opens, but must not be saved.
    is_newer_format = False
    # Opened from an older format without converting it (the user chose
    # "Ignore"): the data stays as it was, and is saved with its old version.
    upgrade_declined = False

    def _upgrade(self):
        """ Brings freshly read data up to the current format (see
            shoggoth.version_upgrades). Purely in memory: the file changes
            when the user saves. The project isn't marked as having unsaved
            changes -- the same upgrade simply runs again on the next load.
            Does nothing while upgrade_declined is set.
        """
        version = version_upgrades.file_version(self.data)
        self.is_newer_format = version_upgrades.is_newer(self.data)
        if self.upgrade_declined:
            return
        if version_upgrades.upgrade(self.data):
            self.upgraded_from = version

    @property
    def version(self):
        """ The format version the project's data is in. """
        return version_upgrades.file_version(self.data)

    @property
    def needs_upgrade(self):
        """ Whether the data is in an older format than this Shoggoth writes
            (only when it was opened with upgrade=False). """
        return not self.is_newer_format and self.version < version_upgrades.CURRENT_VERSION

    def apply_upgrades(self):
        """ Converts a project opened with upgrade=False to the current
            format, in memory (like a normal load does). """
        self.upgrade_declined = False
        self._upgrade()

    def problems(self):
        """ What in this project's data doesn't have the shape the code
            expects (see shoggoth.schema): wrong value types, and keys nothing
            knows. A project with problems still opens and renders -- this is
            for the log and for tests.
        """
        from shoggoth.schema import validate_project
        return validate_project(self.data)

    # ── Requirements ──────────────────────────────────────────────────────

    @property
    def requires(self):
        """ What this project is meant to be rendered with -- the Shoggoth
            version and asset pack commit recorded when it was frozen (see
            shoggoth/freeze.py) -- or None when it doesn't say.
        """
        requires = self.data.get('requires')
        return requires if isinstance(requires, dict) else None

    @requires.setter
    def requires(self, value):
        if value:
            self.data['requires'] = value
        else:
            self.data.pop('requires', None)

    @property
    def is_frozen(self):
        return bool((self.requires or {}).get('frozen'))

    @classmethod
    def add_change_listener(cls, callback):
        """ Registers `callback(project, kind, element_id, changed)`, called
            whenever an element's dirty state is set: `changed` is True for an
            edit, False once it's saved. `kind` is 'project', 'cards',
            'encounter_sets' or 'guides'. This is how the model tells the UI
            (preview, tree) and the cloud sync that something changed, without
            model code ever reaching into `shoggoth.app` itself.
        """
        cls._change_listeners.append(callback)

    def _locate(self, element_id):
        """ Returns (kind, element dict) for an id, or (None, None). The
            project itself is ('project', self.data). """
        if element_id == self.id:
            return 'project', self.data
        for kind in ('cards', 'encounter_sets', 'guides'):
            for entry in self.data.get(kind, []):
                if entry.get('id') == element_id:
                    return kind, entry
        return None, None

    @property
    def is_cloud_project(self):
        return bool(self.data.get('meta', {}).get('celaeno_id'))

    def stamp(self, element):
        """ Records "last edited now" in an element's meta -- the timestamp
            cloud sync compares to decide which side changed (see
            shoggoth.cloud.merge). Only cloud projects carry timestamps, so
            ordinary local project files aren't touched. """
        if self.is_cloud_project:
            element.setdefault('meta', {})['modified'] = time.time()

    def note_deleted(self, kind, element_id):
        """ Remembers that an element was removed, so cloud sync can tell
            "deleted here" from "never existed here". No-op for local projects. """
        if self.is_cloud_project:
            deleted = self.data['meta'].setdefault('celaeno_deleted', {})
            deleted[element_id] = {'kind': kind, 'at': time.time()}
            for listener in self._change_listeners:
                listener(self, kind, element_id, True)

    @property
    def dirty(self):
        return bool(self.data.get('meta', {}).get('dirty', []))

    @dirty.setter
    def dirty(self, value):
        self.set_dirty(self.id, value)

    @property
    def icon(self):
        return self.data.get('icon', '')

    @icon.setter
    def icon(self, value):
        self.dirty = value != self.data['icon']
        self.data['icon'] = value

    @property
    def auto_hyphenate(self):
        return self.data.get('meta', {}).get('auto_hyphenate', False)

    @auto_hyphenate.setter
    def auto_hyphenate(self, value):
        if 'meta' not in self.data:
            self.data['meta'] = {}
        self.data['meta']['auto_hyphenate'] = value
        self.dirty = True

    @property
    def french_punctuation(self):
        return self.data.get('meta', {}).get('french_punctuation', False)

    @french_punctuation.setter
    def french_punctuation(self, value):
        if 'meta' not in self.data:
            self.data['meta'] = {}
        self.data['meta']['french_punctuation'] = value
        self.dirty = True

    @property
    def language(self):
        """ Card rendering language override for this project.
        """
        return self.data.get('meta', {}).get('language', '')

    @language.setter
    def language(self, value):
        if 'meta' not in self.data:
            self.data['meta'] = {}
        self.data['meta']['language'] = value
        self.dirty = True

    def get_meta(self, key, default=None):
        """ Reads a designer-facing metadata field (author/banner_url/website_url/
            tags/status/description/...), stored under data['meta'] rather than
            as a top-level key.
        """
        return self.data.get('meta', {}).get(key, default)

    def set_meta(self, key, value):
        meta = self.data.setdefault('meta', {})
        if meta.get(key) != value:
            self.dirty = True
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value

    @property
    def folder(self):
        return Path(self.file_path).parent

    def find_file(self, path):
        """The file a path in the project means: as given, or relative to the
        project's folder. An http(s) address resolves to a downloaded copy
        (see shoggoth.url_images). None when there is no such file."""
        if url_images.is_url(path):
            return url_images.cached_file(path)
        path = Path(path)
        if path.exists():
            return path.resolve()
        if (self.folder / path).exists():
            return (self.folder / path).resolve()
        return None

    def __eq__(self, other):
        if not isinstance(other, Project):
            return NotImplemented  # e.g. `window.active_project == project` with no active project
        return self.data == other.data

    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    # Overridden by shoggoth.modification.ModificationProject
    is_modification = False

    @property
    def translations(self):
        """{language: Path} of translations registered in this project by
        older versions of Shoggoth (new modifications aren't registered in
        the project they modify)."""
        result = {}
        for lang, rel_path in self.data.get('translations', {}).items():
            full_path = self.folder / rel_path
            result[lang] = full_path
        return result

    def save_all(self):
        """ Saves the project, with its cards' numbers brought up to date
            first. A modification isn't renumbered: its cards sort differently
            (translated names), but must keep the numbers of the project it
            modifies, unless the user set others by hand.

            `writer.save_all()` writes without renumbering.
        """
        if not self.is_modification:
            try:
                self.update_numbers()
            except Exception:
                # odd card data must never keep the user from saving
                logger.exception('%s: numbering the cards failed', self.file_path)
        self.writer.save_all()

    def save(self):
        self.save_all()

    def _card_data(self, card_id):
        """ The stored dict of a card, by id, or None.

            Backed by an id index, as inherited faces look their source up on
            every field read. Cards get added, removed and replaced from many
            places (UI, cloud merge, reload), so rather than having all of them
            keep the index current, it is rebuilt whenever the card list is no
            longer the one it was built from (other list object or length),
            or it points at a dict that no longer has that id.
        """
        cards = self.data.get('cards', [])
        key = (id(cards), len(cards))
        entry = self._card_index.get(card_id)
        if key != self._card_index_key or (entry is not None and entry.get('id') != card_id):
            self._card_index = {c.get('id'): c for c in cards}
            self._card_index_key = key
            entry = self._card_index.get(card_id)
        return entry

    def get_card(self, id):
        entry = self._card_data(id)
        return Card(entry, project=self) if entry is not None else None

    def inheriting_card_ids(self, card_id):
        """ Ids of the cards with a face inheriting from card_id, directly or
            through other inheriting cards (see Face.inherit) - the cards whose
            look changes when card_id does.
        """
        def sources(entry):
            for name in FACE_NAMES:
                link = (entry.get(name) or {}).get('inherit')
                if isinstance(link, dict):
                    yield link.get('card')

        found, todo = set(), [card_id]
        while todo:
            source_id = todo.pop()
            for entry in self.data.get('cards', []):
                entry_id = entry.get('id')
                if entry_id not in found and entry_id != card_id and source_id in sources(entry):
                    found.add(entry_id)
                    todo.append(entry_id)
        return found

    @property
    def guides(self):
        result = []
        for entry in self.data.get('guides', []):
            result.append(Guide(entry, self))
        return result

    @property
    def export_profiles(self):
        """ExportProfile wrappers for this project's saved export setups.

        Note: these wrap the *live* dicts in self.data, so callers that want
        to edit-without-persisting (see ProjectExportDialog) must deep-copy
        `.data` themselves rather than mutate through these wrappers.
        """
        return [ExportProfile(entry, self) for entry in self.data.get('export_profiles', [])]

    @property
    def name(self):
        return self.data['name']

    @property
    def cards(self):
        c = [Card(card, project=self) for card in self.data.get('cards', [])]
        sort_cards(c)
        return c

    @property
    def player_cards(self):
        c = [Card(card, project=self) for card in self.data.get('cards', []) if not card.get('encounter_set')]
        sort_cards(c)
        return c

    @property
    def encounter_sets(self):
        # order sets to always come out right
        self.data['encounter_sets'].sort(key=lambda x: (
            x.get('order', 999),
            x.get('name'),
        ))

        for e in self.data['encounter_sets']:
            yield EncounterSet(e, project=self)

    def get_encounter_set(self, id):
        for es in self.encounter_sets:
            if es.id == id:
                return es
        return None

    @property
    def scenario_names(self):
        """ Property for guide creation.
            Scenarios are encounter sets with ordering.
        """
        scenarios = [n for n in self.encounter_sets if n.get('order') != None]
        names = [f'"{n.name}"' for n in scenarios]
        if not names:
            return ''
        if len(names) < 2:
            return names[0]
        return ', '.join(names[:-1]) + ' and ' + names[-1]

    @property
    def number_of_scenarios(self):
        """ Property for guide creation.
            Scenarios are encounter sets with ordering.
        """
        scenarios = [n for n in self.encounter_sets if n.get('order') != None]
        return len(scenarios)

    def get_guide(self, id):
        for guide in self.guides:
            if guide.id == id:
                return guide
        return None

    def get_by_id(self, id):
        if self.id == id:
            return self
        return self.get_guide(id) or self.get_encounter_set(id) or self.get_card(id)

    def update_numbers(self):
        """ Assigns every card its project number, and encounter cards their
            number in their set, following the card order. Cards numbered
            manually or ignored are left alone. Almost any edit can change the
            order, so this runs on every save (see save_all).
        """
        encounter_sets = list(self.encounter_sets)
        player_cards = list(self.player_cards)

        manual_numbers = set()
        for encounter_set in encounter_sets:
            for card in encounter_set.cards:
                if card.get('enumerated') == 'manual':
                    manual_numbers |= parse_number_span(card.project_number)
        for card in player_cards:
            if card.get('enumerated') == 'manual':
                manual_numbers |= parse_number_span(card.project_number)

        current_number = 1
        for encounter_set in encounter_sets:
            encounter_set.assign_card_numbers()
            for card in encounter_set.cards:
                enumerated = card.get('enumerated')
                if enumerated in ('ignored', 'manual'):
                    continue
                while current_number in manual_numbers:
                    current_number += 1
                card.project_number = current_number
                current_number += 1
        for card in player_cards:
            enumerated = card.get('enumerated')
            if enumerated in ('ignored', 'manual'):
                continue
            while current_number in manual_numbers:
                current_number += 1
            card.project_number = current_number
            current_number += 1

    def add_card(self, card):
        if 'cards' not in self.data:
            self.data['cards'] = []
        if isinstance(card, Card):
            self.data['cards'].append(card.data)
        else:
            self.data['cards'].append(card)

        if not card.get('copyright') and 'default_copyright' in self.data:
            if isinstance(card, Card):
                card.set('copyright', self.data['default_copyright'])
            else:
                card['copyright'] = self.data['default_copyright']
        self.dirty = True
        card_id = card.id if isinstance(card, Card) else card.get('id')
        if card_id:
            self.set_dirty(card_id)

    def get_all_cards(self):
        return self.cards

    def has_unsaved_changes(self):
        """Check whether any card (or card face) or encounter set has unsaved edits"""
        for card in self.get_all_cards():
            if getattr(card, 'dirty', False):
                return True
            for face in (getattr(card, 'front', None), getattr(card, 'back', None)):
                if face is not None and getattr(face, 'dirty', False):
                    return True
        for encounter_set in self.encounter_sets:
            if encounter_set.dirty:
                return True
        return False

    def set_dirty(self, id, value=True):
        if 'meta' not in self.data:
            self.data['meta'] = {}
        if 'dirty' not in self.data['meta']:
            self.data['meta']['dirty'] = []
        if value and id not in self.data['meta']['dirty']:
            self.data['meta']['dirty'].append(id)
        elif not value and id in self.data['meta']['dirty']:
            self.data['meta']['dirty'].remove(id)

        kind, element = self._locate(id)
        if kind is None:
            return  # e.g. a card whose fresh id isn't in the project yet
        if value:
            self.stamp(element)
        for listener in self._change_listeners:
            listener(self, kind, id, bool(value))

    def clear_dirty(self):
        if 'meta' not in self.data:
            self.data['meta'] = {}
        self.data['meta']['dirty'] = []

    def is_dirty(self, id):
        return id in self.data.get('meta', {}).get('dirty', [])

    @staticmethod
    def _read(file_path):
        """Reads and validates a project file, returning its raw data."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            print(e)
            raise
        Project._validate(data)
        return data

    @staticmethod
    def _validate(data):
        for entry in data["encounter_sets"]:
            try:
                assert EncounterSet.is_valid(entry)
            except AssertionError:
                print('Entry failed assertion, project is invalid: ', entry)
                raise Exception('Invalid project file.') from None

    @staticmethod
    def load(file_path, upgrade=True):
        """Load a project file -- a ModificationProject when the file is a
        modification of another project (see shoggoth.modification).

        A file in an older format is converted in memory, unless upgrade is
        False: then it's left as it is, and `needs_upgrade` says so (the UI
        asks the user, then calls `apply_upgrades`)."""
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        from shoggoth.modification import ModificationProject, is_modification_data
        if is_modification_data(data):
            return ModificationProject.load(file_path, upgrade=upgrade)
        Project._validate(data)
        fingerprint = _fingerprint(data)  # before __init__ adds a missing id
        project = Project(file_path, data, upgrade=upgrade)
        project._disk_fingerprint = fingerprint
        return project

    # ── The project file on disk ──────────────────────────────────────────

    @property
    def is_file_backed(self):
        """Whether this project is a plain .shoggoth file that is ours to
        watch and to move. Cloud projects live in (and are synced through)
        the cloud folder."""
        return not self.is_cloud_project

    def remember_saved(self, data):
        """Records that the file now holds *data* (what the writer just wrote),
        so our own saves are never mistaken for outside changes."""
        self._disk_fingerprint = _fingerprint(data)

    def has_external_changes(self):
        """Whether the file's content has changed since we last read or wrote
        it -- i.e. someone else edited it. Formatting and metadata-only
        changes don't count (see `_fingerprint`).

        Compared against the last-known state of the file rather than against
        the in-memory data: with unsaved edits the two always differ, which
        would flag every project that is merely being worked on. A missing or
        half-written (unparseable) file isn't reported either: another change
        event follows once the writer is done, and saving recreates the file.
        """
        if self._disk_fingerprint is None:
            return False
        try:
            with open(self.file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return False
        return isinstance(data, dict) and _fingerprint(data) != self._disk_fingerprint

    def acknowledge_external_changes(self):
        """Accepts the file's current content as the baseline, so it stops
        being reported until it changes again (the user chose to keep their
        version; their next save overwrites the file)."""
        with open(self.file_path, 'r', encoding='utf-8') as f:
            self._disk_fingerprint = _fingerprint(json.load(f))

    def reload(self):
        """Replaces the in-memory project with the file's content, discarding
        unsaved changes. The Project object stays the same (the UI holds on to
        it); anything holding cards/faces from before must be rebuilt."""
        data = self._read(self.file_path)
        fingerprint = _fingerprint(data)
        if 'id' not in data:
            data['id'] = self.id
        self.data = data
        self.id = data['id']
        self._disk_fingerprint = fingerprint
        self._load_guide_files()
        self.upgraded_from = None
        self._upgrade()

    def save_as(self, file_path):
        """Points the project at a new file and writes it there; the old file
        is left as it is. Guides in their own files stay where they are: the
        project's references to them are rewritten for its new folder."""
        old_path = self.file_path
        old_refs = {id(entry): entry['file'] for entry in self.data.get('guides', []) if entry.get('file')}
        guide_paths = {key: self.guide_path(entry) for entry in self.data.get('guides', [])
                       if (key := id(entry)) in old_refs}
        self.file_path = str(file_path)
        for entry in self.data.get('guides', []):
            if id(entry) in guide_paths:
                entry['file'] = self.guide_reference(guide_paths[id(entry)])
        try:
            self.save_all()
        except Exception:
            self.file_path = old_path
            for entry in self.data.get('guides', []):
                if id(entry) in old_refs:
                    entry['file'] = old_refs[id(entry)]
            raise

    # ── Guides in their own files (see shoggoth.guide_file) ───────────────

    def guide_path(self, entry) -> Path:
        """Where a file-backed guide entry's file is."""
        path = Path(entry['file'])
        return path if path.is_absolute() else self.folder / path

    def guide_reference(self, path) -> str:
        """How the project file refers to a guide file: relative to the
        project's folder ('/'-separated), or absolute when that's impossible
        (another drive on Windows)."""
        path = Path(path).absolute()
        try:
            return Path(os.path.relpath(path, self.folder.absolute())).as_posix()
        except ValueError:
            return str(path)

    def guide_file_paths(self) -> dict:
        """{guide id: path} of every guide stored in its own file."""
        if self.is_modification:
            return {}  # their guides are the parent's, read from its files
        return {entry['id']: self.guide_path(entry) for entry in self.data.get('guides', [])
                if entry.get('file') and entry.get('id')}

    def _load_guide_files(self):
        self._guide_prints = {}
        self.missing_guide_files = {}
        for entry in self.data.get('guides', []):
            if entry.get('file') and entry.get('id'):
                self._load_guide_file(entry)

    def _load_guide_file(self, entry):
        """Fills a file-backed guide entry from its file. A file that can't be
        read is never written over: unless the entry carries its content
        itself (a guide just taken from the cloud, written out on the next
        save), it's listed in `missing_guide_files` and left alone."""
        path = self.guide_path(entry)
        try:
            text = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            if 'sections' not in entry:
                self.missing_guide_files[entry['id']] = str(path)
            return
        name = path.name
        default_name = name[:-len(guide_file.SUFFIX)] if name.endswith(guide_file.SUFFIX) else path.stem
        content = guide_file.parse(text, default_name)
        kept = {key: entry[key] for key in guide_file.PROJECT_KEYS if key in entry}
        entry.clear()  # in place: Guide objects hold on to this dict
        entry.update(kept)
        entry.update(content)
        self._guide_prints[entry['id']] = _text_print(text)
        self.missing_guide_files.pop(entry['id'], None)

    def _write_guide_file(self, entry):
        """Writes a guide's file, unless it already holds this text."""
        text = guide_file.serialize(entry)
        printed = _text_print(text)
        path = self.guide_path(entry)
        if self._guide_prints.get(entry['id']) == printed and path.exists():
            # Unchanged here. Should the file have been changed outside
            # meanwhile, that change is kept (and is the user's to resolve).
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, text)
        self._guide_prints[entry['id']] = printed
        self.missing_guide_files.pop(entry['id'], None)

    def file_data(self):
        """The project's data as its file stores it: file-backed guides
        reduced to their reference, after writing their files."""
        guides = self.data.get('guides')
        if not any(entry.get('file') for entry in guides or []):
            return self.data
        stored = []
        for entry in guides:
            if not entry.get('file'):
                stored.append(entry)
                continue
            stored.append({key: entry[key] for key in guide_file.PROJECT_KEYS if key in entry})
            if entry.get('id') not in self.missing_guide_files or self.is_dirty(entry.get('id')):
                self._write_guide_file(entry)
        return {**self.data, 'guides': stored}

    def changed_guide_files(self) -> list:
        """Ids of guides whose file was changed outside Shoggoth since we last
        read or wrote it (like `has_external_changes`, for guide files). A
        file that can't be read isn't reported: another change event follows."""
        changed = []
        for guide_id, path in self.guide_file_paths().items():
            try:
                text = path.read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError):
                continue
            if _text_print(text) != self._guide_prints.get(guide_id):
                changed.append(guide_id)
        return changed

    def reload_guide(self, guide_id):
        """Replaces a guide's content with its file's, discarding unsaved
        changes to it."""
        for entry in self.data.get('guides', []):
            if entry.get('id') == guide_id and entry.get('file'):
                self.missing_guide_files.pop(guide_id, None)
                entry.pop('sections', None)
                self._load_guide_file(entry)
                self.set_dirty(guide_id, False)

    def acknowledge_guide_file(self, guide_id):
        """Accepts a guide file's current text as what we last saw, so it
        stops being reported; the next save writes our version over it."""
        path = self.guide_file_paths().get(guide_id)
        if path is not None:
            self._guide_prints[guide_id] = _text_print(path.read_text(encoding='utf-8'))

    def store_guide_in_file(self, guide_id, path):
        """Moves a guide out of the project file into its own file (written
        on the next save)."""
        entry = self._guide_entry(guide_id)
        entry['file'] = self.guide_reference(path)
        for section in entry.get('sections', []):
            section.pop('id', None)  # sections in a file go by position
        self._guide_prints.pop(guide_id, None)
        self.set_dirty(guide_id)

    def store_guide_inline(self, guide_id):
        """Moves a guide back into the project file. Its file is left on disk."""
        entry = self._guide_entry(guide_id)
        entry.pop('file', None)
        self._guide_prints.pop(guide_id, None)
        self.missing_guide_files.pop(guide_id, None)
        self.set_dirty(guide_id)

    def _guide_entry(self, guide_id):
        return next(entry for entry in self.data.get('guides', []) if entry.get('id') == guide_id)

    def add_encounter_set(self, name):
        if 'encounter_sets' not in self.data:
            self.data['encounter_sets'] = []
        for enc in self.data['encounter_sets']:
            if enc['name'] == name:
                raise Exception('duplicate encounter set name')

        encounter_data = {
            'name': name,
            'icon': '',
            'cards': [],
        }
        self.data['encounter_sets'].append(encounter_data)
        shoggoth.app.refresh_tree()
        self.dirty = True
        encounter_set = EncounterSet(encounter_data, project=self)
        self.set_dirty(encounter_set.id)
        return encounter_set

    def remove_encounter_set(self, index):
        removed = self.data['encounter_sets'].pop(index)
        self.note_deleted('encounter_sets', removed.get('id'))

    def gather_images(self, update=False):
        """ Walks through the project and copies to all relevant images to a nearby folder for easier distribution.
            Also updates all used paths to point to the new images using a relative path.
        """
        import shutil

        image_paths = {}  # old path string -> new relative path string
        output_folder = (self.folder / f'{self.name} images').resolve()
        output_folder.mkdir(exist_ok=True)
        project_folder = self.folder.resolve()

        def copy_image(path_str):
            if not path_str:
                return path_str
            if path_str in image_paths:
                return image_paths[path_str]

            resolved = self.find_file(path_str)
            if not resolved:
                return path_str

            if resolved.is_relative_to(output_folder):
                # already gathered: just make the path relative
                image_paths[path_str] = resolved.relative_to(project_folder).as_posix()
                return image_paths[path_str]

            dest_path = output_folder / resolved.name
            counter = 1
            while dest_path.exists() and not dest_path.samefile(resolved):
                dest_path = output_folder / f'{resolved.stem}_{counter}{resolved.suffix}'
                counter += 1

            if not dest_path.exists():
                shutil.copy2(resolved, dest_path)

            image_paths[path_str] = dest_path.relative_to(project_folder).as_posix()
            return image_paths[path_str]

        if self.icon:
            new_path = copy_image(self.icon)
            if update and new_path != self.icon:
                self.icon = new_path

        for encounter_set in self.encounter_sets:
            if encounter_set.icon:
                new_path = copy_image(encounter_set.icon)
                if update and new_path != encounter_set.icon:
                    encounter_set.icon = new_path
                    encounter_set.dirty = True

        for card in self.cards:
            for side in (card.front, card.back):
                if side is None:
                    continue
                for key in ('illustration', 'image1', 'image2', 'image3', 'image4', 'image5'):
                    image = side.data.get(key)
                    if not image:
                        continue
                    new_path = copy_image(image)
                    if update and new_path != image:
                        side.set(key, new_path)  # marks the card dirty

    @staticmethod
    def new(name, code, icon):
        """ Returns the base data for a new Project """
        return {
            'version': version_upgrades.CURRENT_VERSION,
            'name': name,
            'code': code,
            'icon': icon,
            'encounter_sets': [],
            'cards': [],
        }

    def add_guide(self, name='Guide', file_location=None):
        if 'guides' not in self.data:
            self.data['guides'] = []
        guide_id = str(uuid4())
        self.data['guides'].append({
            'id': guide_id,
            'name': name,
            'sections': [],
        })
        self.set_dirty(guide_id)
        shoggoth.app.refresh_tree()

    def add_investigator_set(self, name):
        """ Creates a few cards usually needed for an investigator """
        investigator = TEMPLATES.INVESTIGATOR()
        investigator['name'] = name
        investigator['investigator'] = name
        signature = TEMPLATES.ASSET()
        signature['name'] = 'Signature'
        signature['front']['text'] = f'<:{investigator["id"]} name> deck only.'
        signature['investigator'] = name
        weakness = TEMPLATES.TREACHERY_WEAKNESS()
        weakness['name'] = 'Weakness'
        weakness['back']['type'] = 'player'
        weakness['investigator'] = name
        mini = TEMPLATES.MINI_INVESTIGATOR()
        mini['name'] = f'mini {name}'
        mini['investigator'] = name
        mini['investigator_id'] = investigator["id"]

        investigator['back']['entries'][3][1] = f"<:{signature['id']} name>, <:{weakness['id']} name>, 1 random basic weakness."

        self.add_card(investigator)
        self.add_card(signature)
        self.add_card(weakness)
        self.add_card(mini)
        shoggoth.app.refresh_tree()
        shoggoth.app.goto_card(investigator['id'])

    def create_scenario(self, name, order=None):
        """ Creates an encounter set
            including acts, agendas, and other placeholder cards.
        """
        cards = []

        chaos = TEMPLATES.SCENARIO()
        chaos['name'] = name
        cards.append(chaos)

        for x in range(1, 4):
            act = TEMPLATES.ACT()
            act['front']['index'] = f'{x}a'
            act['back']['index'] = f'{x}b'
            act['name'] = f'Act {x}'
            cards.append(act)

            agenda = TEMPLATES.AGENDA()
            agenda['front']['index'] = f'{x}a'
            agenda['back']['index'] = f'{x}b'
            agenda['name'] = f'Agenda {x}'
            cards.append(agenda)

        for x in range(0,3):
            enemy = TEMPLATES.ENEMY()
            enemy['name'] = f'Enemy {x+1}'
            enemy['amount'] = 3
            cards.append(enemy)

        for x in range(0, 7):
            treachery = TEMPLATES.TREACHERY()
            treachery['name'] = f'Treachery {x+1}'
            treachery['amount'] = 3
            cards.append(treachery)

        for x in range(0, 8):
            location = TEMPLATES.LOCATION()
            location['name'] = f'Location {x+1} - minimum size'
            location['amount'] = 1
            cards.append(location)

        for x in range(0, 4):
            location = TEMPLATES.LOCATION()
            location['name'] = f'Location {x+9} - medium size'
            location['amount'] = 1
            cards.append(location)

        for x in range(0, 4):
            location = TEMPLATES.LOCATION()
            location['name'] = f'Location {x+13} - large size'
            location['amount'] = 1
            cards.append(location)

        encounter_set = self.add_encounter_set(name)
        if order:
            encounter_set.data['order'] = order
        for card in cards:
            card['encounter_set'] = encounter_set.id
            self.add_card(card)
        shoggoth.app.refresh_tree()

    def create_campaign(self):
        """ Creates 8 placeholder scenarios. """
        scenario_names = [
            'Introduction',
            'The Call',
            'Learning',
            'Threshold',
            'Acceptance',
            'The Test',
            'Revelation',
            'Climax'
        ]
        for index, name in enumerate(scenario_names):
            self.create_scenario(name, order=index+1)

    def create_player_project(self):
        """ Creates a set of placeholder cards
            aligning with the usual distribution of cards
            in an investigator project.

            An investigator project usually has around:
                ~130 unique cards in an project.
                5 investigators
                50 level 0
                50 level 1-5
                25 bound/other (10-15 signature cards for instance)

            This method creates, for each class + neutral:
                9 level 0 cards
                9 level 1-5 cards
                3 investigator related cards
            for a total of 126 cards.
        """

        cards = []
        for class_name in ('guardian', 'rogue', 'seeker', 'mystic', 'survivor', 'neutral'):
            if class_name != 'neutral':
                self.add_investigator_set(f'The {class_name.capitalize()}')
            # Level 0 cards
            for n in range(4):
                asset = TEMPLATES.ASSET()
                asset['front']['classes'] = [class_name]
                asset['front']['level'] = 0
                asset['name'] = f'{class_name} asset {n+1}'
                cards.append(asset)
            for n in range(3):
                event = TEMPLATES.EVENT()
                event['front']['classes'] = [class_name]
                event['front']['level'] = 0
                event['name'] = f'{class_name} event {n+1}'
                cards.append(event)
            for n in range(2):
                skill = TEMPLATES.SKILL()
                skill['front']['classes'] = [class_name]
                skill['front']['level'] = 0
                skill['name'] = f'{class_name} skill {n+1}'
                cards.append(skill)

            # Level 1-5 cards
            for n in range(4):
                asset = TEMPLATES.ASSET()
                asset['front']['classes'] = [class_name]
                asset['front']['level'] = n+2
                asset['name'] = f'{class_name} xp asset {n+1}'
                cards.append(asset)
            for n in range(3):
                event = TEMPLATES.EVENT()
                event['front']['classes'] = [class_name]
                event['front']['level'] = n+2
                event['name'] = f'{class_name} xp event {n+1}'
                cards.append(event)
            for n in range(2):
                skill = TEMPLATES.SKILL()
                skill['front']['classes'] = [class_name]
                skill['front']['level'] = n+1
                skill['name'] = f'{class_name} xp skill {n+1}'
                cards.append(skill)

        for card in cards:
            self.add_card(card)
        shoggoth.app.refresh_tree()


def update(d, u):
    import collections.abc
    for k, v in u.items():
        if isinstance(v, collections.abc.Mapping):
            d[k] = update(d.get(k, {}), v)
        else:
            d[k] = v
    return d
