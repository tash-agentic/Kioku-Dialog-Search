# Architecture & Subsystem Invariants (`Kioku-Dialog-Search`)

Deep technical reference for `tash-agentic/Kioku-Dialog-Search`. Loaded on demand via `AGENTS.md`.

## 1. Repository Boundaries

The Anki archive contains the root entry point, manifest and internal Python package.
Anki supplies Qt. Keep Qt imports out of the matching engine and safety helpers, and
defer widget imports until a dialog needs them. Unit tests use Python stand-ins so
they also run outside an Anki installation.

## 2. Key File Map

| Path | Responsibility |
|---|---|
| `AGENTS.md` | Tier-1 operating rules, commands, and Routing Index (`<=150` lines) |
| `.agents/HANDOFF.md` | Tier-4 ephemeral session state and write-ahead `[?]` queue (`<=120` lines) |
| `tests/test_repo_invariants.py` | Tier-3 deterministic governance guardrails |
| `__init__.py`, `manifest.json` | Anki bootstrap and package metadata |
| `kioku_dialog_search/hooks.py` | Install class wrappers once before signal connections and register both dialog hooks |
| `kioku_dialog_search/filter_engine.py` | Case-folded tokens, predicates, status filters and counts |
| `kioku_dialog_search/safety.py` | Extension exception boundaries, native delegation and rollback |
| `kioku_dialog_search/search_bar.py` | Shared Qt controls, keyboard handling and layout insertion |
| `kioku_dialog_search/addons_dialog.py` | Add-on row identity, selection reconciliation and action guards |
| `kioku_dialog_search/models_dialog.py` | Note type refreshes, localized buttons and current-row guards |
| `tests/test_filter_engine.py`, `tests/test_safety_and_controllers.py` | Matching, registration, safety and native action regression tests |

## 3. Dialog invariants

- Hide rows in place. Anki indexes the backing sequences by widget row.
  Removing or reordering rows would redirect actions to the wrong item.
- Block intermediate selection signals while hiding, deselecting and changing
  the current row. Hidden rows can remain selected even when the view omits
  them from its selection report. Never pass a negative index to Anki.
- Capture visible selections by add-on folder before redraw. Clear the old
  selection before Anki replaces its data, then restore surviving visible
  folders and refresh native actions. Keep manager-wide actions independent
  of filters and preserve the empty-selection behavior of View Files.
- Observe native bound methods before note type buttons are created. Resolve
  only unique localized labels afterward. Leave ambiguous and third-party
  buttons alone. Guard each native handler at invocation, including double-click.
- Reapply the current filter after asynchronous note type selection and list
  refresh. Keep a visible current row or choose the first match. Zero matches
  require an empty selection and disabled native selection actions.
- Log extension failures to `kioku_dialog_search`. Keep filter inputs intact on
  failure and undo partial injection. Except for deliberate selection guards,
  call native methods once and preserve their results and exceptions.
