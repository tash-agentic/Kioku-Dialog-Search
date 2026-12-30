"""Exercise Anki integration without importing Anki or Qt."""

import logging
import sys
import types
from types import SimpleNamespace

import pytest

from kioku_dialog_search import addons_dialog, hooks, models_dialog
from kioku_dialog_search.addons_dialog import (
    WRAPPERS,
    AddonRedrawSignalBlock,
    apply_filter,
    on_will_show,
    release_redraw_signals,
)
from kioku_dialog_search.filter_engine import StatusFilter
from kioku_dialog_search.safety import (
    fail_open,
    fail_open_filter,
    rollback,
    wrap_method_fail_open,
)


def _broken(*args, **kwargs):
    raise RuntimeError("extension failed")


def test_fail_open_boundaries_and_best_effort_cleanup(caplog):
    buttons = [("Localized", object())]
    cleaned = []
    with caplog.at_level(logging.ERROR, logger="kioku_dialog_search"):
        assert fail_open(_broken)() is None
        assert fail_open_filter(_broken)(buttons, object()) is buttons
        rollback(lambda: cleaned.append(1), _broken, lambda: cleaned.append(2))
    assert cleaned == [1, 2]
    assert len([r for r in caplog.records if r.name == "kioku_dialog_search"]) == 3


def test_wrapper_extension_failures_do_not_retry_or_skip_native():
    calls = []
    result = object()

    def native(dialog, row, *, flag):
        calls.append((dialog, row, flag))
        return result

    wrapped = wrap_method_fail_open(
        native, guard=_broken, before=_broken, after=_broken
    )
    dialog = object()
    assert wrapped(dialog, 4, flag=True) is result
    assert calls == [(dialog, 4, True)]


def test_wrapper_native_exception_escapes_unchanged(caplog):
    error = LookupError("native")
    calls = []

    def native(dialog):
        calls.append(dialog)
        raise error

    dialog = object()
    with pytest.raises(LookupError) as raised:
        wrap_method_fail_open(native, after=_broken)(dialog)
    assert raised.value is error
    assert calls == [dialog]
    assert not caplog.records


def test_wrapper_guard_and_context():
    calls = []
    result = object()

    def native(dialog):
        calls.append("native")
        return result

    def after(dialog, value, context):
        calls.append(context)
        return value

    wrapped = wrap_method_fail_open(
        native, guard=bool, before=lambda dialog: "captured", after=after
    )
    assert wrapped(False) is None
    assert not calls
    assert wrapped(True) is result
    assert calls == ["native", "captured"]


def _fake_anki(monkeypatch):
    def native(self):
        return None

    addons = type("AddonsDialog", (), dict.fromkeys(addons_dialog.WRAPPERS, native))
    models = type("Models", (), dict.fromkeys(models_dialog.WRAPPERS, native))
    gui = SimpleNamespace(addons_dialog_will_show=[], models_did_init_buttons=[])
    monkeypatch.setitem(sys.modules, "aqt", SimpleNamespace(gui_hooks=gui))
    monkeypatch.setitem(sys.modules, "aqt.addons", SimpleNamespace(AddonsDialog=addons))
    monkeypatch.setitem(sys.modules, "aqt.models", SimpleNamespace(Models=models))
    return gui, addons, models, native


def test_register_hooks_wraps_each_class_once(monkeypatch):
    gui, addons, models, native = _fake_anki(monkeypatch)
    hooks.register_hooks()
    methods = {
        addons: (
            "redrawAddons",
            "_onAddonSelectionChanged",
            "_onAddonItemSelected",
            "selectedAddons",
            "selected_addon_meta",
            "onToggleEnabled",
        ),
        models: (
            "setupModels",
            "updateModelsList",
            "maybe_select_provided_notetype",
            "onRename",
            "onDelete",
            "onFields",
            "onCards",
            "onAdvanced",
        ),
    }
    installed = {
        (cls, name): getattr(cls, name)
        for cls, names in methods.items()
        for name in names
    }
    hooks.register_hooks()
    for (cls, name), method in installed.items():
        assert method is not native
        assert getattr(cls, name) is method
    assert gui.addons_dialog_will_show == [addons_dialog.on_will_show]
    assert gui.models_did_init_buttons == [models_dialog.on_init_buttons]


def test_failed_hook_install_rolls_back_and_can_retry(monkeypatch, caplog):
    gui, addons, models, native = _fake_anki(monkeypatch)
    gui.addons_dialog_will_show = SimpleNamespace(append=_broken)
    hooks.register_hooks()
    assert "extension failed" in caplog.text
    assert all(getattr(addons, name) is native for name in addons_dialog.WRAPPERS)
    assert models.setupModels is not native
    gui.addons_dialog_will_show = []
    hooks.register_hooks()
    assert addons.redrawAddons is not native
    assert gui.addons_dialog_will_show == [addons_dialog.on_will_show]
    assert gui.models_did_init_buttons == [models_dialog.on_init_buttons]


class AddonFakeMeta:
    def __init__(self, dir_name, name=None, enabled=True, page=None, compatible=True):
        self.dir_name = dir_name
        self.provided_name = name
        self.enabled = enabled
        self._page = (
            page if page is not None else ("https://example.invalid/" + dir_name)
        )
        self._compatible = compatible

    def human_name(self):
        return self.provided_name or self.dir_name

    def page(self):
        return self._page

    def compatible(self):
        return self._compatible


class AddonFakeItem:
    def __init__(self, text):
        self._text = text
        self._hidden = False
        self._selected = False

    def isHidden(self):
        return self._hidden

    def setHidden(self, hidden):
        self._hidden = bool(hidden)

    def isSelected(self):
        return self._selected

    def setSelected(self, selected):
        self._selected = bool(selected)

    def text(self):
        return self._text


class AddonFakeIndex:
    def __init__(self, row):
        self._row = row

    def row(self):
        return self._row


class AddonFakeModel:
    def __init__(self, widget):
        self._widget = widget

    def index(self, row, column):
        return AddonFakeIndex(row)


class AddonFakeSelectionModel:
    SelectionFlag = SimpleNamespace(NoUpdate=object())

    def __init__(self, widget):
        self._widget = widget
        self._blocked = False

    def blockSignals(self, blocked):
        previous = self._blocked
        self._blocked = bool(blocked)
        return previous

    def signalsBlocked(self):
        return self._blocked

    def selectedIndexes(self):
        return self._widget.selectedIndexes(include_hidden=True)

    def setCurrentIndex(self, index, flag):
        assert flag is self.SelectionFlag.NoUpdate
        row = -1 if index is None else index.row()
        self._widget._current = row
        # NoUpdate: keep the current multi-selection intact.


class AddonFakeButton:
    def __init__(self, enabled=True):
        self._enabled = bool(enabled)

    def setEnabled(self, enabled):
        self._enabled = bool(enabled)

    def isEnabled(self):
        return self._enabled


