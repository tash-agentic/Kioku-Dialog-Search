"""Anki loads this file as the entry point of the installed add-on."""

import logging

try:
    from . import updater
    updater.register()
except ModuleNotFoundError as exc:
    if exc.name != "aqt":
        logging.getLogger(__name__).exception("Missing updater dependency")
except Exception:
    logging.getLogger(__name__).exception('Updater unavailable')


try:
    import aqt as aqt

    from .kioku_dialog_search.hooks import register_hooks

    register_hooks()
except ModuleNotFoundError as exc:
    if exc.name != "aqt":
        logging.getLogger("kioku_dialog_search").exception("Missing add-on dependency")
except Exception:
    logging.getLogger("kioku_dialog_search").exception("Unable to load dialog search")
