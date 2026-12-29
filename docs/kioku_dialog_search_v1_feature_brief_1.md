# Feature Brief: Kioku-Dialog-Search (v1)

* **Target Repository:** `tash-agentic/Kioku-Dialog-Search`

* **Sequence:** Brief 1 of 1 (greenfield v1 implementation)

* **Target Platforms:** Desktop Anki (Windows/macOS/Linux, Qt6/PyQt6) and Kioku on iOS (Anki 26.11+)

## Goal

Build a clean, from-scratch Anki add-on (**Kioku-Dialog-Search**) that adds a fast, touch-friendly, top-pinned search/filter bar to both **Tools → Add-ons** and **Tools → Manage Note Types**, working reliably on desktop Anki and Kioku (iOS) without the row-index bugs or iOS breakage of legacy add-on `561945101`.

## Expected Behavior & Edge Cases

### Shared Search Bar Behavior (Both Dialogs)

* **Top-pinned layout:** Place the search bar at the **top** of the dialog, directly above the list, so the iOS on-screen keyboard never covers or fights the input field.

* **Unfocused on open:** Do **not** auto-focus the search bar when either dialog opens, so the iPhone keyboard does not pop up automatically on every visit.

* **iPhone / Kioku keyboard ergonomics:** Tapping the search bar must open the keyboard cleanly and allow uninterrupted typing, editing, and list scrolling without focus-stealing, clipping, or layout jumps.

* **Clear (`×`) button:** Include a clear button inside (or immediately attached to) the search input that clears the query with one tap/click.

* **Live match counter:** Display a compact live count next to the search bar (for example, `4 / 24`) showing visible matches out of total items, updating as the user types or changes filters.

* **Matching rules:** Instant live filtering using **case-insensitive, multi-word substring matching** (every whitespace-separated token must match somewhere in the target string, e.g., `jp mining` matches `JP Mining Note`).

* **Desktop keyboard shortcuts:**

  * `Ctrl+F` (or `Cmd+F` on macOS) focuses the search bar and selects existing text.

  * `Esc` clears the search text if non-empty (consuming the keypress so the dialog stays open); if the search text is already empty, `Esc` keeps Anki's default close-dialog behavior.

### Tools → Add-ons Specifics

* **Search targets:** Match against both the add-on display name **and** its add-on folder/ID string (for example, typing `561945101` or `kioku` finds matching add-ons).

* **Status filter pills:** Include compact tap-friendly filter pills — **All**, **Enabled**, **Disabled** — pinned alongside or directly below the top search bar. Text search and the active status pill combine (`AND` logic), and the match counter reflects the combined result.

### Tools → Manage Note Types Specifics

* **Search targets:** Match against the note type name (case-insensitive, multi-word).

* **No status pills:** Keep Manage Note Types clean with just the search bar, clear button, and live match counter.

### Filter Persistence & Tricky Edge Cases

* **Persist filter across actions:** Keep the active search text and active status pill intact whenever the list refreshes after an action (for example: toggling an add-on enabled/disabled, installing/deleting an add-on, or adding/renaming/deleting a note type). Never auto-clear the filter; only clear when the user taps `×`, presses `Esc` on desktop, or closes the dialog.

  * *Expected consequence:* If the user is on the **Enabled** pill and disables an add-on, or renames a note type so it no longer matches the search text, that item naturally leaves the filtered view while the match counter updates.

* **Zero-match state:** When a query matches nothing (`0 / N`), show an empty list safely and ensure action buttons that require a selection cannot crash or accidentally act on a hidden row.

* **Row-index safety (critical):** Filtering must never misalign visual rows with underlying add-on/note-type actions. Every native action button (*Config*, *Toggle Enabled*, *Delete*, *View Add-on Page*, *View Files*, *Check for Updates* on Add-ons; *Add*, *Rename*, *Delete*, *Fields*, *Cards*, *Options* on Manage Note Types) must always target the exact selected item, and *Config* must never be falsely greyed out or enabled.

* **Fail-open safety wrapper:** Wrap all dialog hooks and UI injection in defensive error handling so if an Anki or Kioku update ever breaks an internal hook or widget lookup, the error is logged safely and the native dialog still opens and works normally—never locking the user out of **Tools → Add-ons**.

## Out of Scope

* GitHub-only in-app self-updater (tracked separately for a later brief/issue).

* Search bars for any other Anki dialogs (Decks, Card Types, Import/Export, Browser, etc.).

* Regex search, fuzzy typo-matching, saved search history, or custom list sorting.

* A custom add-on settings/config UI beyond sensible zero-config defaults.

* Copying or patching legacy code from AnkiWeb add-on `561945101` (conceptual inspiration only).

## Must-Not-Break & Verification

### Must-Not-Break Invariants

* Opening **Tools → Add-ons** and **Tools → Manage Note Types** works identically to vanilla Anki when the search bar is empty and **All** is selected.

* Every native button on both dialogs operates on the exact item highlighted by the user while filtered, including after list refreshes.

* Double-clicking an item and Anki's native enabled/disabled visual styling remain intact.

* Failure inside the add-on's hook never prevents **Tools → Add-ons** or **Tools → Manage Note Types** from opening.

### Verification Plan

* **Automated unit tests:** Cover the pure filtering/matching engine (case-insensitive multi-word matching, add-on ID matching, status pill + text combination, whitespace/empty queries, and zero-match handling) plus fail-open hook safety.

* **Manual Desktop Anki check:**

  1. Open **Tools → Add-ons**: verify top placement, unfocused on open, `Ctrl+F` focus, `Esc` clear vs. close, `×` clear button, live match count, multi-word + ID search, **All / Enabled / Disabled** pills, filter persistence after toggling an add-on, and correct target for *Config* and *View Add-on Page* while filtered.

  2. Open **Tools → Manage Note Types**: verify top placement, unfocused on open, `Ctrl+F` / `Esc` / `×`, live match count, multi-word search, filter persistence after renaming/adding a note type, and correct target for *Fields* and *Cards* while filtered.

* **Manual Kioku (iPhone) check:**

  1. Open both dialogs and confirm the iOS keyboard does **not** auto-pop.

  2. Tap the search bar, type a multi-word query, scroll filtered results, tap `×`, and test status pills on Add-ons—confirming no keyboard overlap, clipping, or focus glitches.

  3. Trigger an action (e.g., open a note type's Fields or toggle an add-on) while filtered and confirm the right item is targeted and the filter remains active afterward.

## Instructions for Architect (`/architect`)

Inspect the live repository's sources of truth first (`AGENTS.md`, `.agents/agents/architect.md`, `templates/spec.md`, `.agents/references/multi-agent-architecture.md`, and any existing repo scaffolding or packaging files). Treat the product decisions in this Feature Brief as settled—ask at most one clarifying question only if live repo inspection uncovers a hard technical conflict or invariant violation. Stay strictly read-only: draft a lean Vertical Jump `spec.md` (`Goal`, `Non-Goals`, `Files in Scope`, `Verification Command`), run the isolated 2-cycle `/plan-audit` loop, and once approved output the final audited `spec.md`, the 5-line **Build Launch Package**, and the ready-to-paste builder handoff prompt. Do not edit any files.