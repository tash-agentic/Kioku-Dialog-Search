import json
import sys
from types import SimpleNamespace
from zipfile import ZipFile
import io

import pytest

import updater as u
from tools.package import build


def release(tag, **kwargs):
    row = dict(tag_name=tag, prerelease="-dev." in tag or "-nightly." in tag, draft=False)
    row.update(kwargs)
    return row


def test_version_order():
    tags = ("v1.1.0-dev.1", "v1.1.0", "v1.1.0-nightly.1", "v1.1.0-nightly.2", "v1.1.1")
    keys = [u.version(tag) for tag in tags]
    assert keys == sorted(keys)
    assert u.version("v1.1.0-dev.1") == (1, 1, 0, 0, 1)
    assert u.version("v1.1.0") == (1, 1, 0, 1, 0)
    assert u.version("v1.1.0-nightly.2") == (1, 1, 0, 2, 2)
    assert u.version("v1.2.0") > u.version("v1.1.9-nightly.9")


@pytest.mark.parametrize("tag", [
    "v1.1.0-nightly.0", "v1.1.0-dev.0", "v1.1.0-nightly.01", "1.1.0", "v1.1", "v1.1.0-rc.1",
])
def test_invalid_version(tag):
    with pytest.raises(ValueError, match="Invalid"):
        u.version(tag)


def test_channels(monkeypatch):
    monkeypatch.setattr(u, "VERSION", "1.1.0")
    rows = [release(t) for t in (
        "v1.1.0-nightly.10", "v1.1.0-nightly.2", "v1.1.0-dev.9", "v1.0.9", "bad")]
    latest = {"url": None}

    def fetch(url):
        if "?" in url:
            return json.dumps(rows)
        return json.dumps(latest["url"])

    monkeypatch.setattr(u, "fetch", fetch)
    latest["url"] = release("v1.1.0")
    assert u.candidate("stable") is None
    assert u.candidate("nightly") == "v1.1.0-nightly.10"
    assert u.candidate("dev") == "v1.1.0-nightly.10"
    assert u.candidate("unknown") is None
    rows.append(release("v1.1.1"))
    latest["url"] = release("v1.1.1")
    assert u.candidate("stable") == "v1.1.1"
    assert u.candidate("nightly") == "v1.1.1"
    latest["url"] = release("v1.1.1-nightly.1")
    assert u.candidate("stable") is None
    latest["url"] = release("v1.1.1", draft=True)
    assert u.candidate("stable") is None
    latest["url"] = release("v1.1.1", prerelease=True)
    assert u.candidate("stable") is None
    rows.append(release("v1.1.2", draft=True))
    rows.append(release("v1.1.3", prerelease=True))
    rows.append(release("v1.1.1-nightly.4", prerelease=False))
    assert u.candidate("nightly") == "v1.1.1"


@pytest.mark.parametrize("tag", ["v1.2.3", "v1.2.3-nightly.1", "v1.2.3-dev.1"])
def test_update(tmp_path, monkeypatch, tag):
    archive = build(tag, tmp_path / "dist")
    root = tmp_path / "addon"
    (root / "kioku_dialog_search").mkdir(parents=True)
    meta = root / "meta.json"
    meta.write_bytes(b'{"config":{"update_channel":"dev"}}')
    (root / ".last-check").write_text("recent", encoding="utf-8")
    monkeypatch.setattr(u, "ROOT", root)
    monkeypatch.setattr(u, "candidate", lambda channel: tag)
    monkeypatch.setattr(u, "fetch", lambda url, *args: (archive.parent / url.split("/")[-1]).read_bytes())
    channel = "nightly" if "-" in tag[1:] else "stable"
    assert tag in u.check(channel, False)
    assert tag in u.check(channel, False)
    assert meta.read_bytes() == b'{"config":{"update_channel":"dev"}}'
    assert json.loads((root / "manifest.json").read_bytes())["human_version"] == tag[1:]
    assert tag[1:] in (root / "kioku_dialog_search/__init__.py").read_text()
    archive.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Checksum"):
        u.check(channel, True)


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


