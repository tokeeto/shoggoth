"""Asset pack download/update: no network, a fake GitHub behind `requests.get`."""
import io
import zipfile

import pytest

from shoggoth import files, updater

SHA = "f641b23b607936b0ff62672bea4dbdaa5a4b3f84"
PACK = {"defaults/asset.json": b'{"a": 1}', "fonts/x.ttf": b"font", "icons/i.png": b"png"}


def _zip(contents, comment=SHA):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path, data in contents.items():
            zf.writestr(f"shoggoth_assets-4/{path}", data)
        zf.comment = comment.encode()
    return buf.getvalue()


class _Response:
    def __init__(self, content=b"", json=None, status=200):
        self.content, self._json, self.status_code = content, json, status
        self.headers = {"content-length": str(len(content))}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise updater.requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self._json

    def iter_content(self, chunk_size):
        yield self.content


class FakeGitHub:
    """api.github.com answers only when `api_up` (it is rate limited to 60 calls an hour)."""

    def __init__(self, contents, sha=SHA):
        self.contents, self.sha, self.api_up = dict(contents), sha, True

    def get(self, url, **kwargs):
        if url.startswith(updater.ASSETS_API):
            if not self.api_up:
                return _Response(status=403)
            if "/commits/" in url:
                return _Response(json={"sha": self.sha})
            if "/git/trees/" in url:
                return _Response(json={"tree": [
                    {"path": p, "type": "blob", "sha": updater._git_blob_sha(d)} for p, d in self.contents.items()]})
            return _Response(status=404)
        if url.endswith(".zip"):
            return _Response(_zip(self.contents, self.sha))
        if url.startswith(updater.ASSETS_RAW_BASE):
            path = url.split(f"/{self.sha}/", 1)[1]
            return _Response(self.contents[path]) if path in self.contents else _Response(status=404)
        raise AssertionError(url)


@pytest.fixture
def github(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "asset_dir", tmp_path / "assets")
    monkeypatch.setattr(files, "assets_unmanaged", False)
    monkeypatch.setattr(updater, "_RETRY_DELAY", 0)
    fake = FakeGitHub(PACK)
    monkeypatch.setattr(updater.requests, "get", fake.get)
    return fake


def test_full_download_is_recorded_without_the_api(github):
    """The API being rate limited must not leave a downloaded pack unrecorded,
    or every launch downloads it all again."""
    github.api_up = False
    assert not updater.assets_available()
    plan = updater.check_asset_update()
    assert plan.full
    updater.apply_asset_update(plan)
    assert updater.assets_available()
    assert updater._get_local_asset_state()[1] == SHA
    assert updater.check_asset_update() is None


def test_branch_change_redownloads_once(github):
    updater._save_local_asset_state("v3", "0" * 40, {})
    updater.download_full_assets()
    assert updater.assets_available()
    assert updater.check_asset_update() is None


def test_partial_failure_keeps_the_pack_and_repairs_only_the_failed_file(github, monkeypatch):
    real_write = updater._write_verified
    locked = updater.asset_dir / "fonts/x.ttf"
    locked.parent.mkdir(parents=True)
    locked.write_bytes(b"old font")  # e.g. the previous pack's font, held open

    def write(target, data):
        if target == locked:
            raise PermissionError("in use")
        return real_write(target, data)

    monkeypatch.setattr(updater, "_write_verified", write)
    with pytest.raises(updater.AssetFilesFailed) as err:
        updater.download_full_assets()
    assert err.value.failed == ["fonts/x.ttf"]
    assert updater.assets_available()
    assert updater._get_repair_list() == ["fonts/x.ttf"]

    # next launch: only the failed file, and not mistaken for a user edit
    monkeypatch.setattr(updater, "_write_verified", real_write)
    plan = updater.check_asset_update()
    assert not plan.full
    assert [(c.path, c.state) for c in plan.changes] == [("fonts/x.ttf", "update")]
    result = updater.apply_asset_update(plan)
    assert not result.failed and not result.skipped
    assert locked.read_bytes() == b"font"
    assert updater._get_repair_list() == []
    assert updater.check_asset_update() is None


def test_repair_survives_a_new_commit(github, monkeypatch):
    real_write = updater._write_verified
    monkeypatch.setattr(updater, "_write_verified",
                        lambda t, d: (_ for _ in ()).throw(OSError("x")) if t.name == "i.png" else real_write(t, d))
    with pytest.raises(updater.AssetFilesFailed):
        updater.download_full_assets()
    monkeypatch.setattr(updater, "_write_verified", real_write)

    github.sha = "1" * 40
    github.contents["icons/i.png"] = b"png2"
    plan = updater.check_asset_update()
    assert {c.path for c in plan.changes if c.state == "update"} == {"icons/i.png"}
    updater.apply_asset_update(plan)
    assert (updater.asset_dir / "icons/i.png").read_bytes() == b"png2"
    assert updater._get_local_asset_state()[1] == github.sha
    assert updater._get_repair_list() == []


def test_archive_without_commit_falls_back_to_unknown(github, monkeypatch):
    github.api_up = False
    monkeypatch.setattr(updater.requests, "get", lambda url, **kw: (
        _Response(_zip(PACK, comment="")) if url.endswith(".zip") else github.get(url, **kw)))
    updater.download_full_assets()
    assert updater.assets_available()
    assert updater._get_local_asset_state()[1] == updater.UNKNOWN_SHA
