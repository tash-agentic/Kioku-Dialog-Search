"""Pure matching helpers for dialog search. No Qt or Anki imports."""

from enum import Enum


class StatusFilter(Enum):
    ALL = "ALL"
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"


def tokenize(query: str) -> tuple[str, ...]:
    """Split on whitespace and casefold; empty or blank queries yield no tokens."""
    if not query:
        return ()
    return tuple(part.casefold() for part in str(query).split() if part)


def _token_hits(token: str, fields: tuple[str, ...]) -> bool:
    needle = token.casefold()
    return any(needle in field for field in fields)


def matches_addon(addon, tokens, status) -> bool:
    """Match every token against display name or folder/ID, then apply status."""
    enabled = bool(getattr(addon, "enabled", False))
    if status == StatusFilter.ENABLED and not enabled:
        return False
    if status == StatusFilter.DISABLED and enabled:
        return False
    if not tokens:
        return True
    human = addon.human_name() if hasattr(addon, "human_name") else ""
    display_cf = str(human or "").casefold()
    dir_cf = str(getattr(addon, "dir_name", "") or "").casefold()
    fields = (display_cf, dir_cf)
    return all(_token_hits(token, fields) for token in tokens if token)


def matches_model(model, tokens) -> bool:
    """Match every token against the note-type name, ignoring list suffixes."""
    if not tokens:
        return True
    name_cf = str(getattr(model, "name", "") or "").casefold()
    return all(_token_hits(token, (name_cf,)) for token in tokens if token)


def format_count(visible, total) -> str:
    return f"{visible} / {total}"
