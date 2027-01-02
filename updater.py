"""GitHub-only updates. No dialog imports or Qt work on the worker thread."""

import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile

VERSION = "1.1.0"
ROOT = Path(__file__).resolve().parent
REPO = "tash-agentic/Kioku-Dialog-Search"
API = f"https://api.github.com/repos/{REPO}/releases"
ASSET = "kioku-dialog-search.ankiaddon"
LIMIT = 4 << 20
LOG = logging.getLogger(__name__)


def normalize_channel(channel):
    if isinstance(channel, str) and channel.strip().lower() in ("nightly", "dev"):
        return "nightly"
    return "stable"


def version(tag):
    number = r"(0|[1-9][0-9]*)"
    match = re.fullmatch(
        rf"v{number}\.{number}\.{number}(?:-(dev|nightly)\.([1-9][0-9]*))?", tag)
    if not match:
        raise ValueError("Invalid release tag")
    major, minor, patch, kind, serial = match.groups()
    rank = {None: 1, "nightly": 2, "dev": 0}[kind]
    return int(major), int(minor), int(patch), rank, int(serial or 0)


def fetch(url, limit=LIMIT):
    request = Request(url, headers={"User-Agent": "Kioku-Dialog-Search/" + VERSION})
    with urlopen(request, timeout=12) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Oversized response")
    return data


def candidate(channel):
    channel = normalize_channel(channel)
    if channel == "nightly":
        releases = list(json.loads(fetch(API + "?per_page=100")))
        try:
            releases.append(json.loads(fetch(API + "/latest")))
        except HTTPError as exc:
            if exc.code != 404:
                raise
    else:
        releases = [json.loads(fetch(API + "/latest"))]
    choices = {}
    for release in releases:
        if release["draft"]:
            continue
        tag = release["tag_name"]
        try:
            key = version(tag)
        except ValueError:
            continue
        if key[3] == 0:
            continue
        if release["prerelease"] != (key[3] != 1):
            continue
        if channel == "stable" and (release["prerelease"] or key[3] != 1):
            continue
        if key > version("v" + VERSION):
            choices[key] = tag
    return choices[max(choices)] if choices else None


def unpack(data, tag):
    files = {}
    with ZipFile(io.BytesIO(data)) as archive:
        if sum(i.file_size for i in archive.infolist()) > LIMIT:
            raise ValueError("Oversized package")
        for item in archive.infolist():
            name = item.filename
            if name in files or not (name in {"__init__.py", "updater.py", "config.json", "manifest.json"}
                                     or re.fullmatch(r"kioku_dialog_search/[a-z_]+\.py", name)):
                raise ValueError("Unexpected package entry")
            files[name] = archive.read(item)
            if name.endswith(".py"):
                compile(files[name], name, "exec")
    manifest = json.loads(files["manifest.json"])
    if (manifest["package"] != "kioku_dialog_search" or manifest["human_version"] != tag[1:]
            or not isinstance(json.loads(files["config.json"]), dict)
            or f'VERSION = "{tag[1:]}"'.encode() not in files["updater.py"]):
        raise ValueError("Incorrect package or version")
    required = {"__init__.py", "kioku_dialog_search/__init__.py", "kioku_dialog_search/hooks.py"}
    required.update(f"kioku_dialog_search/{module}.py" for module in
                    ("addons_dialog", "config_dialog", "filter_engine", "models_dialog",
                     "safety", "search_bar"))
    if (not required <= files.keys() or
            f'__version__ = "{tag[1:]}"'.encode() not in files["kioku_dialog_search/__init__.py"]):
        raise ValueError("Incomplete package")
    return files


class RecoveryError(RuntimeError):
    pass


def install(files):
    # Stage on the same volume. Keep meta.json, user data and unrelated files in place.
    stage = Path(tempfile.mkdtemp(dir=ROOT))
    changed = []
    keep = False
    try:
        for name, data in files.items():
            dest = ROOT / name
            if dest.is_symlink() or dest.parent.resolve() != dest.parent:
                raise ValueError("Unsafe installation path")
            new = stage / "new" / name
            new.parent.mkdir(parents=True, exist_ok=True)
            new.write_bytes(data)
            if dest.exists():
                backup = stage / "old" / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup)
        try:
            for name in sorted(files, key=lambda n: n in ("updater.py", "manifest.json")):
                os.replace(stage / "new" / name, ROOT / name)
                changed.append(name)
        except Exception:
            for name in reversed(changed):
                backup = stage / "old" / name
                try:
                    if backup.exists():
                        os.replace(backup, ROOT / name)
                    else:
                        (ROOT / name).unlink()
                except OSError:
                    keep = True
                    LOG.exception("Rollback failed. Backup retained at %s", stage)
            if keep:
                raise RecoveryError(f"Backup retained at {stage}")
            raise
    finally:
        if not keep:
            shutil.rmtree(stage, ignore_errors=True)


def check(channel, manual):
    tag = candidate(channel)
    if not tag:
        return "No newer release found."
    url = f"https://github.com/{REPO}/releases/download/{tag}/{ASSET}"
    checksum = fetch(url + ".sha256", 256).decode("ascii").split()
    data = fetch(url)
    if checksum != [hashlib.sha256(data).hexdigest(), ASSET]:
        raise ValueError("Checksum mismatch")
    install(unpack(data, tag))
    return f"Installed {tag}. Restart to use the update."


def register():
    from aqt import gui_hooks, mw

    busy = False
    installed = None
    startup_checked = False
    addon_module = (__package__ or __name__).split(".")[0]

    def start(manual=False, channel=None):
        nonlocal busy
        from aqt.utils import tooltip

        if busy or installed:
            if manual:
                tooltip(installed or "Already checking for updates.")
            return
        config = mw.addonManager.getConfig(addon_module) or {}
        if not manual and not config.get("auto_update", True):
            return
        selected = (
            normalize_channel(channel)
            if channel is not None
            else normalize_channel(config.get("update_channel", "stable"))
        )

        def done(future):
            nonlocal busy, installed
            busy = False
            try:
                message = future.result()
            except RecoveryError:
                LOG.exception("Incomplete update rollback")
                tooltip("Update recovery failed. Reinstall Kioku Dialog Search from GitHub.")
                return
            except (URLError, TimeoutError, ConnectionError):
                if manual:
                    tooltip("Could not reach GitHub Releases.")
                return
            except Exception:
                LOG.exception("Could not check or install the update")
                if manual:
                    tooltip("Could not check or install the update.")
                return
            if message and message.startswith("Installed"):
                installed = message
            if message and (manual or installed):
                tooltip(message)

        busy = True
        try:
            mw.taskman.run_in_background(lambda: check(selected, manual), done)
        except Exception:
            busy = False
            raise

    def startup(*_):
        nonlocal startup_checked
        if startup_checked:
            return
        startup_checked = True
        try:
            start()
        except Exception:
            LOG.exception("Could not start update check")

    def open_config():
        try:
            try:
                from .kioku_dialog_search.config_dialog import open_config_action
            except ImportError:
                from kioku_dialog_search.config_dialog import open_config_action
            return open_config_action(
                addon_module,
                on_check_updates=lambda channel=None: start(True, channel=channel),
            )
        except Exception:
            LOG.exception("Could not open config dialog")
            return False

    gui_hooks.profile_did_open.append(startup)
    action = mw.form.menuTools.addAction("Check for Updates (Kioku Dialog Search)")
    action.triggered.connect(lambda *_: start(True))
    try:
        mw.addonManager.setConfigAction(addon_module, open_config)
    except Exception:
        LOG.exception("Could not register config action")
