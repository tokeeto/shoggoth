"""
The declared contract for Shoggoth's data.

Projects are, and stay, plain JSON-shaped dicts: that is what makes "render
any key a template asks for", modification overlays, cloud merging and the
`<copy>`/variants fallback chain work. This package sits beside them:

  models.py    what the stored data and the defaults files look like
  types.py     how loose stored values (level, stats, lists) should read
  validate.py  checks data against the models, returning problems
  strict.py    test-time switch that makes undeclared key access raise

Code that reasons about the game (exports, sorting, the tree) reads values
through `Face.resolved`, a `ResolvedFace`, instead of `face.get(key, default)`.
"""
from shoggoth.schema.models import *  # noqa: F401,F403
from shoggoth.schema.types import as_int, per_value, parse_level, parse_stat  # noqa: F401
from shoggoth.schema.validate import (  # noqa: F401
    Problem, is_face_key, validate_card, validate_defaults, validate_face, validate_project,
)
