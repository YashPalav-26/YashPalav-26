"""Collect raw GitHub data and reduce it to one deterministic snapshot.

The snapshot (``data/stats.json``) is the single input to every SVG renderer,
so the graphics can always be re-created offline with ``--offline``.

Nothing in here invents, estimates, or extrapolates a number.  When GitHub
cannot provide a value the repository is marked and excluded, and the
snapshot records that in ``excluded_repos``.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .github_api import GitHubClient, GitHubError

SNAPSHOT_SCHEMA = 1
CACHE_SCHEMA = 1

PROFILE_QUERY = """
query Profile($login: String!) {
  user(login: $login) {
    id
    login
    name
    createdAt
    location
    websiteUrl
    followers { totalCount }
    following { totalCount }
    contributionsCollection {
      totalCommitContributions
      totalIssueContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalRepositoriesWithContributedCommits
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
      commitContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner }
        contributions { totalCount }
      }
    }
  }
}
"""

REPOSITORIES_QUERY = """
query Repositories($login: String!, $cursor: String) {
  user(login: $login) {
    repositories(first: 100, after: $cursor, ownerAffiliations: [OWNER], privacy: PUBLIC, isFork: false, orderBy: {field: PUSHED_AT, direction: DESC}) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        nameWithOwner
        description
        url
        homepageUrl
        stargazerCount
        forkCount
        createdAt
        pushedAt
        diskUsage
        primaryLanguage { name }
        languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name } }
        }
      }
    }
  }
}
"""

NOTES = [
    "Repository, star, follower and language figures cover public, non-fork repositories owned by the account.",
    "Commit and line-of-code totals come from GitHub's per-repository contributor statistics for the default branch, counting only commits linked to the account.",
    "Line counts are the sum of added and deleted lines across a repository's history (churn), not the size of the current files.",
    "Contribution totals and the calendar cover the trailing 12 months reported by GitHub. With a personal token that sees private work they can include private contributions.",
]


# --------------------------------------------------------------------- helpers
def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def _serialise(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


def json_would_change(path: Path, data: dict) -> bool:
    """True when writing ``data`` would actually change the file on disk."""
    try:
        return path.read_text(encoding="utf-8") != _serialise(data)
    except FileNotFoundError:
        return True


def write_json_if_changed(path: Path, data: dict) -> bool:
    """Write ``data`` only when its canonical JSON differs from what is on disk."""
    if not json_would_change(path, data):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_serialise(data), encoding="utf-8", newline="\n")
    return True


def _snapshot_payload(snapshot: dict) -> dict:
    return {k: v for k, v in snapshot.items() if k != "generated_at"}


def snapshot_would_change(path: Path, snapshot: dict) -> bool:
    """Compare snapshots ignoring ``generated_at`` (the only volatile field)."""
    existing = load_json(path)
    if existing is None:
        return True
    return _snapshot_payload(existing) != _snapshot_payload(snapshot)


def save_snapshot_if_changed(path: Path, snapshot: dict) -> bool:
    """Write the snapshot unless its payload is identical to the stored one.

    ``generated_at`` is ignored in the comparison and the previous timestamp is
    kept when nothing changed, so an unchanged day produces no git diff.
    """
    if not snapshot_would_change(path, snapshot):
        return False
    return write_json_if_changed(path, snapshot)


def load_snapshot(path: Path) -> dict:
    snapshot = load_json(path)
    if snapshot is None:
        raise GitHubError(f"No snapshot at {path}. Run online once (or restore the file) before using --offline.")
    if snapshot.get("schema") != SNAPSHOT_SCHEMA:
        raise GitHubError(f"Unsupported snapshot schema {snapshot.get('schema')!r} in {path}")
    return snapshot


# ------------------------------------------------------------------ cache I/O
def load_cache(path: Path, username: str) -> dict:
    cache = load_json(path)
    if not cache or cache.get("version") != CACHE_SCHEMA or cache.get("username") != username:
        return {"version": CACHE_SCHEMA, "username": username, "repositories": {}}
    cache.setdefault("repositories", {})
    return cache


# ------------------------------------------------------------------- fetching
def _fetch_repositories(client: GitHubClient, username: str) -> list[dict]:
    repositories: list[dict] = []
    cursor: str | None = None
    total_count: int | None = None
    while True:
        data = client.graphql(REPOSITORIES_QUERY, {"login": username, "cursor": cursor})
        connections = data["user"]["repositories"]
        total_count = connections["totalCount"]
        for node in connections["nodes"]:
            repositories.append(node)
        page = connections["pageInfo"]
        if not page["hasNextPage"]:
            break
        cursor = page["endCursor"]
    if total_count is not None and len(repositories) != total_count:
        # Pagination is expected to return everything; note it rather than guess.
        raise GitHubError(f"Repository pagination returned {len(repositories)} of {total_count} repositories")
    return repositories


def _fetch_repo_contributions(client: GitHubClient, full_name: str, login: str) -> dict:
    """Contributor statistics for one repository from the REST API."""
    stats = client.rest_get(f"/repos/{full_name}/stats/contributors")
    if not stats:
        return {"commits": 0, "additions": 0, "deletions": 0}
    wanted = login.lower()
    for contributor in stats:
        author = contributor.get("author") or {}
        if str(author.get("login", "")).lower() == wanted:
            additions = sum(week.get("a", 0) for week in contributor.get("weeks", []))
            deletions = sum(week.get("d", 0) for week in contributor.get("weeks", []))
            return {
                "commits": int(contributor.get("total", 0)),
                "additions": int(additions),
                "deletions": int(deletions),
            }
    return {"commits": 0, "additions": 0, "deletions": 0}


def _repo_contribution_stats(client, repositories, cache, username, refresh, log):
    """Per-repository commits / additions / deletions, cached by repo fingerprint."""
    entries: dict[str, dict] = {}
    stats_cache = cache["repositories"]
    requests = 0
    for index, repo in enumerate(repositories, 1):
        name = repo["name"]
        full_name = repo["nameWithOwner"]
        fingerprint = f"{repo.get('pushedAt') or ''}|{repo.get('diskUsage') or 0}"
        cached = stats_cache.get(name)
        if not refresh and cached and cached.get("fingerprint") == fingerprint and cached.get("status") == "ok":
            entries[name] = dict(cached)
            continue
        try:
            log(f"  [{index:>2}/{len(repositories)}] stats {full_name}")
            fetched = _fetch_repo_contributions(client, full_name, username)
            requests += 1
            entries[name] = {"fingerprint": fingerprint, **fetched, "status": "ok"}
        except GitHubError as error:
            requests += 1
            if cached and cached.get("status") == "ok":
                log(f"      ! {full_name}: {error} (using cached figures)")
                entries[name] = {**cached, "fingerprint": fingerprint, "status": "stale"}
            else:
                log(f"      ! {full_name}: {error} (excluded from totals)")
                entries[name] = {"fingerprint": fingerprint, "commits": 0, "additions": 0, "deletions": 0, "status": "unavailable"}
    # keep only repositories that still exist, so the cache never grows forever
    stats_cache.clear()
    stats_cache.update(entries)
    return entries, requests


# ------------------------------------------------------------------ reductions
def _percentile(sorted_values: list[int], fraction: float) -> int:
    if not sorted_values:
        return 0
    index = min(len(sorted_values) - 1, int(len(sorted_values) * fraction))
    return sorted_values[index]


def contribution_levels(counts: list[int]) -> list[int]:
    """Map daily counts to 5 heat levels using quantiles of the active days."""
    active = sorted(c for c in counts if c > 0)
    if not active:
        return [1 if c > 0 else 0 for c in counts]
    t1 = max(1, _percentile(active, 0.40))
    t2 = max(t1, _percentile(active, 0.70))
    t3 = max(t2, _percentile(active, 0.90))
    levels = []
    for count in counts:
        if count <= 0:
            levels.append(0)
        elif count <= t1:
            levels.append(1)
        elif count <= t2:
            levels.append(2)
        elif count <= t3:
            levels.append(3)
        else:
            levels.append(4)
    return levels


def _streaks(counts: list[int]) -> tuple[int, int]:
    longest = run = 0
    for count in counts:
        run = run + 1 if count > 0 else 0
        longest = max(longest, run)
    current = 0
    for count in reversed(counts):
        if count > 0:
            current += 1
        else:
            break
    return current, longest


def build_snapshot(client: GitHubClient, *, username: str, cache: dict, refresh: bool = False, log=print):
    """Fetch everything from GitHub and return ``(snapshot, api_requests)``."""
    requests = 0
    data = client.graphql(PROFILE_QUERY, {"login": username})
    requests += 1
    user = data.get("user")
    if not user:
        raise GitHubError(f"GitHub user {username!r} was not found")

    repositories = _fetch_repositories(client, username)
    requests += 1
    log(f"  repositories: {len(repositories)} public, non-fork")

    stats, stat_requests = _repo_contribution_stats(client, repositories, cache, username, refresh, log)
    requests += stat_requests

    collection = user["contributionsCollection"]
    calendar = collection["contributionCalendar"]
    days = [day for week in calendar["weeks"] for day in week["contributionDays"]]
    dates = [day["date"] for day in days]
    counts = [int(day["contributionCount"]) for day in days]

    excluded = sorted(name for name, entry in stats.items() if entry["status"] == "unavailable")
    stale = sorted(name for name, entry in stats.items() if entry["status"] == "stale")

    commits_total = sum(entry["commits"] for entry in stats.values())
    additions_total = sum(entry["additions"] for entry in stats.values())
    deletions_total = sum(entry["deletions"] for entry in stats.values())

    stars_total = sum(int(repo.get("stargazerCount") or 0) for repo in repositories)
    forks_total = sum(int(repo.get("forkCount") or 0) for repo in repositories)

    language_bytes: dict[str, int] = {}
    for repo in repositories:
        for edge in (repo.get("languages") or {}).get("edges", []):
            language = edge["node"]["name"]
            language_bytes[language] = language_bytes.get(language, 0) + int(edge["size"])
    language_total = sum(language_bytes.values()) or 1
    languages = [
        {"name": name, "bytes": size, "share": round(size * 100.0 / language_total, 2)}
        for name, size in sorted(language_bytes.items(), key=lambda item: (-item[1], item[0]))
    ]

    current_streak, longest_streak = _streaks(counts)
    busiest = {"date": None, "count": 0}
    for date, count in zip(dates, counts):
        if count > busiest["count"]:
            busiest = {"date": date, "count": count}

    public_full_names = {repo["nameWithOwner"] for repo in repositories}
    own_breakdown = []
    other_commits = 0
    for item in collection.get("commitContributionsByRepository", []):
        full_name = item["repository"]["nameWithOwner"]
        commits = int(item["contributions"]["totalCount"])
        if full_name in public_full_names:
            own_breakdown.append({"repo": full_name.split("/", 1)[1], "full_name": full_name, "commits": commits})
        else:
            # repositories outside the public owned set are aggregated, never named
            other_commits += commits
    own_breakdown.sort(key=lambda item: (-item["commits"], item["repo"]))
    if other_commits > 0:
        own_breakdown.append({"repo": "other public repos", "full_name": None, "commits": other_commits})

    repository_rows = []
    for repo in repositories:
        entry = stats[repo["name"]]
        repository_rows.append(
            {
                "name": repo["name"],
                "full_name": repo["nameWithOwner"],
                "description": repo.get("description"),
                "url": repo["url"],
                "homepage": repo.get("homepageUrl") or "",
                "stars": int(repo.get("stargazerCount") or 0),
                "forks": int(repo.get("forkCount") or 0),
                "language": (repo.get("primaryLanguage") or {}).get("name"),
                "created_at": repo.get("createdAt"),
                "pushed_at": repo.get("pushedAt"),
                "disk_usage_kb": int(repo.get("diskUsage") or 0),
                "commits_by_me": entry["commits"],
                "additions": entry["additions"],
                "deletions": entry["deletions"],
                "stats": entry["status"],
            }
        )

    snapshot = {
        "schema": SNAPSHOT_SCHEMA,
        "username": username,
        "source": "github-api",
        "generated_at": _iso_now(),
        "profile": {
            "id": user["id"],
            "login": user["login"],
            "name": user.get("name"),
            "created_at": user["createdAt"],
            "location": user.get("location"),
            "website": user.get("websiteUrl"),
            "followers": int(user["followers"]["totalCount"]),
            "following": int(user["following"]["totalCount"]),
        },
        "metrics": {
            "public_repos": len(repositories),
            "total_stars": stars_total,
            "total_forks": forks_total,
            "followers": int(user["followers"]["totalCount"]),
            "commits": commits_total,
            "loc_additions": additions_total,
            "loc_deletions": deletions_total,
            "loc_net": additions_total - deletions_total,
            "contributions_12mo": int(calendar["totalContributions"]),
            "active_days_12mo": sum(1 for count in counts if count > 0),
            "calendar_days": len(counts),
            "pull_requests_12mo": int(collection["totalPullRequestContributions"]),
            "issues_12mo": int(collection["totalIssueContributions"]),
            "repos_contributed_12mo": int(collection["totalRepositoriesWithContributedCommits"]),
            "current_streak": current_streak,
            "longest_streak": longest_streak,
            "busiest_day": busiest,
            "max_day": max(counts) if counts else 0,
        },
        "languages": languages,
        "calendar": {
            "start": dates[0] if dates else None,
            "end": dates[-1] if dates else None,
            "counts": counts,
            "levels": contribution_levels(counts),
        },
        "commit_breakdown_12mo": own_breakdown,
        "repositories": repository_rows,
        "excluded_repos": excluded,
        "stale_repos": stale,
        "notes": NOTES,
    }
    return snapshot, requests


def offline_snapshot(path: Path) -> dict:
    snapshot = load_snapshot(path)
    snapshot = dict(snapshot)
    snapshot["source"] = "offline"
    return snapshot


def readme_live_data(snapshot: dict) -> dict[str, dict]:
    """Index repositories by name for README live-metadata blocks."""
    return {row["name"]: row for row in snapshot.get("repositories", [])}

