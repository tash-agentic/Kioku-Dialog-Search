"""Anki add-on Config dialog. Pure helpers importable without aqt/Qt."""

from __future__ import annotations

import inspect
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger("kioku_dialog_search")

DEFAULT_CONFIG = {"auto_update": True, "update_channel": "stable"}
CHANNEL_OPTIONS = (("stable", "Stable"), ("nightly", "Nightly"))
STABLE_RECOMMENDATION = (
    "Recommended: Stay on the Stable update channel for regular use. "
    "Nightly includes the latest changes from every merged PR and may be less tested."
)

DIALOG_TITLE = "Kioku Dialog Search — Settings"
UNKNOWN_VERSION = "unknown"
_NIGHTLY_ALIASES = frozenset({"nightly", "dev"})
_MANIFEST_PATH = Path(__file__).resolve().parent.parent / "manifest.json"


def _clean_version(value) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return None


def installed_version() -> str:
    """Return the installed add-on release version shown in Config.

    Prefer the running package version, which the updater rewrites on install.
    Fall back to ``manifest.json`` when that value is missing. Anki's add-on
    list can still show the last manual-install version after a GitHub update.
    """
    try:
        from . import __version__ as package_version
    except ImportError:
        package_version = None
    cleaned = _clean_version(package_version)
    if cleaned:
        return cleaned

    try:
        payload = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        logger.exception("Could not read the installed add-on version")
        return UNKNOWN_VERSION
    if isinstance(payload, dict):
        cleaned = _clean_version(payload.get("human_version"))
        if cleaned:
            return cleaned
    return UNKNOWN_VERSION


def normalize_channel(value) -> str:
    """Map stored channel names onto the public stable/nightly pair."""
    if isinstance(value, str) and value.strip().lower() in _NIGHTLY_ALIASES:
        return "nightly"
    return "stable"


def normalize_config(raw) -> dict:
    """Return a config dict with normalized channel and auto-update values.

    Unknown keys from a dict ``raw`` are preserved. Non-dict input yields the
    defaults. ``auto_update`` defaults to True when the key is absent.
    """
    if isinstance(raw, dict):
        config = dict(raw)
        source = raw
    else:
        config = {}
        source = {}
    config["update_channel"] = normalize_channel(source.get("update_channel"))
    config["auto_update"] = bool(source.get("auto_update", True))
    return config


def _build_general_tab(qt, parent, config, on_check_updates):
    """Build the General settings page and a collector that writes UI values."""
    page = qt.QWidget(parent)
    page.setObjectName("kiokuConfigGeneralTab")
    layout = qt.QVBoxLayout(page)
    layout.setContentsMargins(12, 12, 12, 12)

    version_label = qt.QLabel(f"Installed version: {installed_version()}", page)
    version_label.setObjectName("kiokuInstalledVersion")
    layout.addWidget(version_label)

    channel_label = qt.QLabel("Update Channel", page)
    channel_label.setObjectName("kiokuUpdateChannelLabel")
    layout.addWidget(channel_label)

    combo = qt.QComboBox(page)
    combo.setObjectName("kiokuUpdateChannel")
    for value, label in CHANNEL_OPTIONS:
        combo.addItem(label, value)
    selected = combo.findData(config.get("update_channel", DEFAULT_CONFIG["update_channel"]))
    if selected < 0:
        selected = combo.findData(DEFAULT_CONFIG["update_channel"])
    combo.setCurrentIndex(selected if selected >= 0 else 0)
    layout.addWidget(combo)

    recommendation = qt.QLabel(STABLE_RECOMMENDATION, page)
    recommendation.setObjectName("kiokuStableRecommendation")
    recommendation.setWordWrap(True)
    recommendation.setStyleSheet("color: gray;")
    layout.addWidget(recommendation)

    auto_update = qt.QCheckBox("Automatic updates on startup", page)
    auto_update.setObjectName("kiokuAutoUpdate")
    auto_update.setChecked(bool(config.get("auto_update", True)))
    layout.addWidget(auto_update)

    if callable(on_check_updates):
        check_now = qt.QPushButton("Check for Updates Now", page)
        check_now.setObjectName("kiokuCheckUpdatesNow")
        check_now.setAutoDefault(False)
        check_now.setDefault(False)

        def _run_check(*_args):
            try:
                selected_channel = normalize_channel(combo.currentData())
                params = inspect.signature(on_check_updates).parameters
                accepts_arg = any(
                    p.kind in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                        inspect.Parameter.VAR_POSITIONAL,
                    )
                    for p in params.values()
                )
                if accepts_arg:
                    on_check_updates(selected_channel)
                else:
                    on_check_updates()
            except Exception:
                logger.exception("Check for updates from the config dialog failed")

        check_now.clicked.connect(_run_check)
        layout.addWidget(check_now)

    layout.addStretch(1)

    def collect(merged: dict) -> None:
        merged["update_channel"] = normalize_channel(combo.currentData())
        merged["auto_update"] = bool(auto_update.isChecked())

    return page, collect


