"""
Modification projects: a file of changes layered on top of another project.

A modification (a translation, an art swap, a template conversion, ...) never
touches the project it modifies -- its *parent*. Its file holds only what
differs from the parent:

    {
        "type": "modification",
        "id": "<this modification's own id>",
        "parent": "<path to the parent project, relative to this file>",
        "project": {<changes to the project's own fields, e.g. name, meta>},
        "cards": {"<card id>": {<changes>}, ...},
        "encounter_sets": {"<set id>": {<changes>}, ...},
        "guides": {"<guide id>": {<changes>}, ...}
    }

Changes are nested dicts mirroring the element's own data: dicts merge key by
key, anything else (strings, numbers, lists) replaces the parent's value
whole, and `null` removes the key. An element change of `null` removes the
element; an element the parent doesn't have is stored whole, marked with
`"$added": true`.

A value that is in the file stays in it on save even when it equals the
parent's, so a file populated with the parent's values (see `populate`, for
translators who work in the file directly) keeps them; only a removed key or
element leaves the file.

In memory, ModificationProject is an ordinary Project whose `data` is the
parent's data with the changes applied, so every editor, the renderer and the
exporters work on it unchanged. Saving diffs that data against the parent and
writes the difference to the modification's own file -- whatever the author
changed is recorded, whatever they didn't isn't. The parent is loaded
separately, and its writer refuses to write.

The older translation sidecar files ({"language", "project": "<parent>",
"project_name", "cards": {...}, "encounter_sets": {...}, "guides": [...]})
load as modifications too; they're written in the format above on the next
save.
"""
import copy
import json
import os
import re
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from shoggoth import url_images
from shoggoth.card import Card
from shoggoth.project import Project, _fingerprint
from shoggoth.project_writer import Writer
from shoggoth import version_upgrades


ELEMENT_KINDS = ('cards', 'encounter_sets', 'guides')
ADDED = '$added'

# Keys of the modification file that belong to the file itself rather than
# describing a change to the parent
_FILE_KEYS = {'type', 'version', 'id', 'parent', 'project', *ELEMENT_KINDS}


def is_modification_data(data):
    """Whether a project file's raw JSON is a modification (including the
    older translation sidecar format) rather than a plain project."""
    if not isinstance(data, dict):
        return False
    if data.get('type') == 'modification':
        return True
    # legacy translation sidecar: "project" names the parent file
    return isinstance(data.get('project'), str) and not isinstance(data.get('cards'), list)


# ── Diffing ───────────────────────────────────────────────────────────────

def diff(base, new, keep=None):
    """The changes that turn dict `base` into dict `new` (see module docstring).

    `keep` is the change as previously stored: a key in it is written with
    its current value even when that equals the parent's."""
    keep = keep if isinstance(keep, dict) else {}
    changes = {}
    for key, value in new.items():
        if key not in base:
            changes[key] = copy.deepcopy(value)
        elif value != base[key] or key in keep:
            if isinstance(value, dict) and isinstance(base[key], dict):
                sub = diff(base[key], value, keep.get(key))
                if sub or value != base[key]:
                    changes[key] = sub
                elif not isinstance(keep.get(key), dict):
                    changes[key] = copy.deepcopy(value)  # stored whole before
            else:
                changes[key] = copy.deepcopy(value)
    for key in base:
        if key not in new:
            changes[key] = None
    return changes


