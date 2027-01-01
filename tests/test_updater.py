import json
import sys
from types import SimpleNamespace
from zipfile import ZipFile
import io

import pytest

import updater as u
from tools.package import build


def release(tag):
    return dict(tag_name=tag, prerelease="-dev." in tag, draft=False)


def test_channels(monkeypatch):
    monkeypatch.setattr(u, "VERSION", "1.0.1")
    rows = [release(t) for t in ("v1.1.0-dev.10", "v1.1.0-dev.2", "v1.0.2", "bad")]
    monkeypatch.setattr(u, "fetch", lambda url: json.dumps(rows if "?" in url else rows[2]))
    assert u.candidate("dev") == "v1.1.0-dev.10"
    assert u.candidate("stable") == "v1.0.2"
    rows.append(release("v1.1.0"))
    assert u.candidate("dev") == "v1.1.0"
    monkeypatch.setattr(u, "VERSION", "1.1.0")
    assert u.candidate("dev") is None
    assert u.candidate("stable") is None


@pytest.mark.parametrize("tag", ["v1.2.3", "v1.2.3-dev.1"])
def test_update(tmp_path, monkeypatch, tag):
    archive = build(tag, tmp_path / "dist")
    root = tmp_path / "addon"
    (root / "kioku_dialog_search").mkdir(parents=True)
    meta = root / "meta.json"
    meta.write_bytes(b'{"config":{"update_channel":"dev"}}')
    monkeypatch.setattr(u, "ROOT", root)
    monkeypatch.setattr(u, "candidate", lambda channel: tag)
    monkeypatch.setattr(u, "fetch", lambda url, *args: (archive.parent / url.split("/")[-1]).read_bytes())
    assert tag in u.check("dev", False)
    assert u.check("dev", False) is None
    assert meta.read_bytes() == b'{"config":{"update_channel":"dev"}}'
    assert json.loads((root / "manifest.json").read_bytes())["human_version"] == tag[1:]
    assert tag[1:] in (root / "kioku_dialog_search/__init__.py").read_text()
    archive.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Checksum"):
        u.check("dev", True)


@pytest.mark.parametrize("name", ["../outside", "meta.json", "C:/bad", "kioku_dialog_search/../x"])
def test_unsafe_archive(name):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(name, "")
    with pytest.raises(ValueError, match="Unexpected"):
        u.unpack(data.getvalue(), "v1.2.3")


def test_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(u, "ROOT", tmp_path)
    first = tmp_path / "__init__.py"
    first.write_bytes(b"old")
    locked = tmp_path / "updater.py"
    locked.write_bytes(b"locked")
    replace = u.os.replace

    def swap(src, dest):
        if dest == locked and sys.platform != "win32":
            raise PermissionError()
        replace(src, dest)

    monkeypatch.setattr(u.os, "replace", swap)
    with locked.open("rb"), pytest.raises(PermissionError):
        u.install({"__init__.py": b"new", "config.json": b"new", "updater.py": b"new"})
    assert first.read_bytes() == b"old"
    assert locked.read_bytes() == b"locked"
    assert not (tmp_path / "config.json").exists()


def test_registration(monkeypatch):
    starts, clicks, jobs = [], [], []
    config = {"auto_update": False, "update_channel": "dev"}
    action = SimpleNamespace(triggered=SimpleNamespace(connect=clicks.append))
    mw = SimpleNamespace(
        addonManager=SimpleNamespace(getConfig=lambda name: config),
        form=SimpleNamespace(menuTools=SimpleNamespace(addAction=lambda title: action)),
        taskman=SimpleNamespace(run_in_background=lambda job, done: jobs.append((job, done))))
    monkeypatch.setitem(sys.modules, "aqt", SimpleNamespace(
        mw=mw, gui_hooks=SimpleNamespace(profile_did_open=starts)))
    monkeypatch.setitem(sys.modules, "aqt.utils", SimpleNamespace(tooltip=lambda message: None))
    monkeypatch.setattr(u, "check", lambda *args: args)
    u.register()
    starts[0]()
    assert not jobs
    clicks[0](False)
    assert jobs[0][0]() == ("dev", True)
    jobs[0][1](SimpleNamespace(result=lambda: None))
    config.clear()
    starts[0]()
    assert jobs[1][0]() == ("stable", False)


def test_incomplete_package(tmp_path):
    tag = "v1.2.3"
    data = io.BytesIO()
    with ZipFile(build(tag, tmp_path)) as original, ZipFile(data, "w") as partial:
        for name in original.namelist():
            if name != "kioku_dialog_search/safety.py":
                partial.writestr(name, original.read(name))
    with pytest.raises(ValueError, match="Incomplete"):
        u.unpack(data.getvalue(), tag)


def test_failed_recovery_keeps_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(u, "ROOT", tmp_path)
    (tmp_path / "__init__.py").write_bytes(b"original")
    replace = u.os.replace

    def fail(src, dest):
        if dest.name == "updater.py" or "old" in src.parts:
            raise PermissionError()
        replace(src, dest)

    monkeypatch.setattr(u.os, "replace", fail)
    with pytest.raises(u.RecoveryError):
        u.install({"__init__.py": b"new", "updater.py": b"new"})
    assert next(tmp_path.glob("*/old/__init__.py")).read_bytes() == b"original"
