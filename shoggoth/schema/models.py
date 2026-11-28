"""
The declared shape of everything Shoggoth stores: projects, encounter sets,
guides, cards, card faces and the type defaults files.

These models describe the data, they don't hold it -- projects stay plain
dicts (see shoggoth/schema/__init__.py). Every model allows keys it doesn't
know, because a user's own templates may use any key; `validate.py` decides
which unknown keys are fine and which are reported.

A field is added here when code starts reading it. The tests fail when code
reads a key that isn't declared (tests/test_field_usage.py), and when a
declared key is no longer read by anything.
"""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from shoggoth.schema.types import (
    COPY, Font, Level, Point, Region, Stat, StoredStat, StrList, Text,
)

# Bumped whenever a stored shape changes in a way old files need converting
# for; see shoggoth/version_upgrades.py. tests/schema_fingerprint.json pins
# the schema to this number so a change can't go unnoticed.
SCHEMA_VERSION = 1


class _Stored(BaseModel):
    model_config = ConfigDict(extra='allow')


# ── Faces ────────────────────────────────────────────────────────────────────

class FaceModel(_Stored):
    """ One side of a card, as stored in a project file -- and the same keys
        as a type's defaults file provides them.
    """
    type: str | None = None
    # {'card': id, 'face': 'front'|'back'}: the face this one inherits from
    inherit: dict[str, Any] | None = None

    # printed text
    name: str | None = None
    subtitle: str | None = None
    traits: str | None = None
    text: str | None = None
    flavor_text: str | None = None
    label: str | None = None
    index: str | int | None = None
    illustrator: str | None = None
    copyright: str | None = None
    difficulty: str | None = None
    stamina: StoredStat = None
    text1: str | None = None
    text2: str | None = None
    text3: str | None = None
    tracking: str | None = None
    chaos_extra: str | None = None
    collection: str | None = None         # legacy single-field footer
    collection_icon: str | None = None
    collection_number: str | int | None = None
    collection_total: str | int | None = None

    # game values
    classes: list[str] | str | None = None
    level: int | str | None = None
    dreaming: bool | None = None   # level overlay swapped for the dreaming one
    cost: StoredStat = None
    health: StoredStat = None
    sanity: StoredStat = None
    victory: StoredStat = None
    clues: StoredStat = None
    clues_fixed: bool | None = None
    doom: StoredStat = None
    shroud: StoredStat = None
    stage: StoredStat = None
    attack: StoredStat = None
    evade: StoredStat = None
    damage: StoredStat = None
    horror: StoredStat = None
    willpower: StoredStat = None
    intellect: StoredStat = None
    combat: StoredStat = None
    agility: StoredStat = None
    icons: str | None = None
    icons_pattern: str | None = None
    icons_box: str | None = None
    slots: list[str] | None = None
    slot: str | None = None
    connection: str | None = None
    connections: list[str] | str | None = None
    entries: list[Any] | None = None
    checkbox_entries: Any = None
    tokens: Any = None

    # layout
    orientation: str | None = None
    card_size: str | None = None
    template: str | None = None
    template_bleed: bool | list[float] | None = None
    mask_template: bool | str | None = None
    encounter_icon: str | None = None
    encounter_overlay: str | None = None
    level_overlay: str | None = None

    # illustration
    illustration: str | None = None
    illustration_scale: float | str | None = None
    illustration_pan_x: float | str | None = None
    illustration_pan_y: float | str | None = None
    illustration_rotation: float | str | None = None
    illustration_mirror: bool | str | None = None
    illustration_greyscale: bool | None = None
    illustration_on_top: bool | None = None
    illustration_shape: str | None = None
    illustration_shape_overflow: Any = None
    illustration_fade_mode: str | None = None
    illustration_class_icon: Any = None

    # how the app treats the type
    editor: str | None = None
    card_type: str | None = None
    card_types: list[str] | str | None = None


class VariantModel(BaseModel):
    """ A conditional block of a defaults file (see Face.tags / card.matches). """
    model_config = ConfigDict(extra='forbid')

    when: str | list[str] | None = None
    set: dict[str, Any] = Field(default_factory=dict)


class DefaultsModel(FaceModel):
    """ A card type's defaults file. """
    parent: str | None = None
    variants: list[VariantModel] | None = None


class ResolvedFace(BaseModel):
    """ What a face *means*, for code that reasons about the game rather than
        about pixels: stored data + active variants + defaults, with every
        value brought to one type. Built by `Face.resolved`.

        Absent values are None ('' for text, [] for lists) -- there are no
        caller-supplied defaults to get wrong.
    """
    model_config = ConfigDict(extra='ignore')

    type: Text = ''
    name: Text = ''
    subtitle: Text = ''
    traits: Text = ''
    text: Text = ''
    flavor_text: Text = ''
    index: Text = ''
    illustrator: Text = ''
    orientation: Text = ''

    classes: StrList = Field(default_factory=list)
    level: Level = None
    cost: Stat = None
    health: Stat = None
    sanity: Stat = None
    victory: Stat = None
    clues: Stat = None
    clues_fixed: bool = False
    doom: Stat = None
    shroud: Stat = None
    stage: Stat = None
    attack: Stat = None
    evade: Stat = None
    damage: Stat = None
    horror: Stat = None
    willpower: Stat = None
    intellect: Stat = None
    combat: Stat = None
    agility: Stat = None
    icons: Text = ''
    slots: StrList = Field(default_factory=list)
    slot: Text = ''
    connection: Text = ''
    connections: StrList = Field(default_factory=list)
    entries: list[Any] = Field(default_factory=list)

    @property
    def is_horizontal(self) -> bool:
        return self.orientation == 'horizontal'


