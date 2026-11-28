"""
Freezing a project: recording which Shoggoth and which asset pack it is meant
to be rendered with, and keeping a copy of both next to it, so that nothing
about how its cards look changes until the author decides it should.

A frozen project has

    "requires": { "shoggoth": "0.10.8",
                  "assets": { "branch": "v3", "commit": "ca077f7...", "modified": [] },
                  "frozen": true }

in its file, and a `shoggoth/` folder beside it:

    shoggoth/assets/    the asset pack, as it was
    shoggoth/prince/    Prince (PDF export), if it was installed
    shoggoth/app/       this build of Shoggoth, when frozen from an installed
                        build (running from source has nothing to copy)
    shoggoth/frozen.json  what was copied, and how to start app/

Shoggoth uses that folder instead of its own asset pack when it is started
from `shoggoth/app/`, or with the project file on the command line -- see
`files._find_frozen_root`. It can't switch while running, so a project opened
later only gets a notice and an offer to restart (shoggoth/ui/freeze_ui.py).
The folder's assets are never updated.

`freeze_copy` does the same for a copy of the project in a new folder (the
project's folder, plus any file it names outside it), leaving the original
project as it was -- for setting aside the version that goes to print.

No Qt in here.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

from shoggoth import files, updater


class FreezeError(Exception):
    pass


INFO_FILE = 'frozen.json'


def frozen_folder(project):
    """ Where the project's frozen Shoggoth lives (whether or not it exists). """
    return Path(project.folder).resolve() / files.FROZEN_FOLDER


def has_frozen_folder(project):
    return files.frozen_folder_of(project.file_path) is not None


def uses_frozen_folder(project):
    """ Whether this run is using the project's own frozen folder. """
    return files.frozen_root is not None and files.frozen_root == frozen_folder(project)


# ── What is running now ──────────────────────────────────────────────────────

def modified_assets():
    """ Asset files that differ from what the recorded commit installed
        (changed or deleted by the user). Hashes the whole pack: slow.
    """
    _, _, installed = updater._get_local_asset_state()
    modified = []
    for rel_path, expected in sorted(installed.items()):
        path = files.asset_dir / rel_path
        if not path.is_file() or updater._hash_file(path) != expected:
            modified.append(rel_path)
    return modified


def environment(check_modified=False):
    """ The `requires` block describing this run. """
    branch, commit, _ = updater._get_local_asset_state()
    assets = {'branch': branch, 'commit': commit}
    if check_modified:
        assets['modified'] = modified_assets()
    return {'shoggoth': updater.get_current_version(), 'assets': assets}


def mismatches(project):
    """ How this run differs from what the project requires: a list of
        sentences, empty when it matches or the project requires nothing.
    """
    requires = project.requires
    if not requires:
        return []
    current = environment()
    found = []
    wanted = requires.get('shoggoth')
    if wanted and wanted != current['shoggoth']:
        found.append(f"made with Shoggoth {wanted}, this is {current['shoggoth']}")
    wanted_assets = requires.get('assets') or {}
    wanted_commit, commit = wanted_assets.get('commit'), current['assets']['commit']
    if wanted_commit and wanted_commit != commit:
        found.append(f"made with asset pack {wanted_commit[:7]}, this is {(commit or 'unknown')[:7]}")
    return found


# ── Freezing ─────────────────────────────────────────────────────────────────

def _app_source():
    """ (folder to copy, executable inside it) for an installed build, or None
        when running from source.
    """
    if not getattr(sys, 'frozen', False):
        return None
    executable = Path(sys.executable).resolve()
    for parent in executable.parents:
        if parent.suffix == '.app':     # macOS bundle
            return parent, executable
    return executable.parent, executable


def _sources():
    """ {name in the frozen folder: folder to copy there} """
    sources = {'assets': files.asset_dir}
    if files.prince_dir.is_dir():
        sources['prince'] = files.prince_dir
    if app := _app_source():
        folder, _ = app
        sources['app/' + folder.name if folder.suffix == '.app' else 'app'] = folder
    return sources


def _tree_files(folder):
    for root, _, names in os.walk(folder):
        for name in names:
            yield Path(root) / name


def copy_size():
    """ Bytes a freeze would copy. """
    return sum(path.stat().st_size for folder in _sources().values() for path in _tree_files(folder) if path.is_file())


