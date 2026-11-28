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

No Qt in here.
"""
import json
import os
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


# ── Starting the frozen Shoggoth ─────────────────────────────────────────────

def launch_command(project):
    """ The command that opens the project with its frozen files: the copy of
        Shoggoth kept in the folder when there is one for this platform,
        otherwise this Shoggoth (which then uses the folder's assets).
    """
    folder = files.frozen_folder_of(project.file_path)
    project_path = str(Path(project.file_path).resolve())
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
