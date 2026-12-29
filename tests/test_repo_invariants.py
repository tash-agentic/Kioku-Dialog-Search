"""Deterministic Tier-3 governance guardrails (scaffolded by control-center).

Runnable directly via `python3 tests/test_repo_invariants.py` (zero third-party
dependencies and immune to root `__init__.py` or `tests/conftest.py` Anki/Qt
imports) as well as standard `pytest` on non-add-on Python repositories.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
AGENT_REF_RE = re.compile(r"`(\.agents/[A-Za-z0-9_./-]+)`")
# Scan prefixes first so malformed or unterminated markers cannot slip past validation.
FRAGMENT_MARKER_RE = re.compile(r"<!--\s*(?P<closing>/?)control-center:fragment(?=\s|-->|\Z)")
FRAGMENT_OPEN_SUFFIX_RE = re.compile(r'\s+id="([a-z0-9-]+)"\s+version="[0-9]+"\s*-->')
FRAGMENT_CLOSE_SUFFIX_RE = re.compile(r"\s*-->")
FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
INLINE_CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`)(?:(?!(?<!`)\1(?!`))[^\n])+?(?<!`)\1(?!`)")
OPTIONAL_AGENT_REFS = frozenset({".agents/HANDOFF.md"})
HANDOFF_SECTIONS = (
    "## Do-Not-Compact Anchors",
    "## Pending Questions (Re-prompt on Next Turn)",
    "## Immediate Next-Session To-Do",
    "## Active Context & Last Verified State",
    "## Exact Resume Command",
)
REQUIRED_SKILLS = (
    "architect",
    "grill-me",
    "never-forget",
    "plan-audit",
    "pr-audit",
    "pr-reviewer",
    "session-handoff",
    "session-resume",
    "verifier",
    "verify-pr-status",
)
REQUIRED_ROLES = (
    "architect.md",
    "implementer.md",
    "memory-steward.md",
    "plan-auditor.md",
    "pr-auditor.md",
    "researcher.md",
    "verifier.md",
)


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _strip_markdown_code(text: str) -> str:
    output: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    buffered: list[str] = []

    for line in text.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        if fence_char is None:
            match = FENCE_OPEN_RE.match(stripped)
            if match is not None:
                marker, info = match.group(1), match.group(2)
                if marker[0] == "~" or "`" not in info:
                    fence_char = marker[0]
                    fence_len = len(marker)
                    buffered = [line]
                    continue
            output.append(INLINE_CODE_SPAN_RE.sub("\x00", line))
        else:
            buffered.append(line)
            close_candidate = stripped.strip(" \t")
            if len(close_candidate) >= fence_len and set(close_candidate) == {fence_char}:
                fence_char = None
                fence_len = 0
                buffered = []

    if buffered:
        output.extend(INLINE_CODE_SPAN_RE.sub("\x00", line) for line in buffered)

    return "".join(output)


def _load_yaml_mapping(fm_text: str) -> dict[str, Any]:
    try:
        import yaml  # type: ignore[import-untyped]

        parsed = yaml.safe_load(fm_text)
        assert isinstance(parsed, dict)
        return dict(parsed)
    except ImportError:
        pass

    data: dict[str, Any] = {}
    for raw_line in fm_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, val = line.split(":", 1)
        val = val.strip()
        if val.startswith(('"', "'")) and val.endswith(('"', "'")) and len(val) >= 2:
            data[key.strip()] = val[1:-1]
        elif val.lower() == "true":
            data[key.strip()] = True
        elif val.lower() == "false":
            data[key.strip()] = False
        else:
            data[key.strip()] = val
    return data


def _parse_frontmatter(md_path_or_text: Path | str) -> tuple[dict[str, Any], str]:
    if isinstance(md_path_or_text, Path):
        label = str(md_path_or_text)
        text = _normalize(md_path_or_text.read_text(encoding="utf-8"))
    else:
        label = "<markdown>"
        text = _normalize(md_path_or_text)
    assert text.startswith("---\n"), f"{label} must start with YAML frontmatter"
    _, fm_text, body = text.split("---\n", 2)
    return _load_yaml_mapping(fm_text), body


def validate_handoff_markdown(text: str) -> None:
    normalized = _normalize(text)
    lines = normalized.splitlines()
    assert len(lines) <= 120, f".agents/HANDOFF.md has {len(lines)} lines; keep <= 120"

    fm, body = _parse_frontmatter(normalized)
    for key in ("updated", "branch", "head"):
        val = fm.get(key)
        assert isinstance(val, str) and val.strip(), f"Missing/empty {key} in HANDOFF.md"
    pending = fm.get("pending_questions")
    assert isinstance(pending, bool), "pending_questions must be a boolean"

    matches = []
    for heading in HANDOFF_SECTIONS:
        match = re.search(rf"^{re.escape(heading)}\s*$", body, flags=re.MULTILINE)
        assert match is not None, f"HANDOFF.md missing required section: {heading}"
        matches.append(match)
    assert [m.start() for m in matches] == sorted(m.start() for m in matches)

    pending_block = body[matches[1].end() : matches[2].start()]
    queued_items = re.findall(r"^\s*-\s*\[\?\]\s+\S+", pending_block, flags=re.MULTILINE)
    if pending:
        assert queued_items, "pending_questions is true but no '- [?] ...' item found"
    else:
        assert not queued_items, "pending_questions is false but '- [?] ...' item remains"


def test_agents_md_exists_within_line_budget_and_not_shadowed() -> None:
    agents_md = ROOT / "AGENTS.md"
    assert agents_md.is_file()
    text = _normalize(agents_md.read_text(encoding="utf-8"))
    assert len(text.splitlines()) <= 150, "AGENTS.md must stay <= 150 lines"

    scannable = _strip_markdown_code(text)
    open_id = None
    seen_ids: set[str] = set()
    for marker in FRAGMENT_MARKER_RE.finditer(scannable):
        if marker["closing"]:
            assert FRAGMENT_CLOSE_SUFFIX_RE.match(scannable, marker.end()), (
                "AGENTS.md has an invalid fragment closing marker"
            )
            assert open_id is not None, "AGENTS.md has a stray fragment closing marker"
            open_id = None
        else:
            assert open_id is None, f"AGENTS.md has a nested fragment inside {open_id!r}"
            opening = FRAGMENT_OPEN_SUFFIX_RE.match(scannable, marker.end())
            assert opening, "AGENTS.md has an invalid fragment opening marker"
            open_id = opening[1]
            assert open_id not in seen_ids, f"AGENTS.md has a duplicate fragment id {open_id!r}"
            seen_ids.add(open_id)
    assert open_id is None, f"AGENTS.md has an unclosed fragment {open_id!r}"

    claude_md = ROOT / "CLAUDE.md"
    if claude_md.exists() or claude_md.is_symlink():
        assert claude_md.is_file() and not claude_md.is_symlink(), (
            "CLAUDE.md must be a real file, not a symlink"
        )
        claude_text = _normalize(claude_md.read_text(encoding="utf-8"))
        assert len(claude_text.splitlines()) <= 5, "CLAUDE.md must stay <= 5 lines"
        assert "AGENTS.md" in claude_text, "CLAUDE.md must reference AGENTS.md"
        assert ".agents/BOOTSTRAP.md" in claude_text

    refs = sorted(set(AGENT_REF_RE.findall(text)))
    assert refs, "AGENTS.md must reference on-demand .agents/ files"
    for rel in refs:
        clean_rel = rel.rstrip("/")
        target = ROOT / clean_rel
        if clean_rel in OPTIONAL_AGENT_REFS:
            assert target.parent.is_dir()
        else:
            assert target.exists(), f"AGENTS.md references missing path: {rel}"


def test_cursor_agents_pointer_when_present() -> None:
    """Minimal scaffolds omit the pointer; governed scaffolds must keep the stub."""
    pointer = ROOT / ".cursor" / "rules" / "00-agents-pointer.mdc"
    if not pointer.exists() and not pointer.is_symlink():
        return
    assert pointer.is_file() and not pointer.is_symlink()
    text = _normalize(pointer.read_text(encoding="utf-8"))
    assert len(text.splitlines()) <= 8, "Cursor pointer must stay <= 8 lines"
    assert "alwaysApply: true" in text
    assert "AGENTS.md" in text
    assert ".agents/BOOTSTRAP.md" in text


def test_agent_skills_follow_open_spec() -> None:
    skills_dir = ROOT / ".agents" / "skills"
    assert skills_dir.is_dir()
    skill_dirs = sorted(p for p in skills_dir.iterdir() if p.is_dir())
    assert set(REQUIRED_SKILLS) <= {p.name for p in skill_dirs}

    for skill_dir in skill_dirs:
        skill_md = skill_dir / "SKILL.md"
        assert skill_md.is_file()
        assert len(_normalize(skill_md.read_text(encoding="utf-8")).splitlines()) <= 500
        fm, body = _parse_frontmatter(skill_md)
        assert fm.get("name") == skill_dir.name
        assert isinstance(fm.get("name"), str) and SKILL_NAME_RE.match(fm["name"])
        desc = fm.get("description")
        assert isinstance(desc, str) and 1 <= len(desc.strip()) <= 1024
        assert body.strip()


def test_agent_roles_exist_with_required_headings() -> None:
    agents_dir = ROOT / ".agents" / "agents"
    for filename in REQUIRED_ROLES:
        path = agents_dir / filename
        assert path.is_file(), f"Missing role spec: {path}"
        content = _normalize(path.read_text(encoding="utf-8"))
        for heading in ("## Purpose", "## Constraints", "## Required Output Format"):
            assert heading in content, f"{path} missing {heading}"


def test_handoff_md_valid_if_present() -> None:
    handoff_md = ROOT / ".agents" / "HANDOFF.md"
    if handoff_md.exists():
        validate_handoff_markdown(handoff_md.read_text(encoding="utf-8"))


def test_no_symlinks_under_agents() -> None:
    for path in (ROOT / ".agents").rglob("*"):
        assert not path.is_symlink(), f"Symlink forbidden: {path}"


def test_no_symlinks_under_codex() -> None:
    codex_dir = ROOT / ".codex"
    if not codex_dir.exists() and not codex_dir.is_symlink():
        return
    assert codex_dir.is_dir() and not codex_dir.is_symlink(), (
        ".codex must be a real directory, not a symlink"
    )
    for path in codex_dir.rglob("*"):
        assert not path.is_symlink(), f"Symlink forbidden: {path}"


def test_governance_workflow_declares_explicit_permissions() -> None:
    workflows_dir = ROOT / ".github" / "workflows"
    for filename in ("governance-invariants.yml", "gitleaks.yml"):
        wf = workflows_dir / filename
        if not wf.is_file():
            continue
        text = _normalize(wf.read_text(encoding="utf-8"))
        assert "\npermissions:" in f"\n{text}", f"{wf} missing explicit permissions block"


def main() -> int:
    tests = [
        test_agents_md_exists_within_line_budget_and_not_shadowed,
        test_cursor_agents_pointer_when_present,
        test_agent_skills_follow_open_spec,
        test_agent_roles_exist_with_required_headings,
        test_handoff_md_valid_if_present,
        test_no_symlinks_under_agents,
        test_no_symlinks_under_codex,
        test_governance_workflow_declares_explicit_permissions,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"\n{len(tests)} governance invariant checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
