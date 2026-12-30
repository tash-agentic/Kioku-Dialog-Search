"""Install guards before Anki connects bound methods to Qt signals."""

from functools import wraps
from inspect import signature

from .safety import fail_open, rollback, wrap_method_fail_open


def _wrap(original, options):
    wrapped = wrap_method_fail_open(original, **options)
    if len(signature(original).parameters) != 1:
        return wrapped

    # PyQt uses the actual argument count, ignoring __wrapped__. A variadic
    # wrapper would forward clicked(bool) or itemDoubleClicked(item) to a
    # native slot that accepts only self.
    @wraps(original)
    def slot(self):
        return wrapped(self)

    return slot


def _install(dialog_type, wrappers, hook, callback):
    if getattr(dialog_type, "_kioku_search_installed", False):
        return

    # Resolve the entire API first. Never inject a bar without its row guards.
    originals = {name: getattr(dialog_type, name) for name in wrappers}
    undo = []
    try:
        for name, original in originals.items():
            wrapped = _wrap(original, wrappers[name])
            setattr(dialog_type, name, wrapped)
            undo.append(lambda n=name, fn=original: setattr(dialog_type, n, fn))
        hook.append(callback)
        undo.append(lambda: hook.remove(callback))
        dialog_type._kioku_search_installed = True
    except Exception:
        rollback(*reversed(undo))
        raise


@fail_open
def _register_addons():
    from aqt import gui_hooks
    from aqt.addons import AddonsDialog

    from . import addons_dialog

    _install(
        AddonsDialog,
        addons_dialog.WRAPPERS,
        gui_hooks.addons_dialog_will_show,
        addons_dialog.on_will_show,
    )


@fail_open
def _register_models():
    from aqt import gui_hooks
    from aqt.models import Models

    from . import models_dialog

    _install(
        Models,
        models_dialog.WRAPPERS,
        gui_hooks.models_did_init_buttons,
        models_dialog.on_init_buttons,
    )


@fail_open
def register_hooks():
    """Allow one dialog to remain available if the other API changes."""
    _register_addons()
    _register_models()
