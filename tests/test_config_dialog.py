"""Unit tests for kioku_dialog_search.config_dialog without real Anki/Qt."""

from __future__ import annotations

import importlib
import subprocess
import sys
import types
from enum import IntFlag
from pathlib import Path

import pytest

from kioku_dialog_search.config_dialog import (
    CHANNEL_OPTIONS,
    DEFAULT_CONFIG,
    DIALOG_TITLE,
    STABLE_RECOMMENDATION,
    TAB_SPECS,
    UNKNOWN_VERSION,
    installed_version,
    normalize_channel,
    normalize_config,
    open_config_dialog,
    register_tab,
)

ROOT = Path(__file__).resolve().parents[1]
_QT_ROOTS = frozenset({"aqt", "PyQt6", "PyQt5", "PySide6", "PySide2"})


class _Signal:
    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit(self, *args):
        for slot in list(self._slots):
            slot(*args)


class FakeWidget:
    def __init__(self, parent=None):
        self._parent = parent
        self._children = []
        self._object_name = ""
        self._layout = None
        self._style = ""
        if isinstance(parent, FakeWidget):
            parent._children.append(self)

    def setObjectName(self, name):
        self._object_name = name

    def objectName(self):
        return self._object_name

    def setLayout(self, layout):
        self._layout = layout
        layout._parent = self

    def layout(self):
        return self._layout

    def setStyleSheet(self, style):
        self._style = style

    def setMinimumWidth(self, _width):
        return None

    def findChildren(self, cls):
        found = []
        for child in self._children:
            if isinstance(child, cls):
                found.append(child)
            found.extend(child.findChildren(cls))
        return found

    def findChild(self, cls, name=""):
        for child in self.findChildren(cls):
            if not name or child.objectName() == name:
                return child
        return None


class FakeLabel(FakeWidget):
    def __init__(self, text="", parent=None):
        if isinstance(text, FakeWidget) and parent is None:
            parent = text
            text = ""
        super().__init__(parent)
        self._text = text
        self._wrap = False

    def text(self):
        return self._text

    def setText(self, text):
        self._text = text

    def setWordWrap(self, wrap):
        self._wrap = bool(wrap)

    def wordWrap(self):
        return self._wrap


