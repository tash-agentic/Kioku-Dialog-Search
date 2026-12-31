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

## GitHub updates

Install **kioku-dialog-search.ankiaddon** from the [latest stable release](https://github.com/tash-agentic/Kioku-Dialog-Search/releases/latest).
Older builds without the updater need one manual install. No AnkiWeb account,
GitHub login or personal token is needed. The first profile open checks public
GitHub Releases in the background at most once per day. Restart after an update.
Offline checks are silent. **Tools → Check for Updates (Kioku Dialog Search)**
bypasses the timer even with automatic updates disabled.

In Add-ons → Kioku Dialog Search → Config, leave `"update_channel": "stable"`
and `"auto_update": true` for normal use. Set the channel to `"dev"` for early
builds. Install a pre-release first for testing before the first stable release.
Dev selects the highest newer stable or dev version among the latest 100 releases.
Stable uses GitHub's latest stable release. Switching channels never downgrades.
Settings in meta.json are preserved. Updates replace bundled code, so keep
local customizations elsewhere. GitHub repository write access is trusted.
The SHA-256 file detects corruption, not a compromised publisher. If a swap
fails, the updater restores changed files and retains backups if recovery fails.
Avoid quitting during installation. Reinstall from Releases if interrupted.

## Publishing

Push a tag such as `v1.1.0-dev.1` on the tested commit for a pre-release.
After iPhone and desktop testing, tag the approved commit `v1.1.0` for stable.
Use increasing versions. The dev branch alone does not publish. Both tags
run Windows and Linux tests and publish the archive and checksum using only
GitHub Actions' built-in release permission. Keep the repository public.

Anki may still display the version from the last manual install because the
updater leaves host metadata untouched. The installed code version determines
which updates are eligible.