def check_can_freeze(project):
    """ Raises FreezeError when the project can't be frozen. """
    if project.is_cloud_project:
        raise FreezeError("A cloud project's folder is synced, so it can't hold a frozen copy of Shoggoth.")
    if not Path(project.file_path).is_file():
        raise FreezeError("Save the project before freezing it.")
    if uses_frozen_folder(project):
        raise FreezeError("Shoggoth is running from this project's frozen files, so they can't be replaced. "
                          "Start your installed Shoggoth to freeze the project again.")
    if not files.asset_dir.is_dir():
        raise FreezeError("There is no asset pack to copy.")
    target = frozen_folder(project)
    if target.exists() and not _is_ours(target):
        raise FreezeError(f"{target} already exists and isn't a frozen Shoggoth folder. Move it out of the way first.")


def _is_ours(folder):
    """ Whether an existing folder is one we made (and so may replace or remove). """
    return folder.is_dir() and ((folder / INFO_FILE).is_file() or (folder / 'assets').is_dir() or not any(folder.iterdir()))


def freeze(project, progress=None):
    """ Copies this run's assets (and Prince, and the app when installed) next
        to the project, records them in the project's `requires`, and saves.
        `progress(done_bytes, total_bytes)` is called as the copy advances.

        The copy is built beside the final folder and swapped in at the end,
        so an interrupted freeze leaves the project as it was.
    """
    check_can_freeze(project)
    target = frozen_folder(project)
    staging = target.with_name(target.name + '.part')
    if staging.exists():
        shutil.rmtree(staging)

    sources = _sources()
    total = copy_size()
    done = 0

    def copy(source, destination):
        nonlocal done
        shutil.copy2(source, destination)
        done += os.path.getsize(destination)
        if progress:
            progress(done, total)

    try:
        for name, source in sources.items():
            # symlinks as they are: a macOS app bundle is full of them
            shutil.copytree(source, staging / name, symlinks=True, copy_function=copy)

        requires = environment(check_modified=True)
        requires['frozen'] = True
        info = dict(requires, platform=sys.platform)
        if app := _app_source():
            folder, executable = app
            base = Path('app') / folder.name if folder.suffix == '.app' else Path('app')
            info['app'] = (base / executable.relative_to(folder)).as_posix()
        (staging / INFO_FILE).write_text(json.dumps(info, indent=4), encoding='utf-8')

        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    project.requires = requires
    project.save()
    return target


def unfreeze(project, delete_files=False):
    """ Lets the project follow the installed Shoggoth and assets again. What
        it was made with stays recorded; the frozen folder is kept unless
        `delete_files` (it can't be removed while this run is using it).
    """
    requires = dict(project.requires or {})
    requires.pop('frozen', None)
    project.requires = requires
    project.save()
    target = frozen_folder(project)
    if delete_files and target.exists():
        if uses_frozen_folder(project):
            raise FreezeError("Shoggoth is running from this project's frozen files, so they can't be removed.")
        if not _is_ours(target):
            raise FreezeError(f"{target} isn't a frozen Shoggoth folder; it was left alone.")
        shutil.rmtree(target)


# ── Freezing a copy ──────────────────────────────────────────────────────────

# Where a frozen copy keeps the files the project named outside its folder.
OUTSIDE_FILES = 'outside files'

_SRC_RE = re.compile(r'(src\s*=\s*")([^"]+)(")', flags=re.IGNORECASE)


def _project_tree(project):
    """ Every file in the project's folder that a frozen copy takes along:
        all of it, except a frozen folder of its own (it gets a fresh one). """
    folder = Path(project.folder).resolve()
    skip = {folder / files.FROZEN_FOLDER, folder / (files.FROZEN_FOLDER + '.part')}
    for root, dirs, names in os.walk(folder):
        root = Path(root)
        dirs[:] = [d for d in dirs if root / d not in skip]
        for name in names:
            yield root / name


def copy_project_size(project):
    """ Bytes freeze_copy copies on top of copy_size(): the project's folder. """
    return sum(path.stat().st_size for path in _project_tree(project) if path.is_file())


def check_can_freeze_copy(project, destination):
    """ Raises FreezeError when the project can't be copied to destination. """
    if project.is_cloud_project:
        raise FreezeError("Cloud projects can't be frozen. Save a local copy first (File → Save Project As).")
    if not Path(project.file_path).is_file():
        raise FreezeError("Save the project before freezing it.")
    if project.has_unsaved_changes():
        raise FreezeError("The project has unsaved changes. Save it first: the copy is made from the saved file.")
    if project.is_modification:
        parent = Path(project.parent_path).resolve()
        if not parent.is_relative_to(Path(project.folder).resolve()):
            raise FreezeError("This modification's parent project is outside its folder, so a copy couldn't "
                              "find it. Freeze it in place instead (Project → Freeze Project).")
    destination = Path(destination).resolve()
    if destination.is_relative_to(Path(project.folder).resolve()):
        raise FreezeError("The copy can't go inside the project's own folder.")
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise FreezeError(f"{destination} isn't empty. Choose a new or empty folder.")
    if not files.asset_dir.is_dir():
        raise FreezeError("There is no asset pack to copy.")