def apply(base, changes):
    """Applies `changes` (as made by `diff`) to dict `base`, in place."""
    for key, value in changes.items():
        if value is None:
            base.pop(key, None)
        elif isinstance(value, dict) and isinstance(base.get(key), dict):
            apply(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base


def element_change(base_element, element, keep=None):
    """The change to store for one element: its diff, the whole element when
    the parent doesn't have it, `None` when it was removed. Returns the
    sentinel `...` when nothing changed. `keep`: see `diff`."""
    if element is None:
        return None if base_element is not None else ...
    if base_element is None:
        return {**copy.deepcopy(element), ADDED: True}
    changes = diff(base_element, element, keep)
    if not changes and isinstance(keep, dict):
        return changes  # listed in the file (e.g. POPULATE_IDS): stays listed
    return changes if changes else ...


def _project_fields(data):
    """The project's own fields (everything but its elements and id), minus
    unsaved-edit bookkeeping."""
    fields = {key: value for key, value in data.items() if key not in ELEMENT_KINDS and key != 'id'}
    if isinstance(fields.get('meta'), dict):
        fields['meta'] = {key: value for key, value in fields['meta'].items() if key != 'dirty'}
        if not fields['meta']:
            del fields['meta']  # held only bookkeeping
    return fields


def _by_id(elements):
    return {element['id']: element for element in elements or [] if element.get('id')}


# ── Populating a new modification ─────────────────────────────────────────

POPULATE_NOTHING, POPULATE_IDS, POPULATE_STRINGS, POPULATE_EVERYTHING = (
    'nothing', 'ids', 'strings', 'everything')
POPULATE_MODES = (POPULATE_NOTHING, POPULATE_IDS, POPULATE_STRINGS, POPULATE_EVERYTHING)

# Never copied: identity and bookkeeping, not content
_POPULATE_SKIP = {'id', 'dirty', 'modified', 'version', 'requires', 'translations'}

# Strings that aren't text to translate, left out of POPULATE_STRINGS:
# file paths and urls, references to other elements, and choices from a
# fixed set (type, classes, slots...), which copying would freeze in place
_PATH_KEYS = {'illustration', 'illustration_bottom', 'template', 'mask_template', 'icon',
              'collection_icon', 'encounter_icon', 'file', 'folder'}
_NON_TEXT_KEYS = {
    'meta', 'type', 'editor', 'card_type', 'card_types', 'inherit', 'classes', 'slots', 'slot',
    'orientation', 'card_size', 'illustration_shape', 'illustration_fade_mode',
    'illustration_mirror', 'language', 'code', 'encounter_set', 'encounter_set_id',
    'investigator_id', 'encounter_number', 'project_number', 'collection_number',
    'collection_total', 'level', 'export_profiles', 'icons', 'icons_pattern', 'icons_box',
    # stats: game values, even when stored as a string ('X', '2<per>')
    'cost', 'health', 'sanity', 'victory', 'clues', 'doom', 'shroud', 'stage', 'attack',
    'evade', 'damage', 'horror', 'willpower', 'intellect', 'combat', 'agility', 'stamina',
}
_NON_TEXT_KEY_RE = re.compile(r'.+_(region|font|polygon|overlay|template|url)$|image\d+$')
_FILE_VALUE_RE = re.compile(
    r'\.(png|jpe?g|webp|gif|bmp|tiff?|jxl|svg|pdf|ttf|otf|json|md)$', re.IGNORECASE)


def _is_path(value):
    """A single-line string naming a file or url (not text that mentions one)."""
    value = value.strip()
    if '\n' in value or ' ' in value and not _FILE_VALUE_RE.search(value):
        return False
    return bool(_FILE_VALUE_RE.search(value) or url_images.is_url(value))


def _is_text_key(key):
    return key not in _PATH_KEYS and key not in _NON_TEXT_KEYS and not _NON_TEXT_KEY_RE.match(key)


def _has_text(value):
    """Whether a value is, or (in a list or dict) holds, text to translate."""
    if isinstance(value, str):
        return bool(value.strip()) and not _is_path(value)
    if isinstance(value, list):
        return any(_has_text(item) for item in value)
    if isinstance(value, dict):
        return any(_is_text_key(k) and _has_text(v) for k, v in value.items())
    return False


def populate(data, mode):
    """The part of an element's (or the project's own fields') stored data a
    new modification starts with, unaltered: nothing (POPULATE_NOTHING,
    POPULATE_IDS -- `create` still lists the element), its text
    (POPULATE_STRINGS: strings and lists holding strings, except file paths,
    references, fixed choices and stats), or everything stored. Only what the
    project file holds -- never values from the type defaults."""
    if mode == POPULATE_EVERYTHING:
        return {key: (populate(value, mode) if isinstance(value, dict) else copy.deepcopy(value))
                for key, value in data.items() if key not in _POPULATE_SKIP}
    if mode != POPULATE_STRINGS:
        return {}
    result = {}
    for key, value in data.items():
        if key in _POPULATE_SKIP or not _is_text_key(key):
            continue
        if isinstance(value, dict):
            sub = populate(value, mode)
            if sub:
                result[key] = sub
        elif _has_text(value):
            # a list replaces the parent's whole, so it's copied whole
            result[key] = copy.deepcopy(value)
    return result


# ── Legacy translation sidecars ───────────────────────────────────────────

def _upgrade_legacy(raw):
    """Converts an old translation sidecar to the modification format. Its
    guides (a full list, replacing the parent's) can only be converted once
    the parent is loaded, so they're passed on as '_legacy_guides'."""
    if raw.get('type') == 'modification':
        return raw
    project = {}
    if raw.get('project_name'):
        project['name'] = raw['project_name']
    meta = dict(raw.get('meta') or {})  # the sidecar's own meta (cloud_translation_id)
    if raw.get('language'):
        meta['language'] = raw['language']
    if meta:
        project['meta'] = meta
    upgraded = {
        'type': 'modification',
        'parent': raw['project'],
        'project': project,
        'cards': raw.get('cards') or {},
        'encounter_sets': raw.get('encounter_sets') or {},
        'guides': {},
    }
    if isinstance(raw.get('guides'), list):
        upgraded['_legacy_guides'] = raw['guides']
    return upgraded


class ReadOnlyWriter(Writer):
    """Writer of a modification's parent: it's never written from here."""

    def _refuse(self, *args, **kwargs):
        raise PermissionError(
            f'{self.project.file_path} is the parent of an open modification and is read-only here')

    save_project = save_card = save_all = _write = _refuse


class ModificationWriter(Writer):
    """Writes a modification's changes (never the merged data) to its own file."""

    def save_all(self):
        self.project.clear_dirty()
        self._write(self.project.build_file_data())

    def save_project(self, project):
        self.save_all()

    def save_card(self, card):
        """Saves one card's changes, leaving everything else in the file as it
        was last saved."""
        data = copy.deepcopy(self.project.saved_file_data())
        cards = data.setdefault('cards', {})
        change = self.project.change_for('cards', card.id)
        if change is ...:
            cards.pop(card.id, None)
        else:
            cards[card.id] = change
        self.project.set_dirty(card.id, False)
        self._write(data)

    def _write(self, data):
        super()._write(data)
        self.project._saved_file_data = copy.deepcopy(data)


class ModificationProject(Project):
    """A modification, opened: the parent's data with the changes applied.
    See the module docstring."""

    is_modification = True

    def __init__(self, file_path, raw, upgrade=True):
        # Deliberately not Project.__init__: the writer and data come from
        # the parent + changes, not from the file's content directly
        self.file_path = str(file_path)
        self._disk_fingerprint = None
        # Only this file's own format is ever a question: the parent can't be
        # saved from here, so it's always converted in memory, the same way
        # on every load (asking about it would come back on every open).
        self.upgrade_declined = (not upgrade and
                                 version_upgrades.file_version(raw) < version_upgrades.CURRENT_VERSION)
        self._raw_on_load = copy.deepcopy(raw)
        self._build(raw)
        self.writer = ModificationWriter(self)

    @staticmethod
    def load(file_path, upgrade=True):
        with open(file_path, 'r', encoding='utf-8') as f:
            raw = json.load(f)
        project = ModificationProject(file_path, raw, upgrade=upgrade)
        project._disk_fingerprint = _fingerprint(raw)
        return project

    @staticmethod
    def create(file_path, parent_path, name=None, language=None, populate_with=POPULATE_NOTHING):
        """Writes a new modification of `parent_path` to `file_path` and
        returns it opened. `populate_with` (POPULATE_*) lists every element
        of the parent in the file (as an empty change with POPULATE_IDS) and
        copies the parent's own stored values into it (see `populate`); they
        stay there on later saves."""
        raw = {
            'type': 'modification',
            'version': version_upgrades.CURRENT_VERSION,
            'id': str(uuid4()),
            'parent': _relative_path(parent_path, Path(file_path).parent),
            'project': {},
            'cards': {}, 'encounter_sets': {}, 'guides': {},
        }
        project = ModificationProject(file_path, raw)
        if populate_with != POPULATE_NOTHING:
            raw['project'] = populate(_project_fields(project._base), populate_with)
            for kind in ELEMENT_KINDS:
                for element_id, element in _by_id(project._base.get(kind)).items():
                    change = populate(element, populate_with)
                    if change or populate_with == POPULATE_IDS:
                        raw[kind][element_id] = change
        if name:
            raw['project']['name'] = name
        if language:
            raw['project'].setdefault('meta', {})['language'] = language
        project = ModificationProject(file_path, raw)
        project.save_all()
        return project

    # ── Building the merged data ──────────────────────────────────────────

    def _build(self, raw):
        raw = _upgrade_legacy(raw)
        self.parent_path = os.path.normpath(Path(self.file_path).parent / raw['parent'])
        self._load_parent()

        legacy_guides = raw.pop('_legacy_guides', None)
        if legacy_guides is not None:
            raw['guides'] = self._convert_legacy_guides(legacy_guides)

        self._saved_file_data = copy.deepcopy(raw)
        self._extra = {key: value for key, value in raw.items() if key not in _FILE_KEYS}
        self.id = raw.get('id') or str(uuid4())
        self.data = self._merge(raw)
        self._upgrade_changes(raw)

    def _upgrade_changes(self, raw):
        """The parent arrives in the current format (Project.load upgraded
        it); the changes laid over it are as old as this file. Upgrades are
        written to cope with exactly that mix (see version_upgrades), so they
        run on the merged result -- and on the changes whose element the
        parent no longer has, which are written back as they are."""
        version = version_upgrades.file_version(raw)
        self._file_version = version
        self.is_newer_format = version_upgrades.is_newer(raw) or self.parent.is_newer_format
        self.upgraded_from = None
        if self.is_newer_format or self.upgrade_declined:
            return
        if version_upgrades.upgrade(self.data, from_version=version):
            self.upgraded_from = version
        for step in range(version + 1, version_upgrades.CURRENT_VERSION + 1):
            for kind, function in version_upgrades.upgrades_for(step):
                orphans = [change for change in self._orphans.get(kind, {}).values() if change]
                if orphans:
                    function(orphans)

    @property
    def version(self):
        """ The format this modification's changes are in: the file's own
            version until they are upgraded. """
        if self.upgrade_declined:
            return self._file_version
        return version_upgrades.CURRENT_VERSION if not self.is_newer_format else self._file_version

    @property
    def needs_upgrade(self):
        if self.is_newer_format:
            return False
        return self.version < version_upgrades.CURRENT_VERSION

    def apply_upgrades(self):
        """ Rebuilds a modification opened with upgrade=False with its parent
            and its changes in the current format. Only for a freshly opened
            one: unsaved changes would be lost. """
        self.upgrade_declined = False
        self._build(copy.deepcopy(self._raw_on_load))

    def _load_parent(self):
        self.parent = Project.load(self.parent_path, upgrade=not self.upgrade_declined)
        self.parent.writer = ReadOnlyWriter(self.parent)
        self._ensure_parent_ids()
        base = copy.deepcopy(self.parent.data)
        base.get('meta', {}).pop('dirty', None)
        self._base = base

    def _ensure_parent_ids(self):
        """Changes are keyed by element id. An element without one (older
        projects' encounter sets) gets an id derived from its name, so it's
        the same on every load -- the parent itself is never saved from here."""
        seed = Path(self.parent_path).name
        for kind in ELEMENT_KINDS:
            seen = {}
            for element in self.parent.data.get(kind, []):
                if element.get('id'):
                    continue
                name = str(element.get('name', ''))
                seen[name] = seen.get(name, 0) + 1
                element['id'] = str(uuid5(NAMESPACE_URL, f'shoggoth:{seed}:{kind}:{name}:{seen[name]}'))

    def _convert_legacy_guides(self, guides):
        """Old translations replaced the parent's guide list outright (guides
        they didn't list were hidden)."""
        base = _by_id(self._base.get('guides'))
        new = _by_id(guides)
        changes = {}
        for guide_id in base.keys() | new.keys():
            change = element_change(base.get(guide_id), new.get(guide_id))
            if change is not ...:
                changes[guide_id] = change
        return changes

    def _merge(self, raw):
        data = copy.deepcopy(self._base)
        apply(data, _project_fields(raw.get('project') or {}))
        data['id'] = self.id
        self._orphans = {}
        for kind in ELEMENT_KINDS:
            changes = raw.get(kind) or {}
            if not changes and kind not in data:
                continue
            elements = data.setdefault(kind, [])
            index = {element.get('id'): i for i, element in enumerate(elements)}
            removed = set()
            for element_id, change in changes.items():
                if change is None:
                    removed.add(element_id)
                elif change.get(ADDED):
                    element = {k: copy.deepcopy(v) for k, v in change.items() if k != ADDED}
                    element['id'] = element_id
                    if element_id in index:
                        elements[index[element_id]] = element
                    else:
                        elements.append(element)
                elif element_id in index:
                    apply(elements[index[element_id]], change)
                else:
                    # The parent no longer has this element: keep the change
                    # (written back untouched) in case it comes back
                    self._orphans.setdefault(kind, {})[element_id] = change
            if removed:
                elements[:] = [element for element in elements if element.get('id') not in removed]
        return data

    # ── Computing what to save ────────────────────────────────────────────

    def change_for(self, kind, element_id):
        """The change to store for one element, or `...` when there is none."""
        base = next((e for e in self._base.get(kind, []) if e.get('id') == element_id), None)
        element = next((e for e in self.data.get(kind, []) if e.get('id') == element_id), None)
        return element_change(base, element, self._stored_change(kind, element_id))

    def _stored_change(self, kind, element_id):
        """An element's change as last read or written (see `diff`'s keep)."""
        return (self._saved_file_data.get(kind) or {}).get(element_id)

    def build_file_data(self):
        """The modification file's content for the current in-memory state."""
        data = {
            'type': 'modification',
            'version': self.version,
            'id': self.id,
            'parent': _relative_path(self.parent_path, Path(self.file_path).parent),
            'project': diff(_project_fields(self._base), _project_fields(self.data),
                            self._saved_file_data.get('project')),
        }
        for kind in ELEMENT_KINDS:
            base = _by_id(self._base.get(kind))
            new = _by_id(self.data.get(kind))
            changes = dict(self._orphans.get(kind, {}))
            for element_id in [*base, *(i for i in new if i not in base)]:
                change = element_change(base.get(element_id), new.get(element_id),
                                        self._stored_change(kind, element_id))
                if change is not ...:
                    changes[element_id] = change
            data[kind] = changes
        data.update(copy.deepcopy(self._extra))
        return data

    def saved_file_data(self):
        """The file's content as last read or written."""
        return self._saved_file_data

    # ── Project overrides ─────────────────────────────────────────────────

    @property
    def is_cloud_project(self):
        # The parent's cloud ids are in the merged meta, but a modification
        # isn't synced through the cloud folder
        return False

    @property
    def translations(self):
        return {}

    def find_file(self, path):
        """Files next to the modification win (e.g. replacement art), then
        the parent's own resolution."""
        if url_images.is_url(path):
            return url_images.cached_file(path)
        path = Path(path)
        if not path.is_absolute() and (self.folder / path).exists():
            return (self.folder / path).resolve()
        return self.parent.find_file(path)

    def reload(self):
        with open(self.file_path, 'r', encoding='utf-8') as f:
            raw = json.load(f)
        self._build(raw)
        self._disk_fingerprint = _fingerprint(raw)

    def refresh_parent(self):
        """Re-reads the parent (changed on disk) and reapplies the current
        changes, unsaved ones included."""
        changes = self.build_file_data()
        dirty = list(self.data.get('meta', {}).get('dirty', []))
        self._load_parent()
        self.data = self._merge(changes)
        if dirty:
            self.data.setdefault('meta', {})['dirty'] = dirty

    # ── The originals ─────────────────────────────────────────────────────

    def original_element(self, kind, element_id):
        """The parent's unmodified data for an element (a copy), or None."""
        for element in self._base.get(kind, []):
            if element.get('id') == element_id:
                return copy.deepcopy(element)
        return None

    def original_card(self, card_id):
        """The parent's version of a card, as a detached copy: editing it
        can't reach the parent's data, and the parent can't be saved anyway."""
        data = self.original_element('cards', card_id)
        return Card(data, project=self.parent) if data else None

    @property
    def parent_name(self):
        return self._base.get('name', '')


def _relative_path(path, start):
    try:
        return Path(os.path.relpath(path, start)).as_posix()
    except ValueError:  # different drives on Windows
        return str(Path(path).resolve())