# Keys that aren't named above but belong to a family, recognised by their
# shape: (regex, what the value must be). First match wins.
_REGION = Region | Literal['<copy>'] | None
_FONT = Font | Literal['<copy>'] | None
FACE_KEY_FAMILIES: list[tuple[str, Any]] = [
    (r'.+_region', _REGION),
    (r'.+_font', _FONT),
    (r'.+_polygon', list[Point] | None),
    (r'draw_.+_overlay', bool | None),
    (r'.+_overlay', str | bool | None),
    (r'.+_format', str | None),
    (r'.+_template', str | None),
    (r'image\d+', str | None),
    (r'.+_unique', str | bool | None),   # the unique star of a text field: '<unique>' or ''
]

# Old-format defaults files spell a conditional value as '<key>_<class>'.
LEGACY_SUFFIX_RE = (
    r'^(?P<key>.+)_(?P<suffix>guardian|seeker|rogue|mystic|survivor|neutral|story'
    r'|weakness|basic weakness|story weakness|multi\d*\+?)$'
)


# ── Cards ────────────────────────────────────────────────────────────────────

class CardMeta(_Stored):
    """ Designer-facing card metadata (Card.get_meta). """
    folder: str | None = None
    bonded: list[str] | str | None = None
    set_aside: bool | None = None
    description: str | None = None
    notes: str | None = None
    tags: list[str] | str | None = None
    tts_metadata: dict[str, Any] | str | None = None
    investigator: str | None = None
    sorting: bool | None = None
    modified: float | str | None = None   # cloud merge timestamp
    arkham_build: dict[str, Any] | None = None  # overrides for the arkham.build export


class CardModel(_Stored):
    id: str | None = None
    name: str | None = None
    front: dict[str, Any]
    back: dict[str, Any]
    amount: int = 1
    encounter_set: str | None = None
    encounter_number: int | str | None = None
    project_number: int | str | None = None
    enumerated: str | None = None
    investigator: str | None = None
    investigator_id: str | None = None
    copyright: str | None = None
    language: str | None = None
    code: str | None = None
    subtitle: str | None = None
    thumbnail_url: str | None = None
    meta: CardMeta | None = None
    # pre-meta spellings, still read as fallbacks by project.sort_cards
    bonded: list[str] | str | None = None
    sorting: bool | None = None


# ── Encounter sets, guides ───────────────────────────────────────────────────

class CoverModel(_Stored):
    """ A box or pack cover for Tabletop Simulator (see shoggoth.tts_covers). """
    illustration: str | None = None
    illustration_scale: float | str | None = None
    illustration_pan_x: float | str | None = None
    illustration_pan_y: float | str | None = None
    illustration_bottom: str | None = None
    illustration_bottom_scale: float | str | None = None
    illustration_bottom_pan_x: float | str | None = None
    illustration_bottom_pan_y: float | str | None = None
    # [hue degrees, saturation, brightness], as Strange Eons stores a tint
    tint: list[float] | None = None
    title: str | None = None


class EncounterSetModel(_Stored):
    id: str | None = None
    name: str
    icon: str | None
    code: str | None = None
    order: int | str | None = None
    card_amount: int | None = None
    icon_url: str | None = None
    pack_cover: CoverModel | None = None
    meta: dict[str, Any] | None = None


class GuideSectionModel(_Stored):
    id: str | None = None
    type: str = 'blank'
    name: str = ''
    markdown: str = ''
    encounter_set_id: str | None = None


class GuideModel(_Stored):
    id: str
    name: str | None = None
    front_page: str | None = None
    format: str | None = None
    chapter: str | None = None
    sections: list[GuideSectionModel] = Field(default_factory=list)
    meta: dict[str, Any] | None = None


# ── Projects ─────────────────────────────────────────────────────────────────

class AssetRequirement(BaseModel):
    """ The asset pack a project was made with. """
    model_config = ConfigDict(extra='allow')

    branch: str | None = None
    commit: str | None = None
    # asset files that differed from that commit when the project was frozen
    modified: list[str] = Field(default_factory=list)


class Requirements(BaseModel):
    """ What a project is meant to be rendered with (Project.requires). """
    model_config = ConfigDict(extra='allow')

    shoggoth: str | None = None
    assets: AssetRequirement | None = None
    frozen: bool = False


class ProjectMeta(_Stored):
    dirty: list[str] | None = None
    language: str | None = None
    auto_hyphenate: bool | None = None
    french_punctuation: bool | None = None
    author: str | None = None
    description: str | None = None
    banner_url: str | None = None
    website_url: str | None = None
    status: str | None = None
    tags: list[str] | str | None = None


class ProjectModel(_Stored):
    version: int = 0
    id: str | None = None
    name: str
    code: str | None = None
    icon: str | None = None
    default_copyright: str | None = None
    language: str | None = None
    meta: ProjectMeta | None = None
    requires: Requirements | None = None
    box_cover: CoverModel | None = None
    cards: list[dict[str, Any]] = Field(default_factory=list)
    encounter_sets: list[dict[str, Any]] = Field(default_factory=list)
    guides: list[dict[str, Any]] = Field(default_factory=list)
    export_profiles: list[dict[str, Any]] = Field(default_factory=list)
    translations: Any = None


__all__ = [
    'COPY', 'SCHEMA_VERSION', 'FACE_KEY_FAMILIES', 'LEGACY_SUFFIX_RE',
    'FaceModel', 'DefaultsModel', 'VariantModel', 'ResolvedFace',
    'CardModel', 'CardMeta', 'CoverModel', 'EncounterSetModel', 'GuideModel', 'GuideSectionModel',
    'ProjectModel', 'ProjectMeta', 'Requirements', 'AssetRequirement',
]
