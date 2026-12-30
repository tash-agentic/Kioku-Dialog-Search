"""Add-ons dialog search controller. Importable without aqt/Qt."""

from contextlib import ExitStack
from functools import partial

from .filter_engine import StatusFilter, matches_addon, tokenize
from .safety import fail_open, rollback


class AddonRedrawSignalBlock(ExitStack):
    """Preserve previous signal states, including nested selection lookups."""

    def __init__(self, dialog):
        super().__init__()
        widget = dialog.form.addonList
        try:
            for obj in (widget, widget.selectionModel()):
                previous = obj.blockSignals(True)
                self.callback(rollback, partial(obj.blockSignals, previous))
        except Exception:
            self.close()
            raise


def release_redraw_signals(dialog):
    """Also called from the wrapper's finally block if Anki raises."""
    block = getattr(dialog, "_kioku_redraw_block", None)
    if block is not None:
        dialog._kioku_redraw_block = None
        block.close()


def _bar(dialog):
    return getattr(dialog, "_kioku_search_bar", None)


def _row_visible(dialog, row):
    if not 0 <= row < len(dialog.addons):
        return False
    item = dialog.form.addonList.item(row)
    return item is not None and not item.isHidden()


def _visible_selected_rows(dialog):
    widget = dialog.form.addonList
    return [
        i
        for i in range(min(widget.count(), len(dialog.addons)))
        if widget.item(i).isSelected() and not widget.item(i).isHidden()
    ]


def _filter_active(dialog):
    bar = _bar(dialog)
    return bar is not None and (bool(bar.query) or bar.status != StatusFilter.ALL)


def _strip_invalid_selection(dialog):
    # View.selectedIndexes() omits hidden items, which can still be selected.
    widget = dialog.form.addonList
    for row in range(widget.count()):
        item = widget.item(row)
        if item.isSelected() and (item.isHidden() or row >= len(dialog.addons)):
            item.setSelected(False)


def _before_sanitize_selection(self, *args, **kwargs):
    # Anki indexes self.addons inside its native selection helpers.
    with AddonRedrawSignalBlock(self):
        _strip_invalid_selection(self)


def _reconcile_current_row(dialog, preferred_dir=None):
    widget = dialog.form.addonList
    selected = _visible_selected_rows(dialog)
    current = widget.currentRow()
    target = current if current in selected else next(iter(selected), -1)
    if preferred_dir is not None:
        target = next(
            (i for i in selected if dialog.addons[i].dir_name == preferred_dir),
            target,
        )
    if current != target:
        selection = widget.selectionModel()
        selection.setCurrentIndex(
            widget.model().index(target, 0), selection.SelectionFlag.NoUpdate
        )


def _before_selection_changed(self, *args, **kwargs):
    with AddonRedrawSignalBlock(self):
        _strip_invalid_selection(self)
        _reconcile_current_row(self)


def _after_selection_changed(self, result, context, *args, **kwargs):
    if _bar(self) is not None:
        self.form.toggleEnabled.setEnabled(
            not _filter_active(self) or bool(_visible_selected_rows(self))
        )
    return result


def _refresh_native_state(dialog):
    dialog._onAddonSelectionChanged()
    current = dialog.form.addonList.currentRow()
    if _row_visible(dialog, current):
        dialog._onAddonItemSelected(current)


def _apply_visibility(dialog):
    bar = _bar(dialog)
    if bar is None:
        return
    tokens = tokenize(bar.query)
    visible = 0
    for row, addon in enumerate(dialog.addons):
        matched = matches_addon(addon, tokens, bar.status)
        dialog.form.addonList.item(row).setHidden(not matched)
        visible += matched
    bar.set_count(visible, len(dialog.addons))


def apply_filter(dialog):
    """Hide in place, then let Anki update actions from a coherent selection."""
    if getattr(dialog, "_kioku_redraw_block", None) is not None:
        return
    with AddonRedrawSignalBlock(dialog):
        _apply_visibility(dialog)
        _strip_invalid_selection(dialog)
        _reconcile_current_row(dialog)
    _refresh_native_state(dialog)


def _before_redraw(self, *args, **kwargs):
    if not hasattr(self, "addons"):
        return None
    widget = self.form.addonList
    selected = {self.addons[i].dir_name for i in _visible_selected_rows(self)}
    row = widget.currentRow()
    current = self.addons[row].dir_name if _row_visible(self, row) else None
    # Native redraw replaces self.addons before it reads the old selection.
    self._kioku_redraw_block = AddonRedrawSignalBlock(self)
    widget.clearSelection()
    widget.setCurrentRow(-1)
    return selected, current


def _after_redraw(self, result, context, *args, **kwargs):
    if context is None:
        return result
    selected, current = context
    _apply_visibility(self)
    for row, addon in enumerate(self.addons):
        item = self.form.addonList.item(row)
        item.setSelected(not item.isHidden() and addon.dir_name in selected)
    _reconcile_current_row(self, current)
    release_redraw_signals(self)
    _refresh_native_state(self)
    return result


def _guard_item_selected(self, row_int, *args, **kwargs):
    return _row_visible(self, row_int)


def _guard_toggle_enabled(self, *args, **kwargs):
    return not _filter_active(self) or bool(_visible_selected_rows(self))


def _unhide_all(dialog):
    widget = dialog.form.addonList
    for row in range(widget.count()):
        widget.item(row).setHidden(False)


def _rollback_injection(dialog, bar, button_states):
    steps = []
    if bar is not None:
        if hasattr(bar, "hide"):
            steps.append(bar.hide)
        if hasattr(bar, "setParent"):
            steps.append(lambda: bar.setParent(None))
        if hasattr(bar, "deleteLater"):
            steps.append(bar.deleteLater)
    steps.append(lambda: _unhide_all(dialog))
    for name, enabled in button_states.items():
        button = getattr(dialog.form, name, None)
        if button is not None and hasattr(button, "setEnabled"):
            steps.append(lambda b=button, e=enabled: b.setEnabled(e))
    steps.append(lambda: setattr(dialog, "_kioku_search_bar", None))
    rollback(*steps)


@fail_open
def _on_bar_change(dialog):
    apply_filter(dialog)


@fail_open
def on_will_show(dialog, *args):
    if _bar(dialog) is not None:
        apply_filter(dialog)
        return
    from .search_bar import DialogSearchBar, insert_bar

    button_states = {}
    for name in ("toggleEnabled", "viewFiles", "viewPage", "config"):
        button = getattr(dialog.form, name, None)
        if button is not None and hasattr(button, "isEnabled"):
            button_states[name] = bool(button.isEnabled())
    bar = None
    try:
        bar = DialogSearchBar(
            dialog,
            show_status=True,
            on_change=lambda: _on_bar_change(dialog),
        )
        insert_bar(
            dialog,
            bar,
            dialog.form.addonList,
            getattr(dialog.form, "verticalLayout_2", None),
        )
        dialog._kioku_search_bar = bar
        apply_filter(dialog)
    except Exception:
        _rollback_injection(dialog, bar, button_states)
        raise


WRAPPERS = {
    "redrawAddons": {
        "before": _before_redraw,
        "after": _after_redraw,
        "cleanup": release_redraw_signals,
    },
    "_onAddonSelectionChanged": {
        "before": _before_selection_changed,
        "after": _after_selection_changed,
    },
    "_onAddonItemSelected": {"guard": _guard_item_selected},
    "selectedAddons": {"before": _before_sanitize_selection},
    "selected_addon_meta": {"before": _before_sanitize_selection},
    "onToggleEnabled": {"guard": _guard_toggle_enabled},
}
