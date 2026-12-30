# Kioku Dialog Search

Filter **Tools → Add-ons** and **Tools → Manage Note Types** as you type.
The search bar stays above the list and waits for a click or tap. No setup is
required.

- Enter words in any order. Each word must match part of a name, ignoring case.
  In Add-ons you can also match the folder or ID, even in the same query as a name.
- Combine text with **All**, **Enabled**, or **Disabled** in Add-ons. The counter
  shows matching rows out of the full list. Note counts aren't searchable.
- Press **Ctrl+F** (**Cmd+F** on Mac) to select the query. Tap **×** or press
  **Esc** to clear the text. With the text empty, Esc closes the dialog.

Filters last until you close the dialog. If a rename or toggle makes an item
disappear, clear the text or select **All** to find it again. **View Files**
opens the top-level add-ons folder when nothing is selected. Updates still
check all installed add-ons.

## Install

Use a `.ankiaddon` archive containing the root `__init__.py`, `manifest.json`
and the `kioku_dialog_search/` package directly at its top level.

- **Desktop Anki (Qt 6)** — Open **Tools → Add-ons → Install from file**,
  select the archive and restart Anki.
- **Kioku on iPhone (Anki 26.11+ target)** — Transfer the archive to Files,
  select it through Kioku's add-on installer and reopen Kioku. Device testing
  is still needed for the iOS keyboard and touch layout.

## Local tests

Use Python 3.12 or newer and pytest. The tests run without Anki or Qt.
From the repository root in PowerShell, install pytest if missing and run both checks.

```powershell
python -m pip install pytest; if ($LASTEXITCODE -eq 0) { python tests/test_repo_invariants.py; if ($LASTEXITCODE -eq 0) { python -m pytest -q } }
```