class AddonFakeList:
    def __init__(self):
        self._items = []
        self._current = -1
        self._blocked = False
        self._model = AddonFakeModel(self)
        self._selection = AddonFakeSelectionModel(self)
        self.include_hidden_in_selected_indexes = False
        self.reset_calls = 0

    def blockSignals(self, blocked):
        previous = self._blocked
        self._blocked = bool(blocked)
        return previous

    def signalsBlocked(self):
        return self._blocked

    def count(self):
        return len(self._items)

    def item(self, row):
        if row < 0 or row >= len(self._items):
            return None
        return self._items[row]

    def addItem(self, item):
        self._items.append(item)

    def clear(self):
        self._items = []
        self._current = -1

    def reset(self):
        self.reset_calls += 1

    def currentRow(self):
        return self._current

    def setCurrentRow(self, row):
        self._current = row
        if row < 0:
            return
        for index, item in enumerate(self._items):
            item.setSelected(index == row)

    def clearSelection(self):
        for item in self._items:
            item.setSelected(False)

    def selectedIndexes(self, include_hidden=None):
        include = (
            self.include_hidden_in_selected_indexes
            if include_hidden is None
            else include_hidden
        )
        indexes = []
        for row, item in enumerate(self._items):
            if not item.isSelected():
                continue
            if item.isHidden() and not include:
                continue
            indexes.append(AddonFakeIndex(row))
        return indexes

    def selectionModel(self):
        return self._selection

    def model(self):
        return self._model

    def select_all_including_hidden(self):
        for item in self._items:
            item.setSelected(True)
        if self._items:
            self._current = 0


class AddonFakeForm:
    def __init__(self):
        self.addonList = AddonFakeList()
        self.verticalLayout_2 = object()
        self.toggleEnabled = AddonFakeButton(True)
        self.viewFiles = AddonFakeButton(True)
        self.viewPage = AddonFakeButton(False)
        self.config = AddonFakeButton(False)
        self.delete_2 = AddonFakeButton(True)


class AddonFakeMgr:
    def __init__(self, addons):
        self.addons = list(addons)
        self.configs = {}
        self.actions = {}
        self.toggled = []
        self.opened = []
        self.fail_next_meta = False

    def all_addon_meta(self):
        if self.fail_next_meta:
            self.fail_next_meta = False
            raise RuntimeError("native redraw failed")
        return list(self.addons)

    def toggleEnabled(self, module):
        self.toggled.append(module)
        for addon in self.addons:
            if addon.dir_name == module:
                addon.enabled = not addon.enabled

    def getConfig(self, module):
        return self.configs.get(module)

    def configAction(self, module):
        return self.actions.get(module)

    def addonsFolder(self, module=None):
        if module is None:
            return "ADDONS_ROOT"
        return "ADDONS_ROOT/" + module

    def remove(self, module):
        self.addons = [addon for addon in self.addons if addon.dir_name != module]


class AddonFakeBar:
    def __init__(self, query="", status=StatusFilter.ALL):
        self.query = query
        self.status = status
        self.counts = []
        self.parent = "dialog"

    def set_count(self, visible, total):
        self.counts.append((visible, total))

    def setParent(self, parent):
        self.parent = parent

    def deleteLater(self):
        self.parent = None

    def hide(self):
        self.hidden = True


class AddonNativeDialog:
    """Duck-typed stand-in for aqt.addons.AddonsDialog native methods."""

    def __init__(self, mgr, build=True):
        self.mgr = mgr
        self.form = AddonFakeForm()
        self._require_restart = False
        self.selected_hooks = []
        self.redraw_calls = 0
        self.info_messages = []
        self.update_checks = 0
        self.opened_folders = []
        if build:
            self.redrawAddons()
            self._onAddonSelectionChanged()

    def should_grey(self, addon):
        return (not addon.enabled) or (not addon.compatible())

    def name_for_addon_list(self, addon):
        name = addon.human_name()
        if not addon.enabled:
            return name + " (disabled)"
        return name

    def redrawAddons(self):
        self.redraw_calls += 1
        addon_list = self.form.addonList
        self.addons = list(self.mgr.all_addon_meta())
        self.addons.sort(key=lambda addon: addon.human_name().lower())
        self.addons.sort(key=self.should_grey)
        selected = set(self.selectedAddons())
        addon_list.clear()
        for addon in self.addons:
            item = AddonFakeItem(self.name_for_addon_list(addon))
            addon_list.addItem(item)
            if addon.dir_name in selected:
                item.setSelected(True)
        addon_list.reset()

    def _onAddonSelectionChanged(self):
        self.form.viewFiles.setEnabled(False)
        self.form.viewPage.setEnabled(False)
        self.form.config.setEnabled(False)
        selected_count = len(self.selectedAddons())
        if selected_count == 0:
            self.form.viewFiles.setEnabled(True)
        elif selected_count == 1:
            addon = self.addons[self.form.addonList.currentRow()]
            self.form.viewFiles.setEnabled(True)
            self.form.viewPage.setEnabled(addon.page() is not None)
            self.form.config.setEnabled(
                bool(
                    self.mgr.getConfig(addon.dir_name)
                    or self.mgr.configAction(addon.dir_name)
                )
            )

    def _onAddonItemSelected(self, row_int):
        try:
            addon = self.addons[row_int]
        except IndexError:
            return
        self.selected_hooks.append(addon.dir_name)

    def selectedAddons(self):
        idxs = [index.row() for index in self.form.addonList.selectedIndexes()]
        return [self.addons[idx].dir_name for idx in idxs]

    def selected_addon_meta(self):
        idxs = [index.row() for index in self.form.addonList.selectedIndexes()]
        if len(idxs) != 1:
            self.info_messages.append("select-one")
            return None
        return self.addons[idxs[0]]

    def onToggleEnabled(self):
        for module in self.selectedAddons():
            self.mgr.toggleEnabled(module)
        self._require_restart = True
        self.redrawAddons()

    def onViewFiles(self):
        selected = self.selectedAddons()
        if not selected:
            self.opened_folders.append(self.mgr.addonsFolder())
            return
        if len(selected) != 1:
            self.info_messages.append("select-one")
            return
        self.opened_folders.append(self.mgr.addonsFolder(selected[0]))

    def check_for_updates(self):
        self.update_checks += 1
        self.redrawAddons()

    def onDelete(self):
        selected = self.selectedAddons()
        if not selected:
            return
        for module in selected:
            self.mgr.remove(module)
        self.form.addonList.clearSelection()
        self.redrawAddons()


def addon_wrap_class(base=AddonNativeDialog):
    wrapped = type("AddonWrappedDialog", (base,), {})
    for name, kwargs in WRAPPERS.items():
        original = getattr(base, name)
        setattr(wrapped, name, wrap_method_fail_open(original, **kwargs))
    return wrapped


