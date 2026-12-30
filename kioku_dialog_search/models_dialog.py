"""Manage Note Types dialog search controller. Importable without aqt/Qt."""

from collections import Counter

from .filter_engine import matches_model, tokenize
from .safety import fail_open, fail_open_filter, rollback

_SELECTION_HANDLERS = ("onRename", "onDelete", "onFields", "onCards", "onAdvanced")


def _norm_label(label):
    return label.replace("&", "")


@fail_open_filter
def on_init_buttons(buttons, dialog, *args):
    """Observe native callbacks before Qt creates the localized buttons."""
    # Third-party hooks may supply a one-shot iterator. Never consume it.
    if iter(buttons) is buttons:
        return buttons
    handlers = [getattr(dialog, name, None) for name in _SELECTION_HANDLERS]
    dialog._kioku_model_labels = Counter(
        _norm_label(label)
        for label, callback in buttons
        if callback is not None and callback in handlers
    )
    return buttons


def _resolve_buttons(dialog):
    labels = getattr(dialog, "_kioku_model_labels", {})
    buttons = dialog.form.buttonBox.buttons()
    counts = Counter(_norm_label(button.text()) for button in buttons)
    # Only manage uniquely identified actions. A third-party label collision
    # is safe because the native callback itself is guarded.
    dialog._kioku_model_buttons = [
        (button, button.isEnabled())
        for button in buttons
        if counts[label := _norm_label(button.text())] == 1 and labels.get(label) == 1
    ]


def _unhide_all(dialog):
    widget = dialog.form.modelsList
    for row in range(widget.count()):
        widget.item(row).setHidden(False)
    if widget.count() and widget.currentRow() < 0:
        widget.setCurrentRow(0)


def rollback_models_ui(dialog, bar=None, detach_bar=True):
    """Restore native state even when one of the widgets failed."""
    steps = [lambda: _unhide_all(dialog)]
    for button, enabled in getattr(dialog, "_kioku_model_buttons", ()):
        steps.append(lambda b=button, state=enabled: b.setEnabled(state))
    if detach_bar:
        if bar is None:
            bar = getattr(dialog, "_kioku_search_bar", None)
        dialog._kioku_search_bar = None
        if bar is not None:
            steps.extend([bar.hide, lambda: bar.setParent(None), bar.deleteLater])
    rollback(*steps)


def _guard_visible_selection(self, *args, **kwargs):
    widget = self.form.modelsList
    row = widget.currentRow()
    return (
        0 <= row < len(self.models)
        and row < widget.count()
        and not widget.item(row).isHidden()
    )


def apply_filter(dialog):
    """Keep native indexes intact, including during asynchronous refreshes."""
    bar = getattr(dialog, "_kioku_search_bar", None)
    if bar is None:
        return
    widget = dialog.form.modelsList
    tokens = tokenize(bar.query)
    first, visible = -1, 0
    total = len(dialog.models)
    for row in range(widget.count()):
        matched = row < total and matches_model(dialog.models[row], tokens)
        widget.item(row).setHidden(not matched)
        if matched:
            visible += 1
            if first == -1:
                first = row
    if not visible:
        widget.clearSelection()
        widget.setCurrentRow(-1)
    elif not _guard_visible_selection(dialog):
        widget.setCurrentRow(first)
    for button, enabled in dialog._kioku_model_buttons:
        button.setEnabled(enabled and visible > 0)
    bar.set_count(visible, total)


@fail_open
def _on_bar_change(dialog):
    try:
        apply_filter(dialog)
    except Exception:
        rollback_models_ui(dialog)
        raise


def _after_setup(self, result, context, *args, **kwargs):
    if getattr(self, "_kioku_search_bar", None) is not None:
        _on_bar_change(self)
        return result
    from .search_bar import DialogSearchBar, insert_bar

    _resolve_buttons(self)
    bar = None
    try:
        bar = DialogSearchBar(
            self, show_status=False, on_change=lambda: _on_bar_change(self)
        )
        insert_bar(
            self,
            bar,
            self.form.modelsList,
            getattr(self.form, "verticalLayout_5", None),
            getattr(self.form, "gridLayout_2", None),
        )
        self._kioku_search_bar = bar
        apply_filter(self)
    except Exception:
        rollback_models_ui(self, bar)
        raise
    return result


def _after_refresh(self, result, context, *args, **kwargs):
    _on_bar_change(self)
    return result


WRAPPERS = {
    "setupModels": {"after": _after_setup},
    "updateModelsList": {"after": _after_refresh},
    "maybe_select_provided_notetype": {"after": _after_refresh},
    **{name: {"guard": _guard_visible_selection} for name in _SELECTION_HANDLERS},
}
