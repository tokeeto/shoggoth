"""
Checks project data and defaults files against the models, returning a list
of problems rather than raising: a user's project must always open, so the
app only logs what it finds. The tests assert the list is empty.
"""
import logging
import re
from typing import NamedTuple

from pydantic import ValidationError

from shoggoth.schema import models
from shoggoth.schema.types import validate_as

logger = logging.getLogger('shoggoth')

_FAMILIES = [(re.compile(f'^(?:{pattern})$'), annotation) for pattern, annotation in models.FACE_KEY_FAMILIES]
_LEGACY_SUFFIX = re.compile(models.LEGACY_SUFFIX_RE)

FACE_FIELDS = frozenset(models.FaceModel.model_fields)
DEFAULTS_FIELDS = frozenset(models.DefaultsModel.model_fields)
CARD_FIELDS = frozenset(models.CardModel.model_fields)
CARD_META_FIELDS = frozenset(models.CardMeta.model_fields)


class Problem(NamedTuple):
    where: str      # e.g. 'cards["Roland Banks"].front.level_region'
    message: str
    kind: str       # 'type': a value has the wrong shape; 'unknown': a key nothing declares

    def __str__(self):
        return f'{self.where}: {self.message}'


def _family(key):
    for pattern, annotation in _FAMILIES:
        if pattern.match(key):
            return annotation
    return None


def face_key_annotation(key):
    """ What the schema says about a face key: ('declared', None) for a model
        field, ('family', annotation) for a key recognised by its shape, or
        None when the schema doesn't know it. A legacy '<key>_<class>' key
        counts as whatever <key> is.
    """
    if key in DEFAULTS_FIELDS:
        return 'declared', None
    annotation = _family(key)
    if annotation is not None:
        return 'family', annotation
    legacy = _LEGACY_SUFFIX.match(key)
    if legacy:
        return face_key_annotation(legacy.group('key'))
    return None


def is_face_key(key):
    return face_key_annotation(key) is not None


def _model_problems(model, data, where):
    try:
        model.model_validate(data)
    except ValidationError as e:
        return [
            Problem('.'.join([where, *map(str, error['loc'])]), f"{error['msg']} (got {error['input']!r:.80})", 'type')
            for error in e.errors()
        ]
    return []


def validate_face(data, where='face', model=models.FaceModel):
    """ Problems with one face's stored data (or a defaults file's keys). """
    if not isinstance(data, dict):
        return [Problem(where, f'expected an object, got {type(data).__name__}', 'type')]
    problems = _model_problems(model, data, where)
    declared = frozenset(model.model_fields)
    for key, value in data.items():
        if key in declared:
            continue
        known = face_key_annotation(key)
        if known is None:
            # a key with a region of its own is a user-defined text field
            # (see renderer.discovered_text_fields): any printable value goes
            if f'{key}_region' in data:
                if isinstance(value, (dict, list)):
                    problems.append(Problem(f'{where}.{key}', 'a text field must hold text', 'type'))
            else:
                problems.append(Problem(f'{where}.{key}', 'unknown key', 'unknown'))
            continue
        kind, annotation = known
        if kind == 'declared':
            # legacy '<key>_<class>' of a declared field: same type as the field
            base = _LEGACY_SUFFIX.match(key).group('key')
            annotation = models.DefaultsModel.model_fields[base].annotation
        try:
            validate_as(annotation, value)
        except ValidationError as e:
            for error in e.errors():
                problems.append(Problem(
                    '.'.join([where, key, *map(str, error['loc'])]),
                    f"{error['msg']} (got {error['input']!r:.80})", 'type',
                ))
    return problems


def validate_defaults(data, where='defaults', inherited_keys=()):
    """ Problems with a card type's defaults file. Text fields declared by a
        variant block count for the whole file, and the other way round;
        *inherited_keys* are the keys of the file's parent chain.
    """
    if not isinstance(data, dict):
        return [Problem(where, f'expected an object, got {type(data).__name__}', 'type')]
    problems = []
    variants = data.get('variants') or []
    all_keys = set(data) | set(inherited_keys)
    for variant in variants:
        if isinstance(variant, dict) and isinstance(variant.get('set'), dict):
            all_keys |= set(variant['set'])
    # keys present only so the '<key>_region' lookups below see every block
    padding = {key: None for key in all_keys if key.endswith('_region')}

    def check(block, block_where, model):
        found = validate_face({**padding, **block}, block_where, model)
        return [p for p in found if p.where.split('.')[-1] in block or p.kind == 'type']

    problems += check(data, where, models.DefaultsModel)
    for index, variant in enumerate(variants):
        if isinstance(variant, dict) and isinstance(variant.get('set'), dict):
            problems += check(variant['set'], f'{where}.variants[{index}].set', models.FaceModel)
    return problems


def _label(element, index):
    name = element.get('name') if isinstance(element, dict) else None
    return f'[{name!r}]' if name else f'[{index}]'


def validate_card(data, where='card'):
    if not isinstance(data, dict):
        return [Problem(where, f'expected an object, got {type(data).__name__}', 'type')]
    problems = _model_problems(models.CardModel, data, where)
    problems += [Problem(f'{where}.{key}', 'unknown key', 'unknown') for key in data if key not in CARD_FIELDS]
    for side in ('front', 'back'):
        if isinstance(data.get(side), dict):
            problems += validate_face(data[side], f'{where}.{side}')
    return problems


def validate_project(data):
    """ Problems with a whole project file's data. """
    problems = _model_problems(models.ProjectModel, data, 'project')
    if not isinstance(data, dict):
        return problems
    known = frozenset(models.ProjectModel.model_fields)
    problems += [Problem(f'project.{key}', 'unknown key', 'unknown') for key in data if key not in known]
    for kind, model in (('encounter_sets', models.EncounterSetModel), ('guides', models.GuideModel)):
        for index, element in enumerate(data.get(kind) or []):
            problems += _model_problems(model, element, f'{kind}{_label(element, index)}')
    for index, card in enumerate(data.get('cards') or []):
        problems += validate_card(card, f'cards{_label(card, index)}')
    return problems


_RESOLVED_FIELDS = tuple(models.ResolvedFace.model_fields)


def resolve_face(face):
    """ Builds the ResolvedFace of a shoggoth.card.Face (see Face.resolved).

        A value that can't be read as its type is dropped (it reads as
        absent) and logged; under strict mode it raises instead.
    """
    from shoggoth.schema import strict
    values = {key: face.get(key, None) for key in _RESOLVED_FIELDS}
    values = {key: value for key, value in values.items() if value is not None}
    try:
        return models.ResolvedFace.model_validate(values)
    except ValidationError as e:
        if strict.enabled:
            raise
        for error in e.errors():
            logger.warning('card %r: ignoring %s=%r (%s)', face.card.name, error['loc'][0], error['input'], error['msg'])
            values.pop(error['loc'][0], None)
        return models.ResolvedFace.model_validate(values)
