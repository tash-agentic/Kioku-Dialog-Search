"""Pure unit tests for kioku_dialog_search.filter_engine."""

from types import SimpleNamespace

from kioku_dialog_search.filter_engine import (
    StatusFilter,
    format_count,
    matches_addon,
    matches_model,
    tokenize,
)


class FakeAddon:
    def __init__(self, dir_name, provided_name, enabled):
        self.dir_name = dir_name
        self._provided_name = provided_name
        self.enabled = enabled

    def human_name(self):
        return self._provided_name or self.dir_name


def test_tokenize_empty_and_whitespace_queries():
    assert tokenize("") == ()
    assert tokenize("   ") == ()
    assert tokenize("\t\n") == ()
    assert tokenize(None) == ()  # type: ignore[arg-type]


def test_tokenize_splits_and_casefolds_multi_word_queries():
    assert tokenize("JP Mining") == ("jp", "mining")
    assert tokenize("  ALpha   001  ") == ("alpha", "001")
    assert tokenize("jp\tmining") == ("jp", "mining")


def test_matches_model_empty_query_matches_all():
    model = SimpleNamespace(name="Basic")
    assert matches_model(model, ())
    assert matches_model(model, tokenize("   "))


def test_matches_model_is_case_insensitive_multi_word_substring():
    model = SimpleNamespace(name="Basic (and reversed card)")
    assert matches_model(model, tokenize("bAsic reversed"))
    assert matches_model(model, tokenize("CARD"))
    assert not matches_model(model, tokenize("basic cloze"))


def test_matches_model_ignores_note_count_suffix_and_handles_zero_match():
    model = SimpleNamespace(name="Cloze")
    assert not matches_model(model, tokenize("notes"))
    assert not matches_model(model, tokenize("nothinghere"))
    assert matches_model(SimpleNamespace(name="Renamed type"), tokenize("renamed"))


def test_matches_addon_display_name_and_folder_id():
    addon = FakeAddon("1001", "Alpha Example", True)
    assert matches_addon(addon, tokenize("alpha"), StatusFilter.ALL)
    assert matches_addon(addon, tokenize("1001"), StatusFilter.ALL)
    assert matches_addon(addon, tokenize("ALpha 001"), StatusFilter.ALL)
    assert not matches_addon(addon, tokenize("bravo"), StatusFilter.ALL)


def test_matches_addon_each_token_may_hit_either_field():
    addon = FakeAddon("561945101", "Kioku Dialog Search", True)
    assert matches_addon(addon, tokenize("kioku 5619"), StatusFilter.ALL)
    assert matches_addon(addon, tokenize("DIALOG search"), StatusFilter.ALL)
    assert not matches_addon(addon, tokenize("kioku missing"), StatusFilter.ALL)


def test_matches_addon_status_pills_and_text_are_combined_with_and():
    enabled = FakeAddon("1001", "Alpha Example", True)
    disabled = FakeAddon("1004", "Echo Example", False)
    tokens = tokenize("example")

    assert matches_addon(enabled, tokens, StatusFilter.ALL)
    assert matches_addon(disabled, tokens, StatusFilter.ALL)
    assert matches_addon(enabled, tokens, StatusFilter.ENABLED)
    assert not matches_addon(disabled, tokens, StatusFilter.ENABLED)
    assert not matches_addon(enabled, tokens, StatusFilter.DISABLED)
    assert matches_addon(disabled, tokens, StatusFilter.DISABLED)
    assert not matches_addon(enabled, tokenize("bravo"), StatusFilter.ENABLED)


def test_matches_addon_empty_query_still_honors_status():
    enabled = FakeAddon("1001", "Alpha Example", True)
    disabled = FakeAddon("1004", "Echo Example", False)
    assert matches_addon(enabled, (), StatusFilter.ALL)
    assert matches_addon(disabled, tokenize("  "), StatusFilter.ALL)
    assert matches_addon(enabled, (), StatusFilter.ENABLED)
    assert not matches_addon(disabled, (), StatusFilter.ENABLED)
    assert matches_addon(disabled, (), StatusFilter.DISABLED)


def test_matches_addon_uses_dir_name_when_display_name_missing():
    addon = FakeAddon("plain_folder", None, True)
    assert addon.human_name() == "plain_folder"
    assert matches_addon(addon, tokenize("plain"), StatusFilter.ALL)


def test_format_count_and_zero_match_counter():
    assert format_count(4, 24) == "4 / 24"
    assert format_count(0, 24) == "0 / 24"
    assert format_count(24, 24) == "24 / 24"


def test_filter_engine_stays_pure_python():
    import sys

    import kioku_dialog_search.filter_engine as engine

    assert "aqt" not in sys.modules
    assert engine.StatusFilter.ALL is StatusFilter.ALL
