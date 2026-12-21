#!/usr/bin/env python3
"""Regenerate the GitHub profile graphics and the README's live metadata.

Usage
-----
    python scripts/generate_profile.py              # fetch from GitHub, render, sync README
    python scripts/generate_profile.py --offline    # re-render from data/stats.json (no network)
    python scripts/generate_profile.py --refresh    # ignore the per-repository stats cache
    python scripts/generate_profile.py --dry-run    # report what would change, write nothing
    python scripts/generate_profile.py --validate   # verify the committed artefacts

Authentication: set GITHUB_TOKEN or GH_TOKEN to a GitHub token.  In GitHub
Actions the workflow passes ``secrets.PROFILE_TOKEN`` when present, otherwise
the built-in ``secrets.GITHUB_TOKEN``.  Tokens are never written to disk.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from profilegen import config  # noqa: E402
from profilegen.github_api import GitHubClient, GitHubError  # noqa: E402
from profilegen.readme_sync import missing_markers, sync_readme  # noqa: E402
from profilegen.render import RENDERERS  # noqa: E402
from profilegen.snapshot import (  # noqa: E402
    build_snapshot,
    json_would_change,
    load_cache,
    load_snapshot,
    offline_snapshot,
    readme_live_data,
    save_snapshot_if_changed,
    snapshot_would_change,
    write_json_if_changed,
)

CACHE_PATH = ROOT / "data" / "cache.json"
SNAPSHOT_PATH = ROOT / "data" / "stats.json"
README_PATH = ROOT / "README.md"

SVG_KINDS = ("banner", "telemetry", "activity")


def log(message: str = "") -> None:
    print(message, flush=True)


def _write_if_changed(path: Path, text: str) -> bool:
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def _token_from_env() -> str:
    return (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()


# --------------------------------------------------------------------- render
def render_all(snapshot: dict, *, dry_run: bool) -> list[str]:
    """Render every SVG for every theme.  Returns the list of files that changed."""
    changed: list[str] = []
    for theme in config.THEMES:
        for kind in SVG_KINDS:
            rel = f"assets/{kind}-{theme}.svg"
            svg = RENDERERS[kind](snapshot, theme)
            if dry_run:
                existing = (ROOT / rel).read_text(encoding="utf-8") if (ROOT / rel).exists() else None
                if existing != svg:
                    changed.append(rel)
            elif _write_if_changed(ROOT / rel, svg):
                changed.append(rel)
    return changed


def sync_readme_file(snapshot: dict, *, dry_run: bool) -> tuple[list[str], int]:
    """Update README live blocks.  Returns ``(changed_files, updated_blocks)``."""
    if not README_PATH.exists():
        log("  ! README.md not found; live metadata blocks skipped")
        return [], 0
    original = README_PATH.read_text(encoding="utf-8")
    updated_text, warnings, updated_blocks = sync_readme(
        original, readme_live_data(snapshot), config.LIVE_REPOS
    )
    for warning in warnings:
        log(f"  ! {warning}")
    if updated_text == original:
        return [], updated_blocks
    if dry_run:
        return ["README.md"], updated_blocks
    _write_if_changed(README_PATH, updated_text)
    return ["README.md"], updated_blocks


# ------------------------------------------------------------------ validate
def validate() -> int:
    """Check every committed artefact the profile depends on."""
    problems: list[str] = []
    checked = 0

    for rel in config.GENERATED_SVGS:
        path = ROOT / rel
        if not path.exists():
            problems.append(f"{rel}: missing")
            continue
        try:
            root = ET.fromstring(path.read_text(encoding="utf-8"))
        except ET.ParseError as error:
            problems.append(f"{rel}: invalid XML ({error})")
            continue
        checked += 1
        ns = "{http://www.w3.org/2000/svg}"
        if root.tag != f"{ns}svg":
            problems.append(f"{rel}: root element is not <svg>")
        for attr in ("width", "height", "viewBox", "role", "aria-labelledby"):
            if not root.get(attr):
                problems.append(f"{rel}: missing attribute {attr}")
        if root.get("role") != "img":
            problems.append(f"{rel}: role should be 'img'")
        title = root.find(f"{ns}title")
        desc = root.find(f"{ns}desc")
        if title is None or not (title.text or "").strip():
            problems.append(f"{rel}: missing <title>")
        if desc is None or not (desc.text or "").strip():
            problems.append(f"{rel}: missing <desc>")
        raw = path.read_text(encoding="utf-8")
        # the SVG namespace is the only URL allowed inside a self-contained card
        scanned = raw.lower().replace('xmlns="http://www.w3.org/2000/svg"', "")
        for forbidden in ("<script", "<image", "<foreignobject", "http://", "https://", "@import", "xlink:href", "href="):
            if forbidden in scanned:
                problems.append(f"{rel}: contains disallowed content {forbidden!r}")
        if re.search(r'="[^"]*\b(nan|inf)\b[^"]*"', raw, flags=re.IGNORECASE):
            problems.append(f"{rel}: contains non-finite numbers")

    if SNAPSHOT_PATH.exists():
        try:
            snapshot = load_snapshot(SNAPSHOT_PATH)
            checked += 1
            for key in ("username", "generated_at", "metrics", "calendar", "repositories"):
                if key not in snapshot:
                    problems.append(f"data/stats.json: missing key {key!r}")
        except (GitHubError, ValueError) as error:
            problems.append(f"data/stats.json: {error}")
    else:
        problems.append("data/stats.json: missing")

    if CACHE_PATH.exists():
        try:
            json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            checked += 1
        except ValueError as error:
            problems.append(f"data/cache.json: invalid JSON ({error})")

    if README_PATH.exists():
        readme = README_PATH.read_text(encoding="utf-8")
        checked += 1
        for rel in config.GENERATED_SVGS:
            if f"{config.RAW_BASE}/{rel}" not in readme:
                problems.append(f"README.md: does not reference {rel}")
        for name in missing_markers(readme, config.LIVE_REPOS):
            problems.append(f"README.md: missing live markers for '{name}'")
        for name in config.LIVE_REPOS:
            pattern = f"<!-- live:{name} -->"
            if pattern in readme:
                block = readme.split(pattern, 1)[1].split(f"<!-- /live:{name} -->", 1)[0].strip()
                if not block:
                    problems.append(f"README.md: live block for '{name}' is empty")
    else:
        problems.append("README.md: missing")

    if problems:
        log("Validation FAILED:")
        for problem in problems:
            log(f"  - {problem}")
        return 1
    log(f"Validation passed: {checked} artefacts checked (SVG XML, accessibility nodes, snapshot, README links).")
    return 0


# ---------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="render from data/stats.json without calling GitHub")
    parser.add_argument("--refresh", action="store_true", help="ignore cached per-repository contributor stats")
    parser.add_argument("--dry-run", action="store_true", help="render in memory and report changes only")
    parser.add_argument("--validate", action="store_true", help="validate generated artefacts and exit")
    args = parser.parse_args(argv)

    if args.validate:
        return validate()

    started = time.perf_counter()
    changed_files: list[str] = []

    if args.offline:
        log("profilegen · offline mode (data/stats.json)")
        try:
            snapshot = offline_snapshot(SNAPSHOT_PATH)
        except GitHubError as error:
            log(f"error: {error}")
            return 2
    else:
        token = _token_from_env()
        if not token:
            log("error: no GitHub token found. Set GITHUB_TOKEN (or GH_TOKEN), or pass --offline.")
            return 2
        log(f"profilegen · online mode · user {config.USERNAME}")
        client = GitHubClient(token, log=log)
        cache = load_cache(CACHE_PATH, config.USERNAME)
        try:
            snapshot, requests = build_snapshot(
                client, username=config.USERNAME, cache=cache, refresh=args.refresh, log=log
            )
        except GitHubError as error:
            log(f"error: {error}")
            log("No files were changed; the previous committed graphics remain valid.")
            return 2
        log(f"  GitHub API requests this run: {requests}")

        if args.dry_run:
            if snapshot_would_change(SNAPSHOT_PATH, snapshot):
                changed_files.append("data/stats.json")
            if json_would_change(CACHE_PATH, cache):
                changed_files.append("data/cache.json")
        else:
            if save_snapshot_if_changed(SNAPSHOT_PATH, snapshot):
                changed_files.append("data/stats.json")
            if write_json_if_changed(CACHE_PATH, cache):
                changed_files.append("data/cache.json")

    changed_files.extend(render_all(snapshot, dry_run=args.dry_run))
    readme_files, updated_blocks = sync_readme_file(snapshot, dry_run=args.dry_run)
    changed_files.extend(readme_files)

    metrics = snapshot["metrics"]
    log(
        "  snapshot: "
        f"{metrics['commits']:,} commits · {metrics['loc_net']:,} net LOC · {metrics['total_stars']} stars · "
        f"{metrics['public_repos']} repos · {metrics['contributions_12mo']:,} contributions/1y"
    )
    if snapshot.get("excluded_repos"):
        log(f"  ! excluded from totals (stats unavailable): {', '.join(snapshot['excluded_repos'])}")
    if snapshot.get("stale_repos"):
        log(f"  ! used cached stats (refresh failed): {', '.join(snapshot['stale_repos'])}")

    elapsed = time.perf_counter() - started
    if args.dry_run:
        if changed_files:
            log(f"Dry run: {len(changed_files)} file(s) would change: {', '.join(sorted(changed_files))}")
        else:
            log("Dry run: no changes.")
    else:
        if changed_files:
            log(f"Updated {len(changed_files)} file(s) in {elapsed:.1f}s: {', '.join(changed_files)}")
        else:
            log(f"Everything already up to date ({elapsed:.1f}s).")
    if updated_blocks:
        log(f"  README live blocks refreshed: {updated_blocks}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
