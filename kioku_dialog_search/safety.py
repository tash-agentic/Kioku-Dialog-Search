"""Fail-open wrappers that isolate add-on errors from native Anki dialogs."""

import logging
from functools import wraps

logger = logging.getLogger("kioku_dialog_search")


def fail_open(fn):
    """Log add-on errors and return None so native UI can continue."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            logger.exception(
                "fail-open suppressed error in %s", getattr(fn, "__name__", fn)
            )
            return None

    return wrapper


def fail_open_filter(fn):
    """Log add-on errors and return the original first argument unchanged."""

    @wraps(fn)
    def wrapper(first, *args, **kwargs):
        try:
            return fn(first, *args, **kwargs)
        except Exception:
            logger.exception(
                "fail-open filter restored original input in %s",
                getattr(fn, "__name__", fn),
            )
            return first

    return wrapper


def wrap_method_fail_open(
    original, *, before=None, after=None, guard=None, cleanup=None
):
    """Call native method once; isolate guard/before/after failures.

    Native exceptions propagate untouched. A false guard aborts with None.
    Optional cleanup(self) always runs after native+after, including native errors.
    """

    @wraps(original)
    def replacement(self, *args, **kwargs):
        if guard is not None:
            try:
                proceed = guard(self, *args, **kwargs)
            except Exception:
                logger.exception(
                    "guard failed open for %s", getattr(original, "__name__", original)
                )
                proceed = True
            if not proceed:
                return None

        context = None
        if before is not None:
            try:
                context = before(self, *args, **kwargs)
            except Exception:
                logger.exception(
                    "before-hook failed open for %s",
                    getattr(original, "__name__", original),
                )
                context = None

        try:
            result = original(self, *args, **kwargs)
            if after is None:
                return result
            try:
                return after(self, result, context, *args, **kwargs)
            except Exception:
                logger.exception(
                    "after-hook failed open for %s",
                    getattr(original, "__name__", original),
                )
                return result
        finally:
            if cleanup is not None:
                rollback(lambda: cleanup(self))

    return replacement


def rollback(*steps) -> None:
    """Run zero-arg cleanup steps in order, logging and continuing on error."""
    for step in steps:
        try:
            step()
        except Exception:
            logger.exception("rollback step failed")
