"""
Converts project data saved by older versions of Shoggoth to the current
format.

A project file carries one `version` number (missing: 0, every file from
before versioning). Loading a project runs every upgrade between the file's
version and CURRENT_VERSION, in memory; the file itself only changes when the
user saves.

To change a stored shape:

  1. bump SCHEMA_VERSION in shoggoth/schema/models.py to N;
  2. add the function(s) below that convert what you changed, named
     `upgrade_<kind>_v<N>` for the kind of data they take:

         upgrade_project_v<N>(data)            the whole project dict
         upgrade_cards_v<N>(cards)             the list of card dicts
         upgrade_encounter_sets_v<N>(sets)     the list of encounter set dicts
         upgrade_guides_v<N>(guides)           the list of guide dicts

     Each changes its argument in place. Only the kinds that changed need a
     function;
  3. add tests/upgrades/v<N>_before.json and v<N>_after.json: a small project
     in the old format and what it must become (tests/test_upgrades.py fails
     until they exist);
  4. add an entry for N to shoggoth/format_versions.json: a one-line
     description of what changed (shown to users when they're asked to
     upgrade) and `"release": null`. scripts/release.py fills in the
     Shoggoth version that ships it, so that needn't be decided up front.

An upgrade must tolerate data that is already converted, or only partly
there: a modification file holds just the changed keys of each element, and
its changes are laid over a parent that may already be in the new format.
"""
import json
import logging
from functools import cache
from pathlib import Path

from shoggoth.schema.models import SCHEMA_VERSION

logger = logging.getLogger('shoggoth')

CURRENT_VERSION = SCHEMA_VERSION

# The kinds of data an upgrade function can take, in the order they run.
KINDS = ('project', 'cards', 'encounter_sets', 'guides')


class NewerProjectError(Exception):
    """ The project was saved by a newer Shoggoth than this one. """

    def __init__(self, version):
        self.version = version
        super().__init__(
            f'This project was saved by a newer version of Shoggoth (format {version}, '
            f'this version writes format {CURRENT_VERSION}). Saving it here could lose data: '
            f'update Shoggoth first.'
        )


# ── Upgrades ─────────────────────────────────────────────────────────────────
#
# Version 0 is every file from before versioning (no `version` key).

def upgrade_cards_v1(cards):
    """ Format 1 splits card markup into text styles (`<b>`, `<font>`, ...,
        unchanged) and line styles: `:::` lines replace the line-level tags
        `<center>`/`<left>`/`<right>`, `<indent N>`, `<blockquote>`,
        `<margin N>`, `<hr>` and `<align X>`/`<valign>` in every text field
        of both faces. See shoggoth/renderer/richtext/line_styles.py. """
    from shoggoth.renderer.richtext.line_styles import has_legacy_line_tags, legacy_to_line_styles
    for card in cards:
        for side in ('front', 'back'):
            face = card.get(side)
            if not isinstance(face, dict):
                continue
            for key, value in face.items():
                if has_legacy_line_tags(value):
                    face[key] = legacy_to_line_styles(value)


# ── History ──────────────────────────────────────────────────────────────────

FORMAT_VERSIONS_FILE = Path(__file__).with_name('format_versions.json')


@cache
def format_history():
    """ format version -> {'version', 'release', 'description'}, from
        format_versions.json. `release` is the Shoggoth version that
        introduced the format, None while it's unreleased. """
    entries = json.loads(FORMAT_VERSIONS_FILE.read_text(encoding='utf-8'))
    return {entry['version']: entry for entry in entries}


def format_steps(from_version, to_version=None):
    """ The history entries from `from_version` up to `to_version` (default:
        the current format), both included -- what the upgrade dialog lists.
        Versions with no entry are left out. """
    to_version = CURRENT_VERSION if to_version is None else to_version
    history = format_history()
    return [history[version] for version in range(from_version, to_version + 1) if version in history]


# ── Running them ─────────────────────────────────────────────────────────────

def file_version(data):
    """ The format version of a project file's data (0: from before versioning). """
    version = data.get('version', 0)
    return version if isinstance(version, int) and not isinstance(version, bool) else 0


def is_newer(data):
    return file_version(data) > CURRENT_VERSION


def upgrades_for(version, namespace=None):
    """ The (kind, function) pairs that bring data from `version - 1` up to `version`. """
    namespace = globals() if namespace is None else namespace
    return [(kind, namespace[f'upgrade_{kind}_v{version}'])
            for kind in KINDS if f'upgrade_{kind}_v{version}' in namespace]


def upgrade(data, from_version=None, namespace=None, target=None):
    """ Brings a project's data up to the current format, in place, and stamps
        it with the current version. Returns the versions whose upgrades
        actually ran (empty when there was nothing to convert).

        Data from a newer Shoggoth is left exactly as it is.
    """
    target = CURRENT_VERSION if target is None else target
    start = file_version(data) if from_version is None else from_version
    if start > target:
        return []
    ran = []
    for version in range(start + 1, target + 1):
        steps = upgrades_for(version, namespace)
        for kind, function in steps:
            subject = data if kind == 'project' else data.get(kind)
            if subject:
                function(subject)
        if steps:
            ran.append(version)
            logger.info('upgraded project %r to format %s', data.get('name'), version)
    data['version'] = target
    return ran
