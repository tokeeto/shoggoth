"""
Value types shared by the schema models, and the helpers that turn the loose
values found in project files into something code can reason about.

Project files stay as they are: nothing here is ever written back. A level is
stored as "0", 0, "Custom", "None", null or not at all, and a user with their
own templates may store anything else -- these helpers only decide how such a
value *reads*.
"""
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, TypeAdapter

# A defaults file may say "<copy>" for any field: use the other side's value.
COPY = '<copy>'


def parse_level(value) -> int | str | None:
    """ A card level as code should see it:
        None    -- the card has no level (distinct from level 0)
        int     -- a numeric level
        'custom' -- the level box is drawn by the user's own overlay
        str     -- anything else a custom setup uses, left alone
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text == '' or text.lower() == 'none':
        return None
    if text.lower() == 'custom':
        return 'custom'
    try:
        return int(text)
    except ValueError:
        return text


def parse_stat(value) -> str | None:
    """ A printed number-ish value (cost, health, clues, ...) as a string, or
        None when the card has none. Stats are text on purpose: "X", "-",
        "2<per>" and "?" are all real values.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return str(int(value))
    text = str(value)
    return text if text.strip() != '' else None


def as_int(value) -> int | None:
    """ The numeric value of a stat, or None when it has none ("X", "-", ...). """
    if value is None or value == '' or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def per_value(value) -> tuple[int | None, bool]:
    """ Splits a stat into its number and whether it is per investigator
        ("2<per>" -> (2, True)).
    """
    if not value:
        return None, False
    text = str(value)
    per = '<per>' in text
    return as_int(text.replace('<per>', '').strip()), per


def parse_str_list(value) -> list[str]:
    """ A list of names (classes, slots, connections): tolerates a missing
        value and the comma-separated string older files used.
    """
    if value is None or value == '' or value == COPY:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(',') if part.strip()]
    return [str(item) for item in value if item not in (None, '')]


def parse_text(value) -> str:
    return '' if value is None else str(value)


Level = Annotated[int | str | None, BeforeValidator(parse_level)]
Stat = Annotated[str | None, BeforeValidator(parse_stat)]
StrList = Annotated[list[str], BeforeValidator(parse_str_list)]
Text = Annotated[str, BeforeValidator(parse_text)]

# How a stat may be *stored*: the editors write strings, templates and hand
# edited files also hold numbers.
StoredStat = str | int | float | None


class Region(BaseModel):
    """ Where something is drawn, in the card's 1644x2244 canvas space.
        An attached region has no box of its own: the field is laid out with
        the one named by attach_after/attach_before.
    """
    model_config = ConfigDict(extra='forbid')

    x: float = 0
    y: float = 0
    width: float = 0
    height: float = 0
    attached: bool = False
    is_attached: bool = False
    attach_after: str | None = None
    attach_before: str | None = None


class Font(BaseModel):
    """ How a text field is set. """
    model_config = ConfigDict(extra='forbid')

    font: str | None = None
    size: float | None = None
    min_size: float | None = None
    color: str | None = None
    outline: float | None = None
    outline_color: str | None = None
    alignment: str | None = None
    valignment: str | None = None
    rotation: float | None = None


Point = tuple[float, float]


_adapters: dict = {}


def validate_as(annotation, value) -> Any:
    """ Validates *value* against a bare annotation (raises ValidationError). """
    key = repr(annotation)
    if key not in _adapters:
        _adapters[key] = TypeAdapter(annotation)
    return _adapters[key].validate_python(value)
