One pair of files per format version that has upgrade functions
(see `shoggoth/version_upgrades.py`):

- `v<N>_before.json` — a small project as the previous version saved it
- `v<N>_after.json` — what the upgrades must turn it into

`tests/test_upgrades.py` fails when a version has upgrade functions but no pair.
