"""
Freezing: what gets recorded and copied, that the project's `shoggoth/`
folder really becomes where assets are read from, and that such assets are
left alone by the updater.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from shoggoth import files, freeze, updater
from shoggoth.project import Project

COMMIT = 'c0ffee1234567890'


@pytest.fixture
def assets(tmp_path, monkeypatch):
    """ A small stand-in asset pack, installed as the current one. """
    folder = tmp_path / 'installed' / 'assets'
    (folder / 'defaults').mkdir(parents=True)
    (folder / 'defaults' / 'asset.json').write_text('{"template": "a"}', encoding='utf-8')
    (folder / 'templates').mkdir()
    (folder / 'templates' / 'a.png').write_bytes(b'png')
    hashes = {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in folder.rglob('*') if path.is_file()}
    (folder / updater.ASSETS_STATE_FILE).write_text(
        json.dumps({'branch': 'v3', 'sha': COMMIT, 'files': hashes}), encoding='utf-8')
    for module in (files, updater):
        monkeypatch.setattr(module, 'asset_dir', folder)
    monkeypatch.setattr(files, 'prince_dir', tmp_path / 'installed' / 'prince')
    monkeypatch.setattr(files, 'frozen_root', None)
    return folder


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / 'My project'
    folder.mkdir()
    path = folder / 'project.json'
    path.write_text(json.dumps(Project.new('Mine', 'MINE', '')), encoding='utf-8')
    return Project.load(str(path))


def test_freeze_records_and_copies(assets, project):
    progress = []
    folder = freeze.freeze(project, lambda done, total: progress.append((done, total)))

    assert folder == Path(project.folder).resolve() / 'shoggoth'
    assert (folder / 'assets' / 'templates' / 'a.png').read_bytes() == b'png'
    assert (folder / 'assets' / updater.ASSETS_STATE_FILE).is_file()
    assert not (folder.parent / 'shoggoth.part').exists()
    assert progress and progress[-1][0] == progress[-1][1]

    saved = json.loads(Path(project.file_path).read_text(encoding='utf-8'))
    assert saved['requires'] == {
        'shoggoth': updater.get_current_version(),
        'assets': {'branch': 'v3', 'commit': COMMIT, 'modified': []},
        'frozen': True,
    }
    assert project.is_frozen and freeze.has_frozen_folder(project)
    assert files.frozen_folder_of(project.file_path) == folder
    assert freeze.mismatches(project) == []


def test_changed_assets_are_recorded(assets, project):
    (assets / 'templates' / 'a.png').write_bytes(b'my own template')
    (assets / 'defaults' / 'asset.json').unlink()
    freeze.freeze(project)
    assert project.requires['assets']['modified'] == ['defaults/asset.json', 'templates/a.png']


def test_mismatch_is_reported(assets, project):
    project.requires = {'shoggoth': '0.0.1', 'assets': {'branch': 'v3', 'commit': 'deadbeef00'}}
    found = freeze.mismatches(project)
    assert len(found) == 2 and '0.0.1' in found[0] and 'deadbee' in found[1]
    project.requires = None
    assert freeze.mismatches(project) == []


def test_refreezing_replaces_the_copy(assets, project):
    folder = freeze.freeze(project)
    (assets / 'templates' / 'b.png').write_bytes(b'new')
    (folder / 'assets' / 'templates' / 'a.png').unlink()
    freeze.freeze(project)
    assert sorted(p.name for p in (folder / 'assets' / 'templates').iterdir()) == ['a.png', 'b.png']


def test_a_foreign_shoggoth_folder_is_never_replaced(assets, project):
    other = Path(project.folder) / 'shoggoth'
    other.mkdir()
    (other / 'my notes.txt').write_text('keep me', encoding='utf-8')
    with pytest.raises(freeze.FreezeError):
        freeze.freeze(project)
    assert (other / 'my notes.txt').read_text(encoding='utf-8') == 'keep me'
    assert 'requires' not in json.loads(Path(project.file_path).read_text(encoding='utf-8'))


def test_unfreeze(assets, project):
    folder = freeze.freeze(project)
    freeze.unfreeze(project)
    assert not project.is_frozen
    assert project.requires['assets']['commit'] == COMMIT, 'what it was made with stays recorded'
    assert folder.is_dir()
    freeze.unfreeze(project, delete_files=True)
    assert not folder.exists()


def test_the_running_frozen_folder_cannot_be_replaced_or_removed(assets, project, monkeypatch):
    folder = freeze.freeze(project)
    monkeypatch.setattr(files, 'frozen_root', folder)
    with pytest.raises(freeze.FreezeError):
        freeze.freeze(project)
    with pytest.raises(freeze.FreezeError):
        freeze.unfreeze(project, delete_files=True)
    assert (folder / 'assets').is_dir()


def test_unmanaged_assets_are_never_updated(monkeypatch):
    monkeypatch.setattr(files, 'assets_unmanaged', True)
    assert updater.assets_available()
    assert updater.check_asset_update() is None
    with pytest.raises(RuntimeError):
        updater.reset_assets()


def _resolved_in_new_process(*argv):
    """ What shoggoth.files decides when Shoggoth is started with *argv*. """
    code = ('import sys, json; sys.argv = ["shoggoth", *sys.argv[1:]]; from shoggoth import files; '
            'print(json.dumps([str(files.asset_dir), str(files.prince_dir), files.assets_unmanaged, '
            'str(files.root_dir), str(files.cloud_cache_dir)]))')
    output = subprocess.run([sys.executable, '-c', code, *argv], capture_output=True, text=True, check=True).stdout
    return json.loads(output.strip().splitlines()[-1])


def test_a_project_on_the_command_line_brings_its_frozen_folder(assets, project, tmp_path):
    plain = _resolved_in_new_process()
    # (a development .env may already declare the assets unmanaged)
    assert plain[2] is False or os.environ.get('SHOGGOTH_UNMANAGED_ASSETS')

    folder = freeze.freeze(project)
    for argv in ([project.file_path], ['-r', project.file_path], ['-d', project.file_path]):
        asset_dir, prince_dir, unmanaged, root_dir, cloud_cache = _resolved_in_new_process(*argv)
        assert Path(asset_dir) == folder / 'assets'
        assert Path(prince_dir) == folder / 'prince'
        assert unmanaged is True
        # the user's own settings and cloud cache stay where they were
        assert root_dir == plain[3] and cloud_cache == plain[4]

    # a project without a frozen folder changes nothing
    other = tmp_path / 'other.json'
    other.write_text('{}', encoding='utf-8')
    assert _resolved_in_new_process(str(other))[:2] == plain[:2]
