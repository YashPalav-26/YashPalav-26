# How the numbers are computed

Every figure on this profile comes from the GitHub API, fetched by
[`scripts/generate_profile.py`](../scripts/generate_profile.py), reduced to one
snapshot in [`data/stats.json`](../data/stats.json), and rendered into the SVG
cards without any further arithmetic. Nothing is estimated, extrapolated or
typed in by hand.

## Where the data comes from

| Data | Endpoint | Used for |
| :-- | :-- | :-- |
| `user`, `followers`, `createdAt` | GraphQL `user(login:)` | followers, account age |
| `contributionsCollection` | GraphQL `user.contributionsCollection` | contribution calendar, 12-month totals, commit breakdown |
| `repositories` (paginated, 100 per page) | GraphQL `user.repositories` | repositories, stars, languages, push dates |
| Per-repository contributor statistics | REST `GET /repos/{owner}/{repo}/stats/contributors` | commits, lines added, lines deleted |

The GraphQL queries only ask for `privacy: PUBLIC`, `isFork: false` and
`ownerAffiliations: [OWNER]`, so forks and other people's repositories never
leak into the headline numbers.

## Metric definitions

| Card figure | Calculation | Caveats |
| :-- | :-- | :-- |
| **Commits** | Sum of the account's commits in GitHub's per-repository contributor statistics across owned public, non-fork repositories. | Default branch only. Commits whose author e-mail is not linked to the GitHub account are not attributed to it. Merge commits are handled by GitHub's own statistics. |
| **Lines of code** | `sum(additions) − sum(deletions)` from the same contributor statistics. The caption shows the gross `+added / −deleted` totals. | This is churn over the history of the default branch — a line added and later deleted counts in both numbers — not the size of the current files. |
| **Stars** | Sum of `stargazerCount` across owned public, non-fork repositories. | Stars given to other people's repositories are not counted. |
| **Repositories** | Count of owned public, non-fork repositories. | Forks and private repositories are excluded (at the time of writing the profile shows 22 public repositories including one fork). |
| **Followers** | `followers.totalCount`. | — |
| **Contributions · 1Y** | `contributionCalendar.totalContributions` over the trailing 12 months. | Includes commits, pull requests, issues and reviews as GitHub defines contributions. With the default Actions token this is public activity only; see *Private activity* below. |
| **Active days · 1Y** | Number of calendar days with at least one contribution, out of the days in the calendar window. | — |
| **Pull requests · 1Y** | `totalPullRequestContributions`. | Pull requests opened in the window, not merged count. |
| **Repos committed to · 1Y** | `totalRepositoriesWithContributedCommits`. | — |
| **Language spectrum** | GitHub's linguist byte counts per repository, summed per language across owned public repositories; share = language bytes ÷ all bytes. | Reported as *share of bytes*, not lines. The top four languages are drawn individually; the rest are grouped as *Other*. |
| **Contribution heatmap** | One square per day from `contributionCalendar`. Intensity uses quantiles of the active days (40th / 70th / 90th percentile) mapped to five levels. | Quantiles keep quiet months visible; squares are not on a linear colour scale. |
| **Current streak** | Consecutive days with at least one contribution ending on the last day of the calendar (today, UTC). | If today has no contributions yet, the current streak is 0. |
| **Longest streak** | Longest run of consecutive days with at least one contribution inside the 12-month window. | — |
| **Where the commits went** | `commitContributionsByRepository` for the trailing 12 months, limited to the public repositories present in the snapshot. Commits to other public repositories are aggregated as *other public repos*; no other repository is ever named. | Private repositories are never listed by name. |
| **Busiest day** (snapshot only) | Calendar day with the highest contribution count. | Stored in `data/stats.json` for reference. |

## Private activity

The workflow defaults to the built-in `secrets.GITHUB_TOKEN`, which can only see
public data. If an optional `PROFILE_TOKEN` secret (a token that belongs to the
account) is configured, GitHub may include private contributions in the
contribution totals and calendar. Repository-level figures — commits, lines of
code, languages, the commit breakdown — always stay limited to public
repositories.

## When GitHub cannot provide a value

Nothing is guessed. For every repository the generator records a status:

* `ok` — statistics fetched successfully.
* `stale` — the refresh failed, so the last cached figures are reused (reported in the run log and in `stale_repos`).
* `unavailable` — no statistics could be fetched and nothing was cached. The repository is excluded from the commit and line totals, listed in `excluded_repos`, and the telemetry card shows a footnote saying so.

If the whole run fails (no network, invalid token, rate limit) the script exits
with an error before writing anything, so the previously committed graphics stay
in place.

## Reproducibility

* `data/stats.json` is the complete input to the renderers. `python scripts/generate_profile.py --offline` rebuilds every SVG and README block from it without touching the network.
* Rendering is deterministic: no clocks and no randomness reach the SVG. An unchanged snapshot produces byte-identical output, which is why the daily workflow only commits when a statistic actually moved.
* `generated_at` in `data/stats.json` changes only when the measured data changes.
* `data/cache.json` stores each repository's contributor statistics keyed by a fingerprint of its `pushedAt` date and disk size, so the expensive REST call is only repeated for repositories that were pushed to. `--refresh` ignores the cache.