# Extensible tab registry. Append a dict with ``title`` and optional ``build``
# to add a settings tab without rewriting the dialog shell.
# ``build(qt, parent, config, on_check_updates)`` returns ``(widget, collector)``.
# ``collector(merged_config)`` writes that tab's values into the config dict.
TAB_SPECS: list[dict[str, Any]] = [
    {
        "id": "general",
        "title": "General",
        "build": _build_general_tab,
    },
]


def register_tab(spec: dict[str, Any]) -> None:
    """Append a tab spec so future settings pages can register cleanly."""
    TAB_SPECS.append(spec)


def _tab_title(spec) -> str:
    if isinstance(spec, str):
        return spec
    if isinstance(spec, dict):
        title = spec.get("title") or spec.get("name")
        if title:
            return str(title)
    return "Tab"


def _tab_builder(spec) -> Callable | None:
    if isinstance(spec, dict):
        builder = spec.get("build")
        if callable(builder):
            return builder
    return None


def _populate_tabs(qt, tabs, parent, config, on_check_updates) -> list[Callable]:
    collectors: list[Callable] = []
    for spec in list(TAB_SPECS):
        builder = _tab_builder(spec)
        collector = None
        if builder is not None:
            built = builder(qt, parent, config, on_check_updates)
            if isinstance(built, tuple):
                page, collector = built
            else:
                page = built
        else:
            page = qt.QWidget(parent)
        tabs.addTab(page, _tab_title(spec))
        if callable(collector):
            collectors.append(collector)
    return collectors


def _dialog_accepted(qt, result) -> bool:
    accepted = getattr(getattr(qt.QDialog, "DialogCode", None), "Accepted", None)
    if accepted is None:
        accepted = getattr(qt.QDialog, "Accepted", 1)
    return result == accepted


def _notify_error(message: str) -> None:
    try:
        from aqt.utils import tooltip

        tooltip(message)
    except Exception:
        logger.exception("Could not display config dialog error notification")


def _show_config_dialog(addon_module: str, on_check_updates=None) -> str:
    """Internal runner returning 'saved', 'cancelled', or 'error'."""
    try:
        from aqt import mw
        import aqt.qt as qt

        raw = mw.addonManager.getConfig(addon_module)
        config = normalize_config(raw)

        dialog = qt.QDialog(mw)
        dialog.setWindowTitle(DIALOG_TITLE)

        root = qt.QVBoxLayout(dialog)
        tabs = qt.QTabWidget(dialog)
        tabs.setObjectName("kiokuConfigTabs")
        collectors = _populate_tabs(qt, tabs, dialog, config, on_check_updates)
        root.addWidget(tabs)

        buttons = qt.QDialogButtonBox(
            qt.QDialogButtonBox.StandardButton.Save
            | qt.QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.setObjectName("kiokuConfigButtons")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        root.addWidget(buttons)

        if not _dialog_accepted(qt, dialog.exec()):
            return "cancelled"

        merged = dict(config)
        for collector in collectors:
            collector(merged)
        merged["update_channel"] = normalize_channel(merged.get("update_channel"))
        merged["auto_update"] = bool(merged.get("auto_update", True))
        try:
            mw.addonManager.writeConfig(addon_module, merged)
        except Exception:
            logger.exception("Could not save the config dialog settings")
            _notify_error("Could not save Kioku Dialog Search settings.")
            return "error"
        return "saved"
    except Exception:
        logger.exception("Could not open or save the config dialog")
        _notify_error("Could not open Kioku Dialog Search settings.")
        return "error"


def open_config_dialog(addon_module: str, on_check_updates=None) -> bool:
    """Show the settings dialog. Returns True if the user saved, else False."""
    return _show_config_dialog(addon_module, on_check_updates=on_check_updates) == "saved"


def open_config_action(addon_module: str, on_check_updates=None) -> bool:
    """Anki setConfigAction callback: False triggers Anki's native JSON fallback."""
    return _show_config_dialog(addon_module, on_check_updates=on_check_updates) != "error"