AddonWrappedDialog = None


def addon_dialog(addons, query="", status=StatusFilter.ALL, wrap=True):
    global AddonWrappedDialog
    if AddonWrappedDialog is None:
        AddonWrappedDialog = addon_wrap_class()
    cls = AddonWrappedDialog if wrap else AddonNativeDialog
    dialog = cls(AddonFakeMgr(addons))
    dialog._kioku_search_bar = AddonFakeBar(query=query, status=status)
    apply_filter(dialog)
    return dialog


def addon_names(dialog):
    return [addon.dir_name for addon in dialog.addons]


def addon_visible_names(dialog):
    names = []
    for row, addon in enumerate(dialog.addons):
        item = dialog.form.addonList.item(row)
        if item is not None and not item.isHidden():
            names.append(addon.dir_name)
    return names


def addon_selected_names(dialog):
    names = []
    for row, addon in enumerate(dialog.addons):
        item = dialog.form.addonList.item(row)
        if item is not None and item.isSelected() and not item.isHidden():
            names.append(addon.dir_name)
    return names


def addon_row(dialog, dir_name):
    for row, addon in enumerate(dialog.addons):
        if addon.dir_name == dir_name:
            return row
    raise AssertionError("missing add-on " + dir_name)


def addon_select(dialog, *dir_names, current=None):
    dialog.form.addonList.clearSelection()
    for dir_name in dir_names:
        row = addon_row(dialog, dir_name)
        dialog.form.addonList.item(row).setSelected(True)
    if current is None:
        current = dir_names[0] if dir_names else None
    if current is None:
        dialog.form.addonList.setCurrentRow(-1)
    else:
        dialog.form.addonList._current = addon_row(dialog, current)
    dialog._onAddonSelectionChanged()


def addon_install_search_stub(monkeypatch, insert_impl=None, bar_cls=None):
    module = types.ModuleType("kioku_dialog_search.search_bar")

    class AddonStubBar:
        def __init__(self, dialog, *, show_status, on_change):
            self.dialog = dialog
            self.show_status = show_status
            self.on_change = on_change
            self.query = ""
            self.status = StatusFilter.ALL
            self.counts = []
            self.focused = False

        def set_count(self, visible, total):
            self.counts.append((visible, total))

        def setFocus(self):
            self.focused = True

        def setParent(self, parent):
            self.parent = parent

        def deleteLater(self):
            self.deleted = True

        def hide(self):
            self.hidden = True

    def addon_default_insert(dialog, bar, list_widget, preferred_layout, anchor=None):
        dialog._inserted = {
            "bar": bar,
            "list": list_widget,
            "layout": preferred_layout,
            "anchor": anchor,
        }

    module.DialogSearchBar = bar_cls or AddonStubBar
    module.insert_bar = insert_impl or addon_default_insert
    monkeypatch.setitem(sys.modules, "kioku_dialog_search.search_bar", module)
    return module


def test_addon_wrappers_cover_spec_methods():
    assert set(WRAPPERS) == {
        "redrawAddons",
        "_onAddonSelectionChanged",
        "_onAddonItemSelected",
        "selectedAddons",
        "selected_addon_meta",
        "onToggleEnabled",
    }
    assert WRAPPERS["redrawAddons"]["cleanup"] is release_redraw_signals
    assert "before" in WRAPPERS["selectedAddons"]
    assert "before" in WRAPPERS["selected_addon_meta"]


def test_addon_hide_in_place_matches_name_and_id_and_status():
    addons = [
        AddonFakeMeta("alpha", "Alpha Tools", True),
        AddonFakeMeta("561945101", "Legacy Search", True),
        AddonFakeMeta("beta", "Beta Pack", False),
        AddonFakeMeta("gamma", "Gamma Kit", True),
    ]
    dialog = addon_dialog(addons, query="legacy 5619")
    assert addon_visible_names(dialog) == ["561945101"]
    assert dialog._kioku_search_bar.counts[-1] == (1, 4)
    assert addon_names(dialog) == [
        addon.dir_name
        for addon in sorted(
            addons, key=lambda item: (not item.enabled, item.human_name().lower())
        )
    ]
    dialog._kioku_search_bar.query = ""
    dialog._kioku_search_bar.status = StatusFilter.DISABLED
    apply_filter(dialog)
    assert addon_visible_names(dialog) == ["beta"]
    dialog._kioku_search_bar.status = StatusFilter.ENABLED
    dialog._kioku_search_bar.query = "kit"
    apply_filter(dialog)
    assert addon_visible_names(dialog) == ["gamma"]
    assert dialog._kioku_search_bar.counts[-1] == (1, 4)


def test_addon_zero_match_clears_selection_and_guards_toggle():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", True),
        ]
    )
    addon_select(dialog, "alpha")
    dialog._kioku_search_bar.query = "zzz-no-match"
    apply_filter(dialog)
    assert addon_visible_names(dialog) == []
    assert dialog._kioku_search_bar.counts[-1] == (0, 2)
    assert dialog.form.addonList.currentRow() == -1
    assert dialog.selectedAddons() == []
    assert dialog.form.toggleEnabled.isEnabled() is False
    assert dialog.form.config.isEnabled() is False
    assert dialog.form.viewPage.isEnabled() is False
    assert dialog.form.viewFiles.isEnabled() is True
    before_redraws = dialog.redraw_calls
    dialog.onToggleEnabled()
    assert dialog._require_restart is False
    assert dialog.redraw_calls == before_redraws
    dialog.onViewFiles()
    assert dialog.opened_folders == ["ADDONS_ROOT"]


def test_addon_selection_changed_reconciles_minus_one_before_native():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("omega", "Omega", True),
        ],
        query="alpha",
    )
    addon_select(dialog, "alpha")
    omega = addon_row(dialog, "omega")
    dialog.form.addonList.item(omega).setSelected(True)
    dialog.form.addonList._current = omega
    dialog.form.addonList.include_hidden_in_selected_indexes = True
    dialog._onAddonSelectionChanged()
    assert dialog.form.addonList.item(omega).isSelected() is False
    assert dialog.form.addonList.currentRow() == addon_row(dialog, "alpha")
    assert dialog.selectedAddons() == ["alpha"]
    assert dialog.form.config.isEnabled() is False
    dialog.mgr.configs["alpha"] = {"x": 1}
    dialog._onAddonSelectionChanged()
    assert dialog.form.config.isEnabled() is True


def test_addon_item_selected_rejects_hidden_and_minus_one():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", True),
        ],
        query="alpha",
    )
    dialog.selected_hooks[:] = []
    dialog._onAddonItemSelected(-1)
    dialog._onAddonItemSelected(addon_row(dialog, "beta"))
    dialog._onAddonItemSelected(99)
    assert dialog.selected_hooks == []
    dialog._onAddonItemSelected(addon_row(dialog, "alpha"))
    assert dialog.selected_hooks == ["alpha"]


