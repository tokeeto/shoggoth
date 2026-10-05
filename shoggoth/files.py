from pathlib import Path
from platformdirs import PlatformDirs
import os
import platform
import re
import sys
import shoggoth

def path_key(path):
    """Canonical string for comparing paths from different sources (cache keys,
    file-system events): normalized separators and, on Windows, case."""
    return os.path.normcase(os.path.normpath(str(path)))


dirs = PlatformDirs("Shoggoth", "Shoggoth")
# The user's own things: settings, session, logs, cloud cache.
root_dir = Path(dirs.user_data_dir)

# A frozen project keeps the Shoggoth it was made with in a folder of this
# name next to the project file (see shoggoth/freeze.py): assets/, prince/
# and, when frozen from an installed build, app/.
FROZEN_FOLDER = "shoggoth"


def frozen_folder_of(project_path):
    """The frozen Shoggoth folder next to a project file, or None."""
    folder = Path(project_path).resolve().parent / FROZEN_FOLDER
    return folder if (folder / "assets").is_dir() else None


def _find_frozen_root():
    """The frozen folder this run should use, decided once at startup (the
    asset folders below are module constants, so it can't change while
    running): the one this copy of Shoggoth lives in, or the one of a project
    named on the command line."""
    if getattr(sys, 'frozen', False):
        for parent in Path(sys.executable).resolve().parents:
            if parent.name == FROZEN_FOLDER and (parent / "assets").is_dir():
                return parent
    for arg in sys.argv[1:]:
        if arg.startswith('-'):
            continue
        try:
            if Path(arg).is_file() and (folder := frozen_folder_of(arg)):
                return folder
        except OSError:
            continue
    return None


frozen_root = _find_frozen_root()

# Where the things a render depends on come from (assets, Prince): the frozen
# folder when there is one, the user's data folder otherwise.
resource_dir = frozen_root or root_dir

# Check if a custom asset directory is set via environment variable
custom_asset_dir = os.environ.get("SHOGGOTH_ASSET_DIR")

if frozen_root:
    asset_dir = frozen_root / "assets"
    print('frozen asset dir', asset_dir)
elif custom_asset_dir:
    asset_dir = Path(custom_asset_dir)
    print('custom asset dir', asset_dir)
else:
    asset_dir = root_dir / "assets"
    print('standard asset dir', asset_dir)

# Unmanaged assets are never downloaded, updated or reset: a frozen folder's
# are exactly what the project was made with.
assets_unmanaged = bool(frozen_root) or bool(os.environ.get("SHOGGOTH_UNMANAGED_ASSETS"))

defaults_dir = asset_dir / "defaults"
font_dir = asset_dir / "fonts"
overlay_dir = asset_dir / "overlays"
template_dir = asset_dir / "templates"
icon_dir = asset_dir / "icons"
guide_dir = asset_dir / "guide"
translation_dir = asset_dir / "translations"

tts_dir = None
prince_dir = resource_dir / "prince"
cloud_cache_dir = root_dir / "cloud_cache"

# TTS Output folder
if platform.system() == "Windows":
    tts_dir = Path(os.environ["USERPROFILE"]) / "Documents" / "My Games" / "Tabletop Simulator" / "Saves" / "Saved Objects"
else:
    tts_dir = Path(os.path.expanduser("~"))/"Library"/"Tabletop Simulator"/"Saves"/"Saved Objects"
    if not tts_dir.exists():
        tts_dir = Path(os.path.expanduser("~"))/".local"/"share"/"Tabletop Simulator"/"Saves"/"Saved Objects"

# fallback
if not tts_dir.exists():
    tts_dir = None


def get_last_path(id:str) -> Path:
    """ Returns the last path used in finding a given resource. """
    last_paths = shoggoth.app.settings.get('last_paths', {})
    if id not in last_paths:
        return Path.home()
    return Path(last_paths[id])


def set_last_path(id:str, path:Path|str):
    """ Sets the last path used in finding a given resource. """
    shoggoth.app.settings.setdefault('last_paths', {})[id] = str(path)
    shoggoth.app.save_settings()


def safe_filename(name: str) -> str:
    """ Strips characters that are invalid/unsafe in file and folder names. """
    return re.sub(r'[^\w\-. ]', '_', name).strip() or 'export'


def default_export_folder(project) -> Path:
    """ The default export folder for a project: named after it, but with the
        name sanitized so path-invalid characters (e.g. '/') don't break it. """
    return project.folder / f'Export of {safe_filename(project.name)}'