class FakeComboBox(FakeWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self._index = -1

    def addItem(self, text, userData=None):
        self._items.append((text, userData))
        if self._index < 0:
            self._index = 0

    def findData(self, data):
        for index, (_text, item_data) in enumerate(self._items):
            if item_data == data:
                return index
        return -1

    def setCurrentIndex(self, index):
        self._index = index

    def currentIndex(self):
        return self._index

    def currentData(self):
        if 0 <= self._index < len(self._items):
            return self._items[self._index][1]
        return None

    def currentText(self):
        if 0 <= self._index < len(self._items):
            return self._items[self._index][0]
        return ""

    def count(self):
        return len(self._items)

    def itemText(self, index):
        return self._items[index][0]

    def itemData(self, index):
        return self._items[index][1]


class FakeCheckBox(FakeWidget):
    def __init__(self, text="", parent=None):
        if isinstance(text, FakeWidget) and parent is None:
            parent = text
            text = ""
        super().__init__(parent)
        self._text = text
        self._checked = False

    def text(self):
        return self._text

    def setChecked(self, checked):
        self._checked = bool(checked)

    def isChecked(self):
        return self._checked


class FakePushButton(FakeWidget):
    def __init__(self, text="", parent=None):
        if isinstance(text, FakeWidget) and parent is None:
            parent = text
            text = ""
        super().__init__(parent)
        self._text = text
        self.clicked = _Signal()
        self._auto_default = True
        self._default = False

    def text(self):
        return self._text

    def setAutoDefault(self, value):
        self._auto_default = bool(value)

    def setDefault(self, value):
        self._default = bool(value)

    def click(self):
        self.clicked.emit(False)


class FakeTabWidget(FakeWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._tabs = []

    def addTab(self, widget, title):
        self._tabs.append((widget, title))
        if widget not in self._children:
            widget._parent = self
            self._children.append(widget)

    def count(self):
        return len(self._tabs)

    def tabText(self, index):
        return self._tabs[index][1]

    def widget(self, index):
        return self._tabs[index][0]


class FakeLayout:
    def __init__(self, parent=None):
        self._parent = parent
        self._items = []
        if isinstance(parent, FakeWidget):
            parent.setLayout(self)

    def addWidget(self, widget):
        self._items.append(widget)
        if isinstance(self._parent, FakeWidget) and widget not in self._parent._children:
            widget._parent = self._parent
            self._parent._children.append(widget)

    def addLayout(self, layout):
        self._items.append(layout)
        layout._parent = self._parent

    def addStretch(self, *_args):
        return None

    def setContentsMargins(self, *_args):
        return None


class FakeDialogButtonBox(FakeWidget):
    class StandardButton(IntFlag):
        Save = 0x00000800
        Cancel = 0x00400000
        Ok = 0x00000400

    def __init__(self, buttons=0, parent=None):
        if isinstance(buttons, FakeWidget) and parent is None:
            parent = buttons
            buttons = 0
        super().__init__(parent)
        self.accepted = _Signal()
        self.rejected = _Signal()
        self._buttons = {}
        if buttons & self.StandardButton.Save:
            self._add_standard("Save", self.accepted)
        if buttons & self.StandardButton.Ok:
            self._add_standard("OK", self.accepted)
        if buttons & self.StandardButton.Cancel:
            self._add_standard("Cancel", self.rejected)

    def _add_standard(self, text, signal):
        button = FakePushButton(text, self)
        button.clicked.connect(lambda *_args: signal.emit())
        self._buttons[text] = button

    def addButton(self, button, _role=None):
        if isinstance(button, FakePushButton):
            self._children.append(button)
            return button
        return None

    def button(self, standard):
        if standard == self.StandardButton.Save:
            return self._buttons.get("Save")
        if standard == self.StandardButton.Cancel:
            return self._buttons.get("Cancel")
        return None


class FakeDialog(FakeWidget):
    class DialogCode:
        Accepted = 1
        Rejected = 0

    Accepted = 1
    Rejected = 0
    exec_hook = None
    last_instance = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._title = ""
        self._result = self.Rejected

    def setWindowTitle(self, title):
        self._title = title

    def windowTitle(self):
        return self._title

    def accept(self):
        self._result = self.Accepted

    def reject(self):
        self._result = self.Rejected

    def exec(self):
        type(self).last_instance = self
        hook = type(self).exec_hook
        if hook is not None:
            hook(self)
        return self._result


def _install_fake_qt(monkeypatch, config, writes):
    qt = types.ModuleType("aqt.qt")
    qt.QWidget = FakeWidget
    qt.QLabel = FakeLabel
    qt.QComboBox = FakeComboBox
    qt.QCheckBox = FakeCheckBox
    qt.QPushButton = FakePushButton
    qt.QTabWidget = FakeTabWidget
    qt.QVBoxLayout = FakeLayout
    qt.QDialogButtonBox = FakeDialogButtonBox
    qt.QDialog = FakeDialog

    def get_config(_name):
        return None if config.get("_missing") else dict(config["value"])

    def write_config(name, value):
        writes.append((name, dict(value)))
        config["value"] = dict(value)

    mw = types.SimpleNamespace(
        addonManager=types.SimpleNamespace(getConfig=get_config, writeConfig=write_config)
    )
    aqt = types.ModuleType("aqt")
    aqt.mw = mw
    aqt.qt = qt
    utils = types.ModuleType("aqt.utils")
    utils.tooltip = lambda _msg: None
    aqt.utils = utils
    monkeypatch.setitem(sys.modules, "aqt", aqt)
    monkeypatch.setitem(sys.modules, "aqt.qt", qt)
    monkeypatch.setitem(sys.modules, "aqt.utils", utils)
    FakeDialog.exec_hook = None
    FakeDialog.last_instance = None
    return qt, mw


def _click(dialog, text):
    for button in dialog.findChildren(FakePushButton):
        if button.text() == text:
            button.click()
            return
    raise AssertionError(f"button {text!r} not found")


@pytest.fixture
def fake_anki(monkeypatch):
    state = {
        "value": {
            "auto_update": True,
            "update_channel": "stable",
            "kept": "yes",
        }
    }
    writes = []
    qt, mw = _install_fake_qt(monkeypatch, state, writes)
    yield types.SimpleNamespace(qt=qt, mw=mw, state=state, writes=writes)
    FakeDialog.exec_hook = None
    FakeDialog.last_instance = None


def test_config_dialog_imports_without_aqt_or_qt():
    script = """
import sys
for name in list(sys.modules):
    root = name.split(".", 1)[0]
    if root in {"aqt", "PyQt6", "PyQt5", "PySide6", "PySide2"}:
        del sys.modules[name]
import kioku_dialog_search.config_dialog as cd
banned = [
    name for name in sys.modules
    if name.split(".", 1)[0] in {"aqt", "PyQt6", "PyQt5", "PySide6", "PySide2"}
]
assert not banned, banned
assert cd.DEFAULT_CONFIG == {"auto_update": True, "update_channel": "stable"}
assert cd.CHANNEL_OPTIONS == (("stable", "Stable"), ("nightly", "Nightly"))
print("ok")
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout
    imported = importlib.import_module("kioku_dialog_search.config_dialog")
    leaked = [
        name
        for name in sys.modules
        if name.split(".", 1)[0] in _QT_ROOTS
    ]
    # The helper module itself must not pull Qt in; later tests may install fakes.
    assert imported.normalize_channel("stable") == "stable"
    assert not any(name == "PyQt6" or name.startswith("PyQt6.") for name in leaked)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "stable"),
        ("", "stable"),
        ("stable", "stable"),
        ("Stable", "stable"),
        ("  STABLE  ", "stable"),
        ("nightly", "nightly"),
        ("Nightly", "nightly"),
        ("  NIGHTLY ", "nightly"),
        ("dev", "nightly"),
        ("DEV", "nightly"),
        (" Dev ", "nightly"),
        ("beta", "stable"),
        (1, "stable"),
        (True, "stable"),
        (["nightly"], "stable"),
    ],
)
def test_normalize_channel(value, expected):
    assert normalize_channel(value) == expected


def test_normalize_config_defaults_and_preserves_unknown_keys():
    assert DEFAULT_CONFIG == {"auto_update": True, "update_channel": "stable"}
    assert CHANNEL_OPTIONS == (("stable", "Stable"), ("nightly", "Nightly"))
    assert normalize_config(None) == DEFAULT_CONFIG
    assert normalize_config("nope") == DEFAULT_CONFIG
    assert normalize_config({}) == DEFAULT_CONFIG

    raw = {
        "auto_update": False,
        "update_channel": "DEV",
        "custom_flag": 7,
        "nested": {"keep": True},
    }
    normalized = normalize_config(raw)
    assert normalized["auto_update"] is False
    assert normalized["update_channel"] == "nightly"
    assert normalized["custom_flag"] == 7
    assert normalized["nested"] == {"keep": True}
    assert raw["update_channel"] == "DEV"

    missing_auto = normalize_config({"update_channel": "nightly", "extra": "x"})
    assert missing_auto["auto_update"] is True
    assert missing_auto["update_channel"] == "nightly"
    assert missing_auto["extra"] == "x"

    invalid_channel = normalize_config({"update_channel": "weird", "auto_update": 0})
    assert invalid_channel["update_channel"] == "stable"
    assert invalid_channel["auto_update"] is False


def test_tab_specs_start_with_general_and_accept_new_tabs():
    assert TAB_SPECS
    first = TAB_SPECS[0]
    title = first["title"] if isinstance(first, dict) else first
    assert title == "General"
    original = list(TAB_SPECS)
    extra = {"id": "advanced", "title": "Advanced"}
    try:
        register_tab(extra)
        assert TAB_SPECS[-1]["title"] == "Advanced"
        assert TAB_SPECS[0]["title"] == "General"
    finally:
        TAB_SPECS[:] = original


def test_open_config_dialog_defaults_recommendation_and_cancel(fake_anki):
    seen = {}

    def hook(dialog):
        seen["title"] = dialog.windowTitle()
        tabs = dialog.findChild(FakeTabWidget, "kiokuConfigTabs")
        seen["tabs"] = [tabs.tabText(i) for i in range(tabs.count())]
        combo = dialog.findChild(FakeComboBox, "kiokuUpdateChannel")
        seen["channel"] = combo.currentData()
        seen["channel_text"] = combo.currentText()
        seen["items"] = [
            (combo.itemText(i), combo.itemData(i)) for i in range(combo.count())
        ]
        labels = [label.text() for label in dialog.findChildren(FakeLabel)]
        seen["recommendation"] = STABLE_RECOMMENDATION in labels
        seen["wrapped"] = dialog.findChild(
            FakeLabel, "kiokuStableRecommendation"
        ).wordWrap()
        version_label = dialog.findChild(FakeLabel, "kiokuInstalledVersion")
        seen["version_text"] = version_label.text() if version_label else None
        checkbox = dialog.findChild(FakeCheckBox, "kiokuAutoUpdate")
        seen["auto_update"] = checkbox.isChecked()
        seen["check_button"] = dialog.findChild(FakePushButton, "kiokuCheckUpdatesNow")
        _click(dialog, "Cancel")

    FakeDialog.exec_hook = hook
    assert open_config_dialog("kioku_dialog_search") is False
    assert fake_anki.writes == []
    assert seen["title"] == DIALOG_TITLE
    assert seen["tabs"] == ["General"]
    assert seen["channel"] == "stable"
    assert seen["channel_text"] == "Stable"
    assert seen["items"] == [("Stable", "stable"), ("Nightly", "nightly")]
    assert seen["recommendation"] is True
    assert seen["wrapped"] is True
    assert seen["auto_update"] is True
    assert seen["check_button"] is None
    assert seen["version_text"] == f"Installed version: {installed_version()}"


def test_open_config_dialog_save_writes_merged_config(fake_anki):
    fake_anki.state["value"] = {
        "auto_update": True,
        "update_channel": "dev",
        "kept": "yes",
        "another": 3,
    }

    def hook(dialog):
        combo = dialog.findChild(FakeComboBox, "kiokuUpdateChannel")
        assert combo.currentData() == "nightly"
        combo.setCurrentIndex(combo.findData("nightly"))
        checkbox = dialog.findChild(FakeCheckBox, "kiokuAutoUpdate")
        checkbox.setChecked(False)
        _click(dialog, "Save")

    FakeDialog.exec_hook = hook
    assert open_config_dialog("kioku_dialog_search") is True
    assert len(fake_anki.writes) == 1
    name, written = fake_anki.writes[0]
    assert name == "kioku_dialog_search"
    assert written["update_channel"] == "nightly"
    assert written["auto_update"] is False
    assert written["kept"] == "yes"
    assert written["another"] == 3
    assert "installed_version" not in written
    assert "human_version" not in written


def test_open_config_dialog_check_for_updates_button(fake_anki):
    calls = []

    def hook(dialog):
        button = dialog.findChild(FakePushButton, "kiokuCheckUpdatesNow")
        assert button is not None
        assert button.text() == "Check for Updates Now"
        button.click()
        _click(dialog, "Cancel")

    FakeDialog.exec_hook = hook
    assert (
        open_config_dialog(
            "kioku_dialog_search", on_check_updates=lambda: calls.append("checked")
        )
        is False
    )
    assert calls == ["checked"]
    assert fake_anki.writes == []


def test_open_config_dialog_adds_registered_tab(fake_anki):
    original = list(TAB_SPECS)

    def build_advanced(qt, parent, config, on_check_updates):
        page = qt.QWidget(parent)
        page.setObjectName("kiokuConfigAdvancedTab")

        def collect(merged):
            merged["advanced_seen"] = True

        return page, collect

    seen = {}
    try:
        register_tab({"id": "advanced", "title": "Advanced", "build": build_advanced})

        def hook(dialog):
            tabs = dialog.findChild(FakeTabWidget, "kiokuConfigTabs")
            seen["tabs"] = [tabs.tabText(i) for i in range(tabs.count())]
            _click(dialog, "Save")

        FakeDialog.exec_hook = hook
        assert open_config_dialog("kioku_dialog_search") is True
        assert seen["tabs"] == ["General", "Advanced"]
        assert fake_anki.writes[0][1]["advanced_seen"] is True
        assert fake_anki.writes[0][1]["kept"] == "yes"
    finally:
        TAB_SPECS[:] = original


def test_open_config_dialog_logs_errors_instead_of_raising(fake_anki, caplog, monkeypatch):
    def boom(_name):
        raise RuntimeError("config store unavailable")

    monkeypatch.setattr(fake_anki.mw.addonManager, "getConfig", boom)
    with caplog.at_level("ERROR", logger="kioku_dialog_search"):
        assert open_config_dialog("kioku_dialog_search") is False
    assert any(
        record.name == "kioku_dialog_search" and "config dialog" in record.message
        for record in caplog.records
    )


def test_open_config_dialog_missing_config_defaults_to_stable(fake_anki):
    fake_anki.state["_missing"] = True
    seen = {}

    def hook(dialog):
        combo = dialog.findChild(FakeComboBox, "kiokuUpdateChannel")
        seen["channel"] = combo.currentData()
        _click(dialog, "Save")

    FakeDialog.exec_hook = hook
    assert open_config_dialog("kioku_dialog_search") is True
    assert seen["channel"] == "stable"
    assert fake_anki.writes[0][1]["update_channel"] == "stable"
    assert fake_anki.writes[0][1]["auto_update"] is True


def test_check_for_updates_passes_unsaved_channel_both_directions(fake_anki):
    from kioku_dialog_search.config_dialog import open_config_action

    # Direction 1: saved nightly -> switch to stable -> check -> cancel
    fake_anki.state["value"] = {"update_channel": "nightly", "auto_update": True}
    checked = []

    def hook_to_stable(dialog):
        combo = dialog.findChild(FakeComboBox, "kiokuUpdateChannel")
        assert combo.currentData() == "nightly"
        combo.setCurrentIndex(combo.findData("stable"))
        dialog.findChild(FakePushButton, "kiokuCheckUpdatesNow").click()
        _click(dialog, "Cancel")

    FakeDialog.exec_hook = hook_to_stable
    assert (
        open_config_action(
            "kioku_dialog_search", on_check_updates=lambda ch: checked.append(ch)
        )
        is True
    )
    assert checked == ["stable"]
    assert fake_anki.writes == []

    # Direction 2: saved stable -> switch to nightly -> check -> cancel
    fake_anki.state["value"] = {"update_channel": "stable", "auto_update": True}
    checked.clear()

    def hook_to_nightly(dialog):
        combo = dialog.findChild(FakeComboBox, "kiokuUpdateChannel")
        assert combo.currentData() == "stable"
        combo.setCurrentIndex(combo.findData("nightly"))
        dialog.findChild(FakePushButton, "kiokuCheckUpdatesNow").click()
        _click(dialog, "Cancel")

    FakeDialog.exec_hook = hook_to_nightly
    assert (
        open_config_action(
            "kioku_dialog_search", on_check_updates=lambda ch: checked.append(ch)
        )
        is True
    )
    assert checked == ["nightly"]
    assert fake_anki.writes == []


def test_open_config_action_write_failure_notifies_and_signals_fallback(
    fake_anki, monkeypatch
):
    from types import SimpleNamespace
    from kioku_dialog_search.config_dialog import open_config_action

    tooltips = []
    monkeypatch.setitem(
        sys.modules, "aqt.utils", SimpleNamespace(tooltip=tooltips.append)
    )

    def fail_write(_name, _data):
        raise OSError("disk full")

    monkeypatch.setattr(fake_anki.mw.addonManager, "writeConfig", fail_write)
    FakeDialog.exec_hook = lambda dialog: _click(dialog, "Save")
    assert open_config_action("kioku_dialog_search") is False
    assert any("Could not save" in msg for msg in tooltips)


def test_open_config_action_logs_tooltip_failure_and_still_signals_fallback(
    fake_anki, monkeypatch, caplog
):
    from types import SimpleNamespace
    from kioku_dialog_search.config_dialog import open_config_action

    def broken_tooltip(_msg):
        raise RuntimeError("tooltip unavailable")

    def fail_write(_name, _data):
        raise OSError("disk full")

    monkeypatch.setitem(
        sys.modules, "aqt.utils", SimpleNamespace(tooltip=broken_tooltip)
    )
    monkeypatch.setattr(fake_anki.mw.addonManager, "writeConfig", fail_write)
    FakeDialog.exec_hook = lambda dialog: _click(dialog, "Save")
    with caplog.at_level("ERROR", logger="kioku_dialog_search"):
        assert open_config_action("kioku_dialog_search") is False
    assert any(
        "error notification" in record.message for record in caplog.records
    )


def test_installed_version_reads_package_then_manifest(monkeypatch, tmp_path):
    import kioku_dialog_search as package
    import kioku_dialog_search.config_dialog as config_dialog

    assert installed_version() == package.__version__

    monkeypatch.setattr(package, "__version__", "  1.1.0-nightly.6  ")
    assert installed_version() == "1.1.0-nightly.6"

    monkeypatch.setattr(package, "__version__", "   ")
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"human_version": "1.2.3-nightly.4"}', encoding="utf-8")
    monkeypatch.setattr(config_dialog, "_MANIFEST_PATH", manifest)
    assert installed_version() == "1.2.3-nightly.4"

    manifest.write_text("not-json", encoding="utf-8")
    assert installed_version() == UNKNOWN_VERSION

    manifest.write_text('{"human_version": ""}', encoding="utf-8")
    assert installed_version() == UNKNOWN_VERSION


def test_open_config_dialog_shows_nightly_installed_version(fake_anki, monkeypatch):
    import kioku_dialog_search as package

    monkeypatch.setattr(package, "__version__", "1.1.0-nightly.6")
    seen = {}

    def hook(dialog):
        label = dialog.findChild(FakeLabel, "kiokuInstalledVersion")
        seen["version_text"] = label.text() if label else None
        _click(dialog, "Save")

    FakeDialog.exec_hook = hook
    assert open_config_dialog("kioku_dialog_search") is True
    assert seen["version_text"] == "Installed version: 1.1.0-nightly.6"
    written = fake_anki.writes[0][1]
    assert "1.1.0-nightly.6" not in written.values()
    assert written["update_channel"] == "stable"