def test_addon_ctrl_a_hidden_selection_does_not_resurrect():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", True),
            AddonFakeMeta("gamma", "Gamma", True),
        ],
        query="alpha",
    )
    dialog.form.addonList.select_all_including_hidden()
    dialog.form.addonList.include_hidden_in_selected_indexes = True
    dialog._onAddonSelectionChanged()
    assert addon_selected_names(dialog) == ["alpha"]
    for row in range(dialog.form.addonList.count()):
        item = dialog.form.addonList.item(row)
        if item.isHidden():
            assert item.isSelected() is False
    dialog._kioku_search_bar.query = ""
    apply_filter(dialog)
    assert addon_visible_names(dialog) == ["alpha", "beta", "gamma"]
    assert addon_selected_names(dialog) == ["alpha"]
    assert dialog.form.addonList.item(addon_row(dialog, "beta")).isSelected() is False
    assert dialog.form.addonList.item(addon_row(dialog, "gamma")).isSelected() is False


def test_addon_shift_click_hidden_row_is_stripped():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", False),
        ],
        status=StatusFilter.ENABLED,
    )
    addon_select(dialog, "alpha")
    hidden = addon_row(dialog, "beta")
    dialog.form.addonList.item(hidden).setSelected(True)
    dialog._onAddonSelectionChanged()
    assert dialog.form.addonList.item(hidden).isSelected() is False
    assert dialog.selectedAddons() == ["alpha"]


def test_addon_initial_redraw_before_addons_exist():
    wrapped = addon_wrap_class()

    class AddonInitDialog(wrapped):
        def __init__(self, mgr):
            self.mgr = mgr
            self.form = AddonFakeForm()
            self._require_restart = False
            self.selected_hooks = []
            self.redraw_calls = 0
            self.info_messages = []
            self.update_checks = 0
            self.opened_folders = []
            assert not hasattr(self, "addons")
            self.redrawAddons()

    dialog = AddonInitDialog(AddonFakeMgr([AddonFakeMeta("alpha", "Alpha", True)]))
    assert dialog.redraw_calls == 1
    assert [addon.dir_name for addon in dialog.addons] == ["alpha"]
    assert dialog.form.addonList.signalsBlocked() is False


def test_addon_redraw_preserves_filter_and_identity_after_toggle_reorder():
    dialog = addon_dialog(
        [
            AddonFakeMeta("zeta", "Zeta", True),
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("mu", "Mu", True),
        ]
    )
    addon_select(dialog, "alpha", "zeta", current="zeta")
    dialog._kioku_search_bar.query = "a"
    apply_filter(dialog)
    dialog.onToggleEnabled()
    assert dialog._kioku_search_bar.query == "a"
    assert dialog._require_restart is True
    visible = addon_visible_names(dialog)
    assert "alpha" in visible
    assert dialog.form.addonList.signalsBlocked() is False
    selected = set(addon_selected_names(dialog))
    assert selected == {"alpha", "zeta"}
    assert addon_names(dialog) == ["mu", "alpha", "zeta"]
    assert dialog.form.addonList.currentRow() == addon_row(dialog, "zeta")
    current = dialog.form.addonList.currentRow()
    if selected:
        assert current >= 0
        assert not dialog.form.addonList.item(current).isHidden()


def test_addon_redraw_survives_removed_final_row_without_native_deselect():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", True),
            AddonFakeMeta("omega", "Omega", True),
        ]
    )
    last = dialog.addons[-1].dir_name
    addon_select(dialog, last)
    dialog.mgr.remove(last)
    dialog.redrawAddons()
    assert last not in addon_names(dialog)
    assert dialog.form.addonList.signalsBlocked() is False
    assert dialog.selectedAddons() == []
    assert dialog.form.addonList.currentRow() == -1


def test_addon_unfiltered_toggle_keeps_vanilla_restart_and_redraw():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", True),
        ]
    )
    dialog.form.addonList.clearSelection()
    dialog.form.addonList.setCurrentRow(-1)
    dialog._onAddonSelectionChanged()
    assert dialog.form.toggleEnabled.isEnabled() is True
    before = dialog.redraw_calls
    dialog.onToggleEnabled()
    assert dialog._require_restart is True
    assert dialog.redraw_calls == before + 1


def test_addon_filtered_toggle_restores_native_button_when_cleared():
    dialog = addon_dialog(
        [AddonFakeMeta("alpha", "Alpha", True)],
        query="nope",
    )
    assert dialog.form.toggleEnabled.isEnabled() is False
    dialog._kioku_search_bar.query = ""
    apply_filter(dialog)
    assert dialog.form.toggleEnabled.isEnabled() is True
    addon_select(dialog, "alpha")
    dialog._kioku_search_bar.query = "alpha"
    apply_filter(dialog)
    assert dialog.form.toggleEnabled.isEnabled() is True


def test_addon_view_files_and_check_for_updates_parity():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha Tools", True),
            AddonFakeMeta("beta", "Beta Pack", True),
        ],
        query="alpha",
    )
    addon_select(dialog, "alpha")
    dialog.onViewFiles()
    assert dialog.opened_folders[-1] == "ADDONS_ROOT/alpha"
    dialog.form.addonList.clearSelection()
    dialog._onAddonSelectionChanged()
    dialog.onViewFiles()
    assert dialog.opened_folders[-1] == "ADDONS_ROOT"
    dialog.check_for_updates()
    assert dialog.update_checks == 1
    assert dialog._kioku_search_bar.query == "alpha"
    assert addon_visible_names(dialog) == ["alpha"]


def test_addon_selected_helpers_exclude_hidden_and_oob():
    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", True),
        ],
        query="alpha",
    )
    addon_select(dialog, "alpha")
    beta = addon_row(dialog, "beta")
    dialog.form.addonList.item(beta).setSelected(True)
    dialog.form.addonList.include_hidden_in_selected_indexes = True
    assert dialog.selectedAddons() == ["alpha"]
    assert dialog.form.addonList.item(beta).isSelected() is False
    meta = dialog.selected_addon_meta()
    assert meta is not None and meta.dir_name == "alpha"


