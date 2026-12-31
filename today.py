#!/usr/bin/env python3
"""Refresh dark_mode.svg and light_mode.svg with live GitHub data.

Environment variables
---------------------
USER_NAME     GitHub login to show (default: YashPalav-26).
ACCESS_TOKEN  GitHub token. Classic PAT scopes: ``repo`` and ``read:user``
              (add ``read:org`` for organization repositories). The token is
              never written to disk or into the SVG files.
BIRTH_DATE    Optional start date for the Uptime row (YYYY-MM-DD). When it is
              missing, the GitHub account creation date is used and a warning
              is logged.

The script fetches everything through the GitHub GraphQL API with full cursor
pagination, caches per-repository commit history under ``cache/`` so unchanged
repositories are skipped, then updates the two SVGs in place by element ID.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import requests
from dateutil.relativedelta import relativedelta
from lxml import etree

ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache"
SVG_FILES = ("dark_mode.svg", "light_mode.svg")
DEFAULT_USER_NAME = "YashPalav-26"
GRAPHQL_URL = "https://api.github.com/graphql"
CACHE_VERSION = 1
REQUEST_TIMEOUT = 30
MAX_RETRIES = 3
MAX_RATE_WAIT = 90  # seconds; longer rate-limit windows abort the run cleanly

# Layout constants — these must match the three-band text grid in both SVG files.
# The card is 836x360 with font-size 13.5 (one cell = 13.5px * 0.6 = 8.1px wide).
# Band 1: left column x=24 (48 cells), divider x=439, right column x=453.3 (41 cells).
# Full-width rows start at x=24 with 94 cells: ends at 785.4px (0.60em) or 810.8px
# (0.62em fallback), inside the 836px card.
# Band 3 row 2 right half: x=315.6 (58 cells), ends at 785.4px (0.60em) or 801.1px
# (0.62em fallback).
LEFT_X = 24
RIGHT_X = 453.3
LOC_X = 315.6
TOP_Y = 28
LINE_HEIGHT = 21
LEFT_END = 48
RIGHT_END = 41
FULL_END = 94

# Absolute end columns (in monospace characters from each column's x) per value.
# Band 1 left column.
UPTIME_PREFIX = ". Uptime:"
UPTIME_END = LEFT_END
# Band 3 row 1 left half: . Repos: ... {Contributed: ...} | Stars: ...
REPO_PREFIX = ". Repos:"
REPO_END = 14
CONTRIB_PREFIX_LEN = REPO_END + len(" {Contributed: ")  # 29
CONTRIB_END = 34
STAR_PREFIX_LEN = CONTRIB_END + len("} | Stars:")  # 44
STAR_END = 50
# Band 3 row 1 right half: . Commits: ... | Followers: ...
COMMIT_PREFIX = ". Commits:"
COMMIT_END = 22
FOLLOWER_PREFIX_LEN = COMMIT_END + len(" | Followers:")  # 35
FOLLOWER_END = RIGHT_END
# Band 3 row 2 left half.
CONTRIBUTIONS_PREFIX = ". Contributions:"
CONTRIBUTIONS_END = 30
# Band 3 row 2 right half (x = LOC_X).
LOC_PREFIX = ". Lines of Code:"
LOC_SUFFIX_LEN = len(" (") + len("++, ") + len("--)")  # 9
LOC_END = 58

# Every ID that today.py updates must exist in both SVG files.
DYNAMIC_IDS = (
    "uptime_data", "uptime_data_dots",
    "repo_data", "repo_data_dots",
    "contrib_data", "contrib_data_dots",
    "star_data", "star_data_dots",
    "commit_data", "commit_data_dots",
    "follower_data", "follower_data_dots",
    "contributions_data", "contributions_data_dots",
    "loc_data", "loc_data_dots",
    "loc_add", "loc_del",
)
DESC_ID = "desc"

API_CALLS = {"count": 0}


class GitHubError(RuntimeError):
    """A GitHub request or an SVG update failed."""


class AuthError(GitHubError):
    """The token was rejected; continuing cannot succeed."""


class RateLimitError(GitHubError):
    """The rate limit is exhausted and does not reset soon enough to wait."""


def log(message: str = "") -> None:
    print(message, flush=True)


# ------------------------------------------------------------------ GraphQL
def graphql(token: str, query: str, variables: dict) -> dict:
    """Run one GraphQL query with retries for transient and rate-limit errors."""
    headers = {
        "Authorization": f"bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "YashPalav-26-profile-neofetch",
    }
    API_CALLS["count"] += 1
    last_error = "GraphQL request failed"
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.post(
                GRAPHQL_URL,
                json={"query": query, "variables": variables},
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            last_error = f"network error: {exc}"
            if attempt < MAX_RETRIES:
                log(f"  ! {last_error} (attempt {attempt}/{MAX_RETRIES}, retrying)")
                time.sleep(2 * attempt)
                continue
            raise GitHubError(last_error) from exc

        body = " ".join(response.text.split())[:300]
        if response.status_code == 200:
            try:
                payload = response.json()
            except ValueError as exc:
                raise GitHubError(f"GraphQL returned invalid JSON: {body}") from exc
            if payload.get("errors"):
                messages = "; ".join(
                    str(item.get("message", item)) for item in payload["errors"]
                )
                raise GitHubError(f"GraphQL error: {messages}")
            return payload.get("data") or {}

        if response.status_code == 401:
            raise AuthError(
                "ACCESS_TOKEN was rejected (HTTP 401). Check that the token is valid and not expired."
            )

        if response.status_code in (403, 429):
            retry_after = response.headers.get("Retry-After")
            remaining = response.headers.get("X-RateLimit-Remaining")
            reset = response.headers.get("X-RateLimit-Reset")
            wait: int | None = None
            if retry_after and str(retry_after).strip().isdigit():
                wait = int(str(retry_after).strip())
            elif remaining == "0" and reset and str(reset).strip().isdigit():
                wait = max(0, int(str(reset).strip()) - int(time.time())) + 1
            lowered = body.lower()
            is_limit = (
                response.status_code == 429
                or wait is not None
                or "rate limit" in lowered
                or "abuse" in lowered
            )
            if is_limit:
                if wait is not None and wait <= MAX_RATE_WAIT and attempt < MAX_RETRIES:
                    log(f"  rate limited (HTTP {response.status_code}); waiting {wait}s")
                    time.sleep(wait)
                    continue
                when = f" Retry in about {wait}s." if wait is not None else ""
                raise RateLimitError(
                    f"GitHub rate limit reached (HTTP {response.status_code}).{when} {body}"
                )
            # Other 403s (for example SAML-protected organization resources) are
            # reported as normal errors so one repository can be skipped.
            raise GitHubError(f"GraphQL request forbidden (HTTP 403): {body}")

        if response.status_code >= 500 and attempt < MAX_RETRIES:
            log(
                f"  ! GitHub returned HTTP {response.status_code} "
                f"(attempt {attempt}/{MAX_RETRIES}, retrying)"
            )
            time.sleep(2 * attempt)
            continue

        raise GitHubError(f"GraphQL request failed with HTTP {response.status_code}: {body}")
    raise GitHubError(last_error)


USER_QUERY = """
query User($login: String!) {
  user(login: $login) {
    id
    login
    createdAt
    followers { totalCount }
  }
}
"""

REPOS_QUERY = """
query Repositories($login: String!, $cursor: String, $affiliations: [RepositoryAffiliation]) {
  user(login: $login) {
    repositories(
      first: 100
      after: $cursor
      ownerAffiliations: $affiliations
      isFork: false
      orderBy: {field: NAME, direction: ASC}
    ) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        nameWithOwner
        owner { login }
        isFork
        isPrivate
        stargazerCount
        defaultBranchRef {
          target {
            ... on Commit {
              oid
              history { totalCount }
            }
          }
        }
      }
    }
  }
}
"""

CONTRIBUTIONS_QUERY = """
query Contributions($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar { totalContributions }
    }
  }
}
"""

HISTORY_QUERY = """
query CommitHistory($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef {
      target {
        ... on Commit {
          history(first: 100, after: $cursor) {
            totalCount
            pageInfo { hasNextPage endCursor }
            nodes {
              additions
              deletions
              author { user { id } }
            }
          }
        }
      }
    }
  }
}
"""


def fetch_user(token: str, username: str) -> dict:
    data = graphql(token, USER_QUERY, {"login": username})
    user = data.get("user")
    if not user:
        raise GitHubError(f"GitHub user {username!r} was not found")
    return {
        "id": user["id"],
        "created_at": user.get("createdAt"),
        "followers": int((user.get("followers") or {}).get("totalCount") or 0),
    }


def fetch_total_contributions(token: str, username: str, created_at: str | None) -> int:
    """GitHub's Total Contributions: commits, pull requests, issues and reviews.

    contributionsCollection accepts at most one year per call, so the account's
    lifetime is walked in one-year windows from the creation date to now.
    """
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    start = None
    if created_at:
        try:
            start = dt.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            start = start.astimezone(dt.timezone.utc).replace(microsecond=0)
        except ValueError:
            start = None
    if start is None or start > now:
        start = dt.datetime(now.year, 1, 1, tzinfo=dt.timezone.utc)
    total = 0
    window_start = start
    while window_start <= now:
        window_end = min(
            window_start + relativedelta(years=1) - dt.timedelta(seconds=1), now
        )
        data = graphql(
            token,
            CONTRIBUTIONS_QUERY,
            {
                "login": username,
                "from": window_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "to": window_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        )
        user = data.get("user")
        if not user:
            raise GitHubError(f"GitHub user {username!r} was not found")
        collection = user.get("contributionsCollection") or {}
        calendar = collection.get("contributionCalendar") or {}
        total += int(calendar.get("totalContributions") or 0)
        window_start = window_end + dt.timedelta(seconds=1)
    return total


def fetch_repositories(token: str, username: str, affiliations: list[str]) -> dict[str, dict]:
    """Return every non-fork repository for the affiliations, following cursors."""
    repositories: dict[str, dict] = {}
    cursor: str | None = None
    while True:
        data = graphql(
            token,
            REPOS_QUERY,
            {"login": username, "cursor": cursor, "affiliations": affiliations},
        )
        connection = ((data.get("user") or {}).get("repositories")) or {}
        for node in connection.get("nodes") or []:
            if not node or node.get("isFork"):
                continue
            full_name = node["nameWithOwner"]
            owner_login, _, repo_name = full_name.partition("/")
            target = (node.get("defaultBranchRef") or {}).get("target") or {}
            history = target.get("history") or {}
            repositories[full_name] = {
                "full_name": full_name,
                "name": node.get("name") or repo_name,
                "owner": (node.get("owner") or {}).get("login") or owner_login,
                "stars": int(node.get("stargazerCount") or 0),
                "private": bool(node.get("isPrivate")),
                "head_oid": target.get("oid"),
                "history_total": int(history.get("totalCount") or 0),
            }
        page = connection.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            break
        cursor = page.get("endCursor")
        if not cursor:
            break
    return repositories


def fetch_repo_history(token: str, owner: str, name: str, owner_id: str) -> dict:
    """Sum commit history on the default branch for commits authored by owner_id."""
    my_commits = additions = deletions = 0
    cursor: str | None = None
    while True:
        data = graphql(
            token,
            HISTORY_QUERY,
            {"owner": owner, "name": name, "cursor": cursor},
        )
        repository = data.get("repository")
        if repository is None:
            raise GitHubError("repository not found or not accessible")
        branch = repository.get("defaultBranchRef")
        if branch is None:  # empty repository
            return {"my_commits": 0, "additions": 0, "deletions": 0}
        history = (branch.get("target") or {}).get("history") or {}
        for node in history.get("nodes") or []:
            if not node:
                continue
            author = node.get("author") or {}
            user = author.get("user") or {}
            if user.get("id") != owner_id:
                continue
            my_commits += 1
            additions += int(node.get("additions") or 0)
            deletions += int(node.get("deletions") or 0)
        page = history.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            break
        cursor = page.get("endCursor")
        if not cursor:
            break
    return {"my_commits": my_commits, "additions": additions, "deletions": deletions}


# -------------------------------------------------------------------- cache
def cache_file(username: str) -> Path:
    digest = hashlib.sha256(username.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{digest}.json"


def load_cache(username: str) -> dict:
    fresh = {"version": CACHE_VERSION, "username": username, "repos": {}}
    path = cache_file(username)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fresh
    except ValueError as exc:
        log(f"  ! cache file {path.name} is not valid JSON ({exc}); starting fresh")
        return fresh
    if (
        data.get("version") != CACHE_VERSION
        or data.get("username") != username
        or not isinstance(data.get("repos"), dict)
    ):
        return fresh
    return data


def save_cache(username: str, cache: dict) -> bool:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = cache_file(username)
    text = json.dumps(cache, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def _cache_matches(entry, repo: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    if entry.get("head_oid") != repo["head_oid"]:
        return False
    if entry.get("history_total") != repo["history_total"]:
        return False
    return all(isinstance(entry.get(key), int) for key in ("my_commits", "additions", "deletions"))


def _has_stats(entry) -> bool:
    return isinstance(entry, dict) and all(
        isinstance(entry.get(key), int) for key in ("my_commits", "additions", "deletions")
    )


# -------------------------------------------------------------------- stats
def uptime_text(birth_date: str | None, created_at: str | None, today: dt.date | None = None) -> str:
    today = today or dt.datetime.now(dt.timezone.utc).date()
    start = None
    if birth_date:
        try:
            start = dt.date.fromisoformat(birth_date.strip()[:10])
        except ValueError:
            log(f"  ! BIRTH_DATE {birth_date!r} is not YYYY-MM-DD; ignoring it")
    if start is None:
        if created_at:
            try:
                start = dt.date.fromisoformat(created_at[:10])
            except ValueError:
                start = None
        if start is None:
            return "unknown"
        log("  ! BIRTH_DATE is not set; Uptime counts from the GitHub account creation date")
    diff = relativedelta(today, start)

    def unit(value: int, word: str) -> str:
        return f"{value} {word}{'' if value == 1 else 's'}"

    return f"{unit(diff.years, 'year')}, {unit(diff.months, 'month')}, {unit(diff.days, 'day')}"


def collect_stats(token: str, username: str, birth_date: str | None) -> dict:
    user = fetch_user(token, username)
    contributions = fetch_total_contributions(token, username, user["created_at"])
    owned = fetch_repositories(token, username, ["OWNER"])
    accessible = fetch_repositories(
        token, username, ["OWNER", "COLLABORATOR", "ORGANIZATION_MEMBER"]
    )
    all_repos = dict(accessible)
    all_repos.update(owned)  # owned repositories always belong in the totals

    log(
        f"  repositories: {len(owned)} owned, {len(all_repos)} accessible "
        f"(public + private, forks excluded)"
    )

    cache = load_cache(username)
    cache_repos: dict = cache["repos"]
    entries: dict[str, dict] = {}
    commits = additions = deletions = refreshed = unchanged = 0
    names = sorted(all_repos)
    total = len(names)

    for index, full_name in enumerate(names, 1):
        repo = all_repos[full_name]
        cached = cache_repos.get(full_name)
        fetched_now = False
        if _cache_matches(cached, repo):
            entry = cached
            unchanged += 1
        elif repo["head_oid"] is None:
            # Empty repository (defaultBranchRef is None): nothing to count.
            entry = {
                "head_oid": None,
                "history_total": 0,
                "my_commits": 0,
                "additions": 0,
                "deletions": 0,
            }
            fetched_now = True
        else:
            log(f"  [{index:>2}/{total}] history {full_name}")
            try:
                history = fetch_repo_history(token, repo["owner"], repo["name"], user["id"])
            except (AuthError, RateLimitError):
                raise
            except GitHubError as exc:
                log(f"      ! {full_name}: {exc}")
                if _has_stats(cached):
                    log(f"      ! using cached values for {full_name}")
                    entry = cached
                    unchanged += 1
                else:
                    log(f"      ! skipping {full_name} (no cached values)")
                    continue
            else:
                entry = {
                    "head_oid": repo["head_oid"],
                    "history_total": repo["history_total"],
                    "my_commits": history["my_commits"],
                    "additions": history["additions"],
                    "deletions": history["deletions"],
                }
                fetched_now = True
        if fetched_now:
            refreshed += 1
        entries[full_name] = entry
        cache_repos[full_name] = entry
        if fetched_now:
            # Save progressively so an interrupted run keeps finished work.
            save_cache(username, cache)
        commits += entry["my_commits"]
        additions += entry["additions"]
        deletions += entry["deletions"]

    # Successful pass: prune repositories that are gone from the account.
    cache["repos"] = entries
    save_cache(username, cache)

    return {
        "uptime": uptime_text(birth_date, user["created_at"]),
        "repos": len(owned),
        "contributed": len(all_repos),
        "stars": sum(repo["stars"] for repo in owned.values()),
        "commits": commits,
        "contributions": contributions,
        "followers": user["followers"],
        "loc_add": additions,
        "loc_del": deletions,
        "loc_total": additions - deletions,
        "refreshed": refreshed,
        "unchanged": unchanged,
    }


# --------------------------------------------------------------- SVG update
def format_gap(gap: int) -> str:
    """Turn a gap of ``gap`` character cells into a dotted leader."""
    if gap >= 4:
        return " " + "." * (gap - 2) + " "
    if gap == 3:
        return " . "
    if gap >= 1:
        return " " * gap
    return ""


def leader_gap(prefix_len: int, value_len: int, end_col: int) -> str:
    """Dotted leader so that prefix + leader + value ends at ``end_col``.

    A value with no room left still gets one space, so it never touches the
    colon; the line then runs one character past its column edge.
    """
    gap = end_col - prefix_len - value_len
    if gap < 1:
        log(
            f"  ! warning: value of {value_len} characters overflows its "
            f"{end_col}-column cell by {1 - gap}; using a single space"
        )
        return " "
    return format_gap(gap)


def set_text(element, text: str) -> None:
    """Set text content; lxml escapes &, < and > when serialising."""
    element.text = text


def build_updates(stats: dict, username: str, title_name: str = "Yash Palav") -> tuple[dict[str, str], dict[str, str], str]:
    values = {
        "uptime_data": stats["uptime"],
        "repo_data": f"{stats['repos']:,}",
        "contrib_data": f"{stats['contributed']:,}",
        "star_data": f"{stats['stars']:,}",
        "commit_data": f"{stats['commits']:,}",
        "contributions_data": f"{stats['contributions']:,}",
        "follower_data": f"{stats['followers']:,}",
        "loc_data": f"{stats['loc_total']:,}",
        "loc_add": f"{stats['loc_add']:,}",
        "loc_del": f"{stats['loc_del']:,}",
    }
    gaps = {
        "uptime_data_dots": leader_gap(len(UPTIME_PREFIX), len(values["uptime_data"]), UPTIME_END),
        "repo_data_dots": leader_gap(len(REPO_PREFIX), len(values["repo_data"]), REPO_END),
        "contrib_data_dots": leader_gap(CONTRIB_PREFIX_LEN, len(values["contrib_data"]), CONTRIB_END),
        "star_data_dots": leader_gap(STAR_PREFIX_LEN, len(values["star_data"]), STAR_END),
        "commit_data_dots": leader_gap(len(COMMIT_PREFIX), len(values["commit_data"]), COMMIT_END),
        "follower_data_dots": leader_gap(
            FOLLOWER_PREFIX_LEN, len(values["follower_data"]), FOLLOWER_END
        ),
        "contributions_data_dots": leader_gap(
            len(CONTRIBUTIONS_PREFIX), len(values["contributions_data"]), CONTRIBUTIONS_END
        ),
        "loc_data_dots": leader_gap(
            len(LOC_PREFIX) + LOC_SUFFIX_LEN + len(values["loc_add"]) + len(values["loc_del"]),
            len(values["loc_data"]),
            LOC_END,
        ),
    }
    description = (
        f"Neofetch-style three-band terminal card for {title_name} (@{username}) below an animated "
        f"pixel-art avatar banner. Band 1: profile rows and contact links. Band 2: stack and projects. "
        f"Band 3: live GitHub stats. "
        f"Uptime {stats['uptime']}; {stats['repos']:,} repositories "
        f"({stats['contributed']:,} contributed to), {stats['stars']:,} stars, "
        f"{stats['commits']:,} default-branch commits, {stats['contributions']:,} total "
        f"contributions, {stats['followers']:,} followers and "
        f"{stats['loc_total']:,} lines of code ({stats['loc_add']:,} added, "
        f"{stats['loc_del']:,} deleted)."
    )
    return values, gaps, description


def update_svgs(stats: dict, username: str) -> list[str]:
    values, gaps, description = build_updates(stats, username)
    parser = etree.XMLParser(remove_blank_text=False)
    trees: dict[str, etree._ElementTree] = {}

    # Parse and validate every file before changing anything on disk.
    for filename in SVG_FILES:
        path = ROOT / filename
        if not path.exists():
            raise GitHubError(f"{filename} is missing from {ROOT}")
        try:
            tree = etree.parse(str(path), parser)
        except etree.XMLSyntaxError as exc:
            raise GitHubError(f"{filename} is not valid XML: {exc}") from exc
        missing = [
            element_id
            for element_id in (*DYNAMIC_IDS, DESC_ID)
            if tree.getroot().find(f".//*[@id='{element_id}']") is None
        ]
        if missing:
            raise GitHubError(f"{filename} is missing element IDs: {', '.join(missing)}")
        trees[filename] = tree

    changed: list[str] = []
    for filename, tree in trees.items():
        root = tree.getroot()

        def element(element_id: str):
            found = root.find(f".//*[@id='{element_id}']")
            if found is None:  # validated above; kept as a guard
                raise GitHubError(f"{filename} is missing element ID {element_id!r}")
            return found

        for element_id, text in values.items():
            set_text(element(element_id), text)
        for element_id, text in gaps.items():
            set_text(element(element_id), text)
        set_text(element(DESC_ID), description)

        serialised = etree.tostring(
            tree, encoding="UTF-8", xml_declaration=True, pretty_print=False
        )
        if not serialised.endswith(b"\n"):
            serialised += b"\n"
        try:
            if (ROOT / filename).read_bytes() == serialised:
                continue
        except FileNotFoundError:
            pass
        (ROOT / filename).write_bytes(serialised)
        changed.append(filename)
    return changed


# --------------------------------------------------------------------- main
def main() -> int:
    username = (os.environ.get("USER_NAME") or DEFAULT_USER_NAME).strip() or DEFAULT_USER_NAME
    token = (os.environ.get("ACCESS_TOKEN") or "").strip()
    birth_date = (os.environ.get("BIRTH_DATE") or "").strip() or None

    if not token:
        log(
            "error: ACCESS_TOKEN is not set. Create a GitHub token with the "
            "'repo' and 'read:user' scopes (add 'read:org' for organization "
            "repositories), then set it in the environment or in the "
            "ACCESS_TOKEN repository secret."
        )
        return 1

    log(f"GitHub stats for {username}")
    started = time.perf_counter()
    API_CALLS["count"] = 0
    try:
        stats = collect_stats(token, username, birth_date)
        changed = update_svgs(stats, username)
    except GitHubError as exc:
        log(f"error: {exc}")
        log("No SVG files were changed. Completed cache entries are kept.")
        return 1

    log(
        f"  repos: {stats['repos']:,} (contributed: {stats['contributed']:,}) · "
        f"stars: {stats['stars']:,} · commits: {stats['commits']:,} · "
        f"contributions: {stats['contributions']:,} · "
        f"followers: {stats['followers']:,}"
    )
    log(
        f"  lines of code: {stats['loc_total']:,} "
        f"(+{stats['loc_add']:,} / -{stats['loc_del']:,}) · uptime: {stats['uptime']}"
    )
    log(
        f"  history cache: {stats['unchanged']} unchanged, {stats['refreshed']} refreshed · "
        f"GraphQL calls: {API_CALLS['count']} · {time.perf_counter() - started:.1f}s"
    )
    if changed:
        log(f"Updated: {', '.join(changed)}")
    else:
        log("No SVG changes needed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