def _localize(value, folder, source, copied):
    """ value with every path to a file outside the project's folder -- an
        absolute one, or a relative one leading out of it ('../art/x.png',
        relative to `source`, the original folder) -- replaced by a copy of
        that file in folder/OUTSIDE_FILES, relative to folder (the copy).
        Walks dicts and lists; `<image src="...">` in text too. """
    if isinstance(value, dict):
        return {key: _localize(item, folder, source, copied) for key, item in value.items()}
    if isinstance(value, list):
        return [_localize(item, folder, source, copied) for item in value]
    if not isinstance(value, str):
        return value
    if '<' in value and 'src' in value.lower():
        return _SRC_RE.sub(lambda m: m[1] + _localize_path(m[2], folder, source, copied) + m[3], value)
    return _localize_path(value, folder, source, copied)


def _localize_path(value, folder, source, copied):
    if not value or len(value) > 1024 or '\n' in value:
        return value
    if os.path.isabs(value):
        path = Path(value)
    elif value.startswith('..'):
        path = source / value
    else:
        return value
    try:
        resolved = path.resolve()
        if not resolved.is_file() or resolved.is_relative_to(folder) or resolved.is_relative_to(source):
            return value
    except OSError:
        return value
    if value not in copied:
        target_folder = folder / OUTSIDE_FILES
        target_folder.mkdir(exist_ok=True)
        target = target_folder / path.name
        counter = 1
        while target.exists():
            target = target_folder / f'{path.stem}_{counter}{path.suffix}'
            counter += 1
        shutil.copy2(path, target)
        copied[value] = target.relative_to(folder).as_posix()
    return copied[value]


def freeze_copy(project, destination, progress=None):
    """ Copies the project's folder to destination (which must be new or
        empty), brings along any file the project names by an absolute path
        outside its folder, and freezes the copy (see freeze). The original
        project isn't changed. Returns the copy's project file.

        `progress(done_bytes, total_bytes)` covers both the project's files
        and the frozen Shoggoth.
    """
    from shoggoth.project import Project
    check_can_freeze_copy(project, destination)
    source = Path(project.folder).resolve()
    destination = Path(destination).resolve()
    project_bytes = copy_project_size(project)
    total = project_bytes + copy_size()
    done = 0

    def report(extra=0):
        if progress:
            progress(done + extra, total)

    destination.mkdir(parents=True, exist_ok=True)
    try:
        for path in _project_tree(project):
            target = destination / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            done += path.stat().st_size
            report()

        copy_path = destination / Path(project.file_path).resolve().relative_to(source)
        raw = json.loads(copy_path.read_text(encoding='utf-8'))
        localized = _localize(raw, destination, source, {})
        if localized != raw:
            copy_path.write_text(json.dumps(localized, indent=4, ensure_ascii=False), encoding='utf-8')

        copy = Project.load(str(copy_path))
        freeze(copy, lambda copied, _total: report(copied))
    except BaseException:
        # only remove what we made: the folder was new or empty
        shutil.rmtree(destination, ignore_errors=True)
        raise
    return copy_path


# ── Starting the frozen Shoggoth ─────────────────────────────────────────────

def launch_command(project):
    """ The command that opens the project with its frozen files: the copy of
        Shoggoth kept in the folder when there is one for this platform,
        otherwise this Shoggoth (which then uses the folder's assets).
    """
    return launch_command_for(project.file_path)


def launch_command_for(project_file):
    """ launch_command for a project file that isn't open. """
    folder = files.frozen_folder_of(project_file)
    project_path = str(Path(project_file).resolve())
    if folder:
        try:
            info = json.loads((folder / INFO_FILE).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            info = {}
        app = folder / info['app'] if info.get('app') else None
        if app and app.is_file() and info.get('platform') == sys.platform:
            return [str(app), project_path]
    if getattr(sys, 'frozen', False):
        return [sys.executable, project_path]
    return [sys.executable, '-m', 'shoggoth.tool', project_path]