def _register_fakes(monkeypatch, config):
    starts, clicks, jobs, config_actions, titles = [], [], [], [], []
    action = SimpleNamespace(triggered=SimpleNamespace(connect=clicks.append))
    mw = SimpleNamespace(
        addonManager=SimpleNamespace(
            getConfig=lambda name: config,
            setConfigAction=lambda name, callback: config_actions.append((name, callback))),
        form=SimpleNamespace(menuTools=SimpleNamespace(
            addAction=lambda title: titles.append(title) or action)),
        taskman=SimpleNamespace(run_in_background=lambda job, done: jobs.append((job, done))))
    monkeypatch.setitem(sys.modules, "aqt", SimpleNamespace(
        mw=mw, gui_hooks=SimpleNamespace(profile_did_open=starts)))
    monkeypatch.setitem(sys.modules, "aqt.utils", SimpleNamespace(tooltip=lambda message: None))
    monkeypatch.setattr(u, "check", lambda *args: args)
    u.register()
    return starts, clicks, jobs, config_actions, titles


def test_registration(monkeypatch):
    config = {"auto_update": False, "update_channel": "dev"}
    starts, clicks, jobs, config_actions, titles = _register_fakes(monkeypatch, config)
    assert titles == ["Check for Updates (Kioku Dialog Search)"]
    assert config_actions and config_actions[0][0] == (u.__package__ or u.__name__).split(".")[0]
    starts[0]()
    assert not jobs
    starts[0]()
    assert not jobs
    clicks[0](False)
    assert jobs[0][0]() == ("nightly", True)
    jobs[0][1](SimpleNamespace(result=lambda: None))
    config.clear()
    starts[0]()
    assert len(jobs) == 1


def test_startup_check_once_per_launch(monkeypatch):
    starts, clicks, jobs, config_actions, titles = _register_fakes(monkeypatch, {})
    starts[0]()
    assert jobs[0][0]() == ("stable", False)
    jobs[0][1](SimpleNamespace(result=lambda: "No newer release found."))
    starts[0]()
    assert len(jobs) == 1
    clicks[0](False)
    assert jobs[1][0]() == ("stable", True)
    assert config_actions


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


def test_nightly_ignores_higher_dev_releases(monkeypatch):
    monkeypatch.setattr(u, "VERSION", "1.1.0")
    rows = [release("v1.2.0-dev.1"), release("v1.1.0-nightly.2"), release("v1.1.0")]
    monkeypatch.setattr(
        u,
        "fetch",
        lambda url: json.dumps(rows if "?" in url else release("v1.1.0")),
    )
    assert u.candidate("nightly") == "v1.1.0-nightly.2"


def test_nightly_checks_latest_stable_outside_first_page(monkeypatch):
    monkeypatch.setattr(u, "VERSION", "1.1.0")
    rows = [release("v1.1.0-nightly.5")]

    def fetch_with_stable(url):
        if "?" in url:
            return json.dumps(rows)
        return json.dumps(release("v1.2.0"))

    monkeypatch.setattr(u, "fetch", fetch_with_stable)
    assert u.candidate("nightly") == "v1.2.0"

    def fetch_without_stable(url):
        if "?" in url:
            return json.dumps(rows)
        raise u.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)

    monkeypatch.setattr(u, "fetch", fetch_without_stable)
    assert u.candidate("nightly") == "v1.1.0-nightly.5"

    for code in (403, 503):
        def fetch_http_error(url, status=code):
            if "?" in url:
                return json.dumps(rows)
            raise u.HTTPError(url, status, "Error", hdrs=None, fp=None)

        monkeypatch.setattr(u, "fetch", fetch_http_error)
        with pytest.raises(u.HTTPError) as exc_info:
            u.candidate("nightly")
        assert exc_info.value.code == code


def test_config_action_passes_selected_channel_and_returns_fallback(monkeypatch):
    config = {"auto_update": True, "update_channel": "nightly"}
    starts, clicks, jobs, config_actions, titles = _register_fakes(monkeypatch, config)
    captured = {}

    def fake_open_action(addon_module, on_check_updates=None):
        captured["addon_module"] = addon_module
        on_check_updates("stable")
        return True

    import kioku_dialog_search.config_dialog as cfg

    monkeypatch.setattr(cfg, "open_config_action", fake_open_action)
    assert config_actions[0][1]() is True
    assert jobs[0][0]() == ("stable", True)

    def boom(*_args, **_kwargs):
        raise RuntimeError("dialog boom")

    monkeypatch.setattr(cfg, "open_config_action", boom)
    assert config_actions[0][1]() is False