def test_addon_invalid_selected_indexes_removed_before_native_lookup():
    native = AddonNativeDialog(
        AddonFakeMgr(
            [
                AddonFakeMeta("alpha", "Alpha", True),
                AddonFakeMeta("beta", "Beta", True),
                AddonFakeMeta("omega", "Omega", True),
            ]
        )
    )
    last = len(native.addons) - 1
    native.form.addonList.item(last).setSelected(True)
    native.form.addonList._current = last
    native.addons = native.addons[:-1]
    native_raised = False
    try:
        native.selectedAddons()
    except IndexError:
        native_raised = True
    assert native_raised is True

    dialog = addon_dialog(
        [
            AddonFakeMeta("alpha", "Alpha", True),
            AddonFakeMeta("beta", "Beta", True),
            AddonFakeMeta("omega", "Omega", True),
        ]
    )
    last_name = dialog.addons[-1].dir_name
    addon_select(dialog, last_name)
    stale_row = addon_row(dialog, last_name)
    dialog.form.addonList.item(stale_row).setSelected(True)
    dialog.form.addonList._current = stale_row
    dialog.addons = dialog.addons[:-1]
    assert dialog.form.addonList.item(stale_row).isSelected() is True
    assert dialog.selectedAddons() == []
    assert dialog.form.addonList.item(stale_row).isSelected() is False
    dialog.form.addonList.item(stale_row).setSelected(True)
    dialog.form.addonList._current = stale_row
    assert dialog.selected_addon_meta() is None
    assert dialog.form.addonList.item(stale_row).isSelected() is False
    assert dialog.info_messages[-1] == "select-one"


def test_addon_signal_block_releases_if_native_redraw_raises():
    dialog = addon_dialog([AddonFakeMeta("alpha", "Alpha", True)])
    addon_select(dialog, "alpha")
    dialog.mgr.fail_next_meta = True
    raised = False
    try:
        dialog.redrawAddons()
    except RuntimeError:
        raised = True
    assert raised is True
    assert dialog.form.addonList.signalsBlocked() is False
    assert dialog.form.addonList.selectionModel().signalsBlocked() is False
    assert dialog._kioku_redraw_block is None
    dialog._kioku_search_bar.query = "not found"
    apply_filter(dialog)
    assert dialog._kioku_search_bar.counts[-1] == (0, 1)
    dialog._onAddonSelectionChanged()
    assert dialog.form.addonList.signalsBlocked() is False


def test_addon_signal_block_context_manager_releases_on_error():
    dialog = addon_dialog([AddonFakeMeta("alpha", "Alpha", True)])
    raised = False
    try:
        with AddonRedrawSignalBlock(dialog):
            assert dialog.form.addonList.signalsBlocked() is True
            raise RuntimeError("boom")
    except RuntimeError:
        raised = True
    assert raised is True
    assert dialog.form.addonList.signalsBlocked() is False


def test_addon_will_show_injects_bar_without_focus_and_is_idempotent(monkeypatch):
    addon_install_search_stub(monkeypatch)
    wrapped = addon_wrap_class()
    dialog = wrapped(
        AddonFakeMgr(
            [
                AddonFakeMeta("alpha", "Alpha", True),
                AddonFakeMeta("beta", "Beta", False),
            ]
        )
    )
    on_will_show(dialog)
    bar = dialog._kioku_search_bar
    assert bar is not None
    assert bar.show_status is True
    assert getattr(bar, "focused", False) is False
    assert dialog._inserted["list"] is dialog.form.addonList
    assert dialog._inserted["layout"] is dialog.form.verticalLayout_2
    assert bar.counts[-1] == (2, 2)
    first = bar
    on_will_show(dialog)
    assert dialog._kioku_search_bar is first
    bar.query = "beta"
    bar.status = StatusFilter.DISABLED
    bar.on_change()
    assert addon_visible_names(dialog) == ["beta"]


def test_addon_will_show_rolls_back_partial_injection(monkeypatch):
    def addon_failing_insert(dialog, bar, list_widget, preferred_layout, anchor=None):
        dialog.form.addonList.item(0).setHidden(True)
        dialog.form.toggleEnabled.setEnabled(False)
        raise RuntimeError("inject failed")

    addon_install_search_stub(monkeypatch, insert_impl=addon_failing_insert)
    wrapped = addon_wrap_class()
    dialog = wrapped(AddonFakeMgr([AddonFakeMeta("alpha", "Alpha", True)]))
    dialog.form.toggleEnabled.setEnabled(True)
    on_will_show(dialog)
    assert getattr(dialog, "_kioku_search_bar", None) is None
    assert dialog.form.addonList.item(0).isHidden() is False
    assert dialog.form.toggleEnabled.isEnabled() is True


def test_addon_native_redraw_invoked_once_per_wrapped_call():
    dialog = addon_dialog([AddonFakeMeta("alpha", "Alpha", True)])
    before = dialog.redraw_calls
    dialog.redrawAddons()
    assert dialog.redraw_calls == before + 1


def test_addon_release_redraw_signals_is_safe_when_idle():
    dialog = addon_dialog([AddonFakeMeta("alpha", "Alpha", True)])
    release_redraw_signals(dialog)
    assert dialog.form.addonList.signalsBlocked() is False


class ModelNoteType:
    def __init__(self, name, use_count=0, nid=1):
        self.name = name
        self.use_count = use_count
        self.id = nid


class ModelListItem:
    def __init__(self, text):
        self._text = text
        self._hidden = False

    def text(self):
        return self._text

    def setHidden(self, hidden):
        self._hidden = bool(hidden)

    def isHidden(self):
        return self._hidden


