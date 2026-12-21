"""Keep the live repository metadata inside README.md in step with GitHub.

The README is hand-written; only the lines between these markers are generated:

    <!-- live:fluid-deck -->
    ...generated...
    <!-- /live:fluid-deck -->

A missing marker or missing repository is reported as a warning and skipped —
it never aborts a run or rewrites the rest of the README.
"""

from __future__ import annotations

import re
from datetime import date

MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def format_repo_line(repo: dict) -> str:
    """One compact line of live metadata for a repository card."""
    parts = []
    language = repo.get("language")
    if language:
        parts.append(f"<code>{language}</code>")
    stars = int(repo.get("stars") or 0)
    parts.append(f"★ {stars:,}")
    pushed = repo.get("pushed_at")
    if pushed:
        day = date.fromisoformat(pushed[:10])
        parts.append(f"last push {day.day} {MONTHS_SHORT[day.month - 1]} {day.year}")
    return "<sub>" + "  ·  ".join(parts) + "</sub>"


def _block_pattern(name: str) -> re.Pattern:
    return re.compile(
        rf"(<!--\s*live:{re.escape(name)}\s*-->)(.*?)(<!--\s*/live:{re.escape(name)}\s*-->)",
        re.DOTALL,
    )


def sync_readme(text: str, repos_by_name: dict, live_repos) -> tuple[str, list[str], int]:
    """Return ``(new_text, warnings, updated_blocks)``."""
    warnings: list[str] = []
    updated = 0
    for name in live_repos:
        pattern = _block_pattern(name)
        if not pattern.search(text):
            warnings.append(f"README live markers for '{name}' not found; skipped")
            continue
        repo = repos_by_name.get(name)
        if not repo:
            warnings.append(f"repository '{name}' missing from the snapshot; README block left untouched")
            continue
        line = format_repo_line(repo)
        new_text = pattern.sub(lambda m: f"{m.group(1)}\n      {line}\n      {m.group(3)}", text, count=1)
        if new_text != text:
            updated += 1
            text = new_text
    return text, warnings, updated


def missing_markers(text: str, live_repos) -> list[str]:
    return [name for name in live_repos if not _block_pattern(name).search(text)]