class ModelListWidget:
    def __init__(self, items=None, current=0):
        self._items = list(items or [])
        self._current = current if self._items else -1
        self._selected = set() if self._current < 0 else {self._current}

    def count(self):
        return len(self._items)

    def item(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def currentRow(self):
        return self._current

    def setCurrentRow(self, row):
        self._current = int(row)
        if self._current < 0:
            self._selected.clear()
        else:
            self._selected = {self._current}

    def clearSelection(self):
        self._selected.clear()

    def selectedRows(self):
        return sorted(self._selected)

    def rebuild(self, models, current=0):
        self._items = [
            ModelListItem(f"{model.name} [{model.use_count} notes]") for model in models
        ]
        if not self._items:
            self._current = -1
            self._selected.clear()
            return
        current = min(max(current, 0), len(self._items) - 1)
        self.setCurrentRow(current)


class ModelButton:
    def __init__(self, text, enabled=True):
        self._text = text
        self._enabled = enabled

    def text(self):
        return self._text

    def isEnabled(self):
        return self._enabled

    def setEnabled(self, enabled):
        self._enabled = bool(enabled)


class ModelButtonBox:
    def __init__(self, buttons):
        self._buttons = list(buttons)

    def buttons(self):
        return list(self._buttons)


class ModelSearchBar:
    def __init__(self, query=""):
        self.query = query
        self.counts = []

    def set_count(self, visible, total):
        self.counts.append((visible, total))


class ModelForm:
    def __init__(self, models_list, button_box):
        self.modelsList = models_list
        self.buttonBox = button_box
        self.verticalLayout_5 = object()
        self.gridLayout_2 = object()


class ModelDialog:
    def __init__(
        self,
        models,
        labels,
        query="",
        from_main=True,
        include_close=True,
        extra_buttons=None,
        current=0,
    ):
        self.fromMain = from_main
        self.models = list(models)
        items = [
            ModelListItem(f"{model.name} [{model.use_count} notes]")
            for model in self.models
        ]
        self.form = ModelForm(
            ModelListWidget(items, current=current if items else -1),
            ModelButtonBox([]),
        )
        self._kioku_search_bar = ModelSearchBar(query)
        self._labels = labels
        self._extra_buttons = list(extra_buttons or [])
        self._include_close = include_close
        self.native_calls = []
        self._install_buttons()

    def onAdd(self):
        self.native_calls.append("onAdd")

    def onRename(self):
        self.native_calls.append("onRename")
        row = self.form.modelsList.currentRow()
        return self.models[row].name

    def onDelete(self):
        self.native_calls.append("onDelete")
        row = self.form.modelsList.currentRow()
        return self.models[row].name

    def onFields(self):
        self.native_calls.append("onFields")
        row = self.form.modelsList.currentRow()
        return self.models[row].name

    def onCards(self):
        self.native_calls.append("onCards")
        row = self.form.modelsList.currentRow()
        return self.models[row].name

    def onAdvanced(self):
        self.native_calls.append("onAdvanced")
        row = self.form.modelsList.currentRow()
        return self.models[row].name

    def native_button_pairs(self):
        pairs = [
            (self._labels["add"], self.onAdd),
            (self._labels["rename"], self.onRename),
            (self._labels["delete"], self.onDelete),
        ]
        if self.fromMain:
            pairs.extend(
                [
                    (self._labels["fields"], self.onFields),
                    (self._labels["cards"], self.onCards),
                ]
            )
        pairs.append((self._labels["options"], self.onAdvanced))
        pairs.extend(self._extra_buttons)
        return pairs

    def _install_buttons(self):
        buttons = [ModelButton(label) for label, _func in self.native_button_pairs()]
        if self._include_close:
            buttons.append(ModelButton(self._labels.get("close", "Close")))
        buttons.append(ModelButton(self._labels.get("help", "Help")))
        self.form.buttonBox = ModelButtonBox(buttons)

    def button(self, label):
        for button in self.form.buttonBox.buttons():
            if button.text() == label:
                return button
        raise AssertionError(f"missing button {label!r}")

    def hidden_flags(self):
        widget = self.form.modelsList
        return [widget.item(i).isHidden() for i in range(widget.count())]


MODEL_EN_LABELS = {
    "add": "Add",
    "rename": "Rename",
    "delete": "Delete",
    "fields": "Fields",
    "cards": "Cards",
    "options": "Options",
    "close": "Close",
    "help": "Help",
}

MODEL_JA_LABELS = {
    "add": "追加",
    "rename": "名前変更",
    "delete": "削除",
    "fields": "フィールド",
    "cards": "カード",
    "options": "オプション",
    "close": "閉じる",
    "help": "ヘルプ",
}


def model_sample_types():
    return [
        ModelNoteType("Basic", 12, 1),
        ModelNoteType("Cloze", 4, 2),
        ModelNoteType("JP Mining Note", 8, 3),
        ModelNoteType("Image Occlusion", 1, 4),
    ]


def model_ready_dialog(**kwargs):
    models = kwargs.pop("models", None) or model_sample_types()
    labels = kwargs.pop("labels", None) or MODEL_EN_LABELS
    dialog = ModelDialog(models, labels, **kwargs)
    pairs = dialog.native_button_pairs()
    returned = models_dialog.on_init_buttons(pairs, dialog)
    assert returned is pairs
    models_dialog._resolve_buttons(dialog)
    return dialog


def model_apply(dialog):
    models_dialog.apply_filter(dialog)
    return dialog


def model_refresh_after(dialog, method_name):
    after = models_dialog.WRAPPERS[method_name]["after"]
    return after(dialog, None, None)


def test_model_module_imports_without_aqt_or_qt():
    assert "aqt" not in sys.modules
    assert "PyQt6" not in sys.modules
    assert "PyQt5" not in sys.modules
    assert hasattr(models_dialog, "on_init_buttons")
    assert hasattr(models_dialog, "WRAPPERS")


def test_model_wrappers_cover_exact_native_methods():
    assert set(models_dialog.WRAPPERS) == {
        "setupModels",
        "updateModelsList",
        "maybe_select_provided_notetype",
        "onRename",
        "onDelete",
        "onFields",
        "onCards",
        "onAdvanced",
    }
    for name in ("onRename", "onDelete", "onFields", "onCards", "onAdvanced"):
        assert "guard" in models_dialog.WRAPPERS[name]
    for name in ("setupModels", "updateModelsList", "maybe_select_provided_notetype"):
        assert "after" in models_dialog.WRAPPERS[name]


def test_model_hide_in_place_filters_against_name_not_list_suffix():
    dialog = model_ready_dialog(query="notes")
    original_models = list(dialog.models)
    model_apply(dialog)
    assert dialog.models == original_models
    assert dialog.form.modelsList.count() == 4
    assert dialog.hidden_flags() == [True, True, True, True]
    assert dialog.form.modelsList.currentRow() == -1
    dialog._kioku_search_bar.query = "jp mining"
    model_apply(dialog)
    assert dialog.hidden_flags() == [True, True, False, True]
    assert dialog.form.modelsList.item(2).text().startswith("JP Mining Note")
    assert dialog.form.modelsList.currentRow() == 2


def test_model_empty_and_whitespace_queries_show_every_row():
    dialog = model_ready_dialog(query="   ")
    model_apply(dialog)
    assert dialog.hidden_flags() == [False, False, False, False]
    assert dialog.form.modelsList.currentRow() == 0
    assert dialog._kioku_search_bar.counts[-1] == (4, 4)


def test_model_case_insensitive_multi_word_matching():
    dialog = model_ready_dialog(query="MINING jp")
    model_apply(dialog)
    assert dialog.hidden_flags() == [True, True, False, True]
    assert dialog._kioku_search_bar.counts[-1] == (1, 4)


def test_model_keeps_visible_current_row_and_snaps_when_hidden():
    dialog = model_ready_dialog(query="", current=2)
    model_apply(dialog)
    assert dialog.form.modelsList.currentRow() == 2
    dialog._kioku_search_bar.query = "basic"
    model_apply(dialog)
    assert dialog.hidden_flags()[2] is True
    assert dialog.form.modelsList.currentRow() == 0
    dialog._kioku_search_bar.query = ""
    model_apply(dialog)
    assert dialog.form.modelsList.currentRow() == 0


def test_model_zero_match_clears_selection_and_disables_native_actions():
    dialog = model_ready_dialog(query="zzzz-no-match")
    model_apply(dialog)
    assert dialog.hidden_flags() == [True, True, True, True]
    assert dialog.form.modelsList.currentRow() == -1
    assert dialog._kioku_search_bar.counts[-1] == (0, 4)
    for label in ("Rename", "Delete", "Fields", "Cards", "Options"):
        assert dialog.button(label).isEnabled() is False
    for label in ("Add", "Close", "Help"):
        assert dialog.button(label).isEnabled() is True


def test_model_zero_match_recovery_reenables_buttons():
    dialog = model_ready_dialog(query="zzzz-no-match")
    model_apply(dialog)
    dialog._kioku_search_bar.query = "cloze"
    model_apply(dialog)
    assert dialog.form.modelsList.currentRow() == 1
    for label in ("Rename", "Delete", "Fields", "Cards", "Options", "Add"):
        assert dialog.button(label).isEnabled() is True


def test_model_filter_persists_across_update_models_list():
    dialog = model_ready_dialog(query="cloze")
    model_apply(dialog)
    dialog.models = model_sample_types() + [ModelNoteType("Cloze Extra", 0, 5)]
    dialog.form.modelsList.rebuild(dialog.models, current=1)
    assert dialog.hidden_flags() == [False, False, False, False, False]
    model_refresh_after(dialog, "updateModelsList")
    assert dialog._kioku_search_bar.query == "cloze"
    assert dialog.hidden_flags() == [True, False, True, True, False]
    assert dialog.form.modelsList.currentRow() == 1
    assert dialog._kioku_search_bar.counts[-1] == (2, 5)


def test_model_filter_persists_when_renamed_type_no_longer_matches():
    dialog = model_ready_dialog(query="cloze")
    model_apply(dialog)
    dialog.models[1] = ModelNoteType("Renamed Basic", 4, 2)
    dialog.form.modelsList.rebuild(dialog.models, current=1)
    dialog.form.modelsList.setCurrentRow(1)
    model_refresh_after(dialog, "maybe_select_provided_notetype")
    assert dialog._kioku_search_bar.query == "cloze"
    assert dialog.hidden_flags()[1] is True
    assert dialog.form.modelsList.currentRow() == -1
    assert dialog.button("Rename").isEnabled() is False


def test_model_maybe_select_hidden_provided_row_snaps_to_visible_match():
    dialog = model_ready_dialog(query="basic")
    model_apply(dialog)
    dialog.form.modelsList.setCurrentRow(2)
    model_refresh_after(dialog, "maybe_select_provided_notetype")
    assert dialog.hidden_flags()[2] is True
    assert dialog.form.modelsList.currentRow() == 0
    assert dialog.button("Fields").isEnabled() is True


def test_model_mnemonic_labels_still_resolve_native_buttons():
    labels = dict(MODEL_EN_LABELS)
    labels["rename"] = "&Rename"
    labels["delete"] = "&Delete"
    dialog = model_ready_dialog(labels=labels, query="zzzz")
    model_apply(dialog)
    assert dialog.button("&Rename").isEnabled() is False
    assert dialog.button("&Delete").isEnabled() is False
    assert dialog.button("Add").isEnabled() is True


def test_model_localization_safe_button_mapping():
    dialog = model_ready_dialog(labels=MODEL_JA_LABELS, query="zzzz")
    model_apply(dialog)
    for key in ("rename", "delete", "fields", "cards", "options"):
        assert dialog.button(MODEL_JA_LABELS[key]).isEnabled() is False
    for key in ("add", "close", "help"):
        assert dialog.button(MODEL_JA_LABELS[key]).isEnabled() is True


def test_model_duplicate_localized_label_leaves_ambiguous_buttons_enabled():
    def third_party():
        return "third-party"

    dialog = ModelDialog(
        model_sample_types(),
        MODEL_EN_LABELS,
        query="zzzz",
        extra_buttons=[("Rename", third_party)],
    )
    models_dialog.on_init_buttons(dialog.native_button_pairs(), dialog)
    models_dialog._resolve_buttons(dialog)
    model_apply(dialog)
    rename_buttons = [
        button
        for button in dialog.form.buttonBox.buttons()
        if button.text() == "Rename"
    ]
    assert len(rename_buttons) == 2
    assert all(button.isEnabled() for button in rename_buttons)
    assert dialog.button("Delete").isEnabled() is False
    dialog.form.modelsList.setCurrentRow(-1)
    guard = models_dialog.WRAPPERS["onRename"]["guard"]
    assert guard(dialog) is False


def test_model_from_main_false_tolerates_missing_fields_and_cards():
    dialog = model_ready_dialog(from_main=False, query="zzzz")
    model_apply(dialog)
    labels = [button.text() for button in dialog.form.buttonBox.buttons()]
    assert "Fields" not in labels
    assert "Cards" not in labels
    assert dialog.button("Rename").isEnabled() is False
    assert dialog.button("Delete").isEnabled() is False
    assert dialog.button("Options").isEnabled() is False
    assert dialog.button("Add").isEnabled() is True


def test_model_missing_close_button_macos():
    dialog = model_ready_dialog(include_close=False, query="zzzz")
    model_apply(dialog)
    labels = [button.text() for button in dialog.form.buttonBox.buttons()]
    assert "Close" not in labels
    assert dialog.button("Help").isEnabled() is True
    assert dialog.button("Add").isEnabled() is True
    assert dialog.button("Rename").isEnabled() is False


def test_model_preserves_third_party_buttons_on_zero_match():
    def third_party():
        return "ok"

    dialog = ModelDialog(
        model_sample_types(),
        MODEL_EN_LABELS,
        query="zzzz",
        extra_buttons=[("Export Types", third_party)],
    )
    models_dialog.on_init_buttons(dialog.native_button_pairs(), dialog)
    models_dialog._resolve_buttons(dialog)
    model_apply(dialog)
    assert dialog.button("Export Types").isEnabled() is True
    assert dialog.button("Rename").isEnabled() is False


def test_model_on_init_buttons_returns_original_input_unchanged():
    dialog = ModelDialog(model_sample_types(), MODEL_EN_LABELS)
    pairs = dialog.native_button_pairs()
    snapshot = list(pairs)
    returned = models_dialog.on_init_buttons(pairs, dialog)
    assert returned is pairs
    assert pairs == snapshot


def test_model_on_init_buttons_exception_fail_open():
    original = [("Rename", object())]
    returned = models_dialog.on_init_buttons(original, object())
    assert returned is original
    broken = [None]
    assert models_dialog.on_init_buttons(broken, object()) is broken


def test_model_guards_block_all_five_handlers_on_zero_match():
    dialog = model_ready_dialog(query="zzzz")
    model_apply(dialog)
    for name in ("onRename", "onDelete", "onFields", "onCards", "onAdvanced"):
        called = []

        def original(self, _name=name, calls=called):
            calls.append(_name)
            return getattr(ModelDialog, _name)(self)

        wrapped = wrap_method_fail_open(
            original, guard=models_dialog.WRAPPERS[name]["guard"]
        )
        assert wrapped(dialog) is None
        assert called == []
        assert dialog.native_calls == []


def test_model_guards_allow_visible_selection_and_preserve_return_value():
    dialog = model_ready_dialog(query="cloze")
    model_apply(dialog)
    wrapped = wrap_method_fail_open(
        ModelDialog.onRename, guard=models_dialog.WRAPPERS["onRename"]["guard"]
    )
    assert wrapped(dialog) == "Cloze"
    assert dialog.native_calls == ["onRename"]


def test_model_guard_rejects_hidden_negative_and_out_of_bounds_rows():
    dialog = model_ready_dialog(query="basic")
    model_apply(dialog)
    guard = models_dialog.WRAPPERS["onDelete"]["guard"]
    dialog.form.modelsList.setCurrentRow(1)
    assert dialog.form.modelsList.item(1).isHidden() is True
    assert guard(dialog) is False
    dialog.form.modelsList.setCurrentRow(-1)
    assert guard(dialog) is False
    dialog.form.modelsList.setCurrentRow(99)
    assert guard(dialog) is False
    dialog.form.modelsList.setCurrentRow(0)
    assert guard(dialog) is True


def test_model_after_hooks_return_native_result():
    dialog = model_ready_dialog(query="basic")
    sentinel = object()
    assert (
        models_dialog.WRAPPERS["setupModels"]["after"](dialog, sentinel, None)
        is sentinel
    )
    assert (
        models_dialog.WRAPPERS["updateModelsList"]["after"](dialog, sentinel, None)
        is sentinel
    )
    assert (
        models_dialog.WRAPPERS["maybe_select_provided_notetype"]["after"](
            dialog, sentinel, None
        )
        is sentinel
    )


def test_model_setup_after_is_idempotent_when_bar_already_installed():
    dialog = model_ready_dialog(query="image")
    bar = dialog._kioku_search_bar
    models_dialog.WRAPPERS["setupModels"]["after"](dialog, None, None)
    assert dialog._kioku_search_bar is bar
    assert dialog.hidden_flags() == [True, True, True, False]
    assert dialog.form.modelsList.currentRow() == 3


def test_model_does_not_mutate_models_sequence_identity():
    dialog = model_ready_dialog(query="cloze")
    models_ref = dialog.models
    model_apply(dialog)
    assert dialog.models is models_ref
    assert [model.name for model in dialog.models] == [
        "Basic",
        "Cloze",
        "JP Mining Note",
        "Image Occlusion",
    ]


def test_model_rollback_restores_visibility_and_buttons():
    dialog = model_ready_dialog(query="zzzz")
    model_apply(dialog)
    assert dialog.form.modelsList.currentRow() == -1
    models_dialog.rollback_models_ui(dialog, detach_bar=False)
    assert dialog.hidden_flags() == [False, False, False, False]
    assert dialog.button("Rename").isEnabled() is True
    assert dialog._kioku_search_bar is not None


def test_model_async_refresh_without_bar_leaves_native_list_alone():
    dialog = ModelDialog(model_sample_types(), MODEL_EN_LABELS, query="cloze")
    dialog._kioku_search_bar = None
    dialog.form.modelsList.setCurrentRow(0)
    result = model_refresh_after(dialog, "updateModelsList")
    assert result is None
    assert dialog.hidden_flags() == [False, False, False, False]
    assert dialog.form.modelsList.currentRow() == 0


def model_install_search_stub(monkeypatch, insert_impl=None):
    module = types.ModuleType("kioku_dialog_search.search_bar")

    class ModelStubBar:
        def __init__(self, dialog, *, show_status, on_change):
            self.dialog = dialog
            self.show_status = show_status
            self.on_change = on_change
            self.query = ""
            self.counts = []
            self.parent = dialog

        def set_count(self, visible, total):
            self.counts.append((visible, total))

        def setParent(self, parent):
            self.parent = parent

        def deleteLater(self):
            self.deleted = True

        def hide(self):
            self.hidden = True

    def model_default_insert(dialog, bar, list_widget, preferred_layout, anchor=None):
        dialog._model_inserted = {
            "bar": bar,
            "list": list_widget,
            "layout": preferred_layout,
            "anchor": anchor,
        }

    module.DialogSearchBar = ModelStubBar
    module.insert_bar = insert_impl or model_default_insert
    monkeypatch.setitem(sys.modules, "kioku_dialog_search.search_bar", module)
    return module


def test_model_setup_injects_bar_without_status_pills(monkeypatch):
    model_install_search_stub(monkeypatch)
    dialog = ModelDialog(model_sample_types(), MODEL_EN_LABELS, query="")
    dialog._kioku_search_bar = None
    models_dialog.on_init_buttons(dialog.native_button_pairs(), dialog)
    sentinel = object()
    assert (
        models_dialog.WRAPPERS["setupModels"]["after"](dialog, sentinel, None)
        is sentinel
    )
    bar = dialog._kioku_search_bar
    assert bar is not None
    assert bar.show_status is False
    inserted = dialog._model_inserted
    assert inserted["list"] is dialog.form.modelsList
    assert inserted["layout"] is dialog.form.verticalLayout_5
    assert inserted["anchor"] is dialog.form.gridLayout_2
    bar.query = "cloze"
    bar.on_change()
    assert dialog.hidden_flags() == [True, False, True, True]
    assert dialog.form.modelsList.currentRow() == 1
    assert bar.counts[-1] == (1, 4)


def test_model_setup_injection_failure_rolls_back_native_ui(monkeypatch):
    def model_failing_insert(dialog, bar, list_widget, preferred_layout, anchor=None):
        dialog.form.modelsList.item(0).setHidden(True)
        dialog.button("Rename").setEnabled(False)
        raise RuntimeError("insert failed")

    model_install_search_stub(monkeypatch, insert_impl=model_failing_insert)
    dialog = ModelDialog(model_sample_types(), MODEL_EN_LABELS)
    dialog._kioku_search_bar = None
    models_dialog.on_init_buttons(dialog.native_button_pairs(), dialog)
    models_dialog._resolve_buttons(dialog)
    try:
        models_dialog.WRAPPERS["setupModels"]["after"](dialog, None, None)
        raised = False
    except RuntimeError:
        raised = True
    assert raised is True
    assert dialog.hidden_flags() == [False, False, False, False]
    assert dialog.button("Rename").isEnabled() is True
    assert getattr(dialog, "_kioku_search_bar", None) is None


def test_model_one_shot_buttons_reach_anki_intact():
    dialog = model_ready_dialog()
    pairs = dialog.native_button_pairs()
    source = iter(pairs)
    assert models_dialog.on_init_buttons(source, dialog) is source
    assert list(source) == pairs


def test_no_argument_qt_slots_retain_real_argument_count():
    def native(self):
        return self

    slot = hooks._wrap(native, {})
    assert slot.__code__.co_argcount == 1
    dialog = object()
    assert slot(dialog) is dialog
