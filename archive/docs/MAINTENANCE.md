# Maintaining the profile

## Repository layout

```
README.md                      hand-written profile; live metadata lines are injected
assets/
  banner-{dark,light}.svg      identity banner + weekly contribution signal
  telemetry-{dark,light}.svg   headline metrics + language spectrum
  activity-{dark,light}.svg    contribution heatmap, streaks, top repositories
data/
  stats.json                   last snapshot (the only input to the renderers)
  cache.json                   per-repository contributor-stats cache
scripts/
  generate_profile.py          CLI entry point
  profilegen/
    config.py                  identity, links, live README blocks
    github_api.py              REST + GraphQL client (retries, 202 polling, rate limits)
    snapshot.py                fetch + reduce to data/stats.json
    themes.py                  colour tokens for both themes
    svgkit.py                  small SVG helpers
    render.py                  the three renderers
    readme_sync.py             README live-block substitution
docs/
  METRICS.md                   how every number is computed
  MAINTENANCE.md               this file
.github/workflows/
  profile.yml                  scheduled generation + validation + commit
```

Everything is Python 3.10+ standard library — there is nothing to `pip install`.

## Local usage

```bash
# one-off online run (any token that can read public data)
export GITHUB_TOKEN=$(gh auth token)     # or a personal access token
python scripts/generate_profile.py

# re-render from data/stats.json without any network call
python scripts/generate_profile.py --offline

# ignore the per-repository stats cache and re-fetch every repository
python scripts/generate_profile.py --refresh

# show what would change without writing anything
python scripts/generate_profile.py --dry-run

# verify SVG XML, accessibility nodes, snapshot and README references
python scripts/generate_profile.py --validate
```

To preview the graphics the way GitHub renders them, run any static server in
the repository root (`python -m http.server`) and open the SVGs directly, or
paste the README into a local Markdown preview that supports
`prefers-color-scheme` (both themes are separate files).

## GitHub Actions

`.github/workflows/profile.yml` runs:

* **Daily at 02:30 UTC** (08:00 IST) on a schedule.
* **Manually** via *Actions → Refresh profile graphics → Run workflow*. Tick
  *refresh* to bypass the stats cache.
* **On push** to `main` that touches `scripts/**` or the workflow itself.

The job checks out the repository, runs the generator, runs `--validate`, and
commits `README.md`, `assets/` and `data/` **only if something changed**. If no
statistic moved there is no diff and no commit. Permissions are limited to
`contents: write`, and a `concurrency` group keeps two refreshes from overlapping.

### Secrets

| Secret | Required | Purpose |
| :-- | :-- | :-- |
| `GITHUB_TOKEN` | no (built in) | Automatically provided by Actions. Reads public data and pushes the refresh commit. |
| `PROFILE_TOKEN` | optional | Fine-grained personal access token for the same account. When present, it is used instead of the default token and can include private contributions in the contribution totals. |

Set the optional token with the GitHub CLI or under *Settings → Secrets and
variables → Actions*:

```bash
gh secret set PROFILE_TOKEN --repo YashPalav-26/YashPalav-26
```

Never commit a token. The generator reads `GITHUB_TOKEN` / `GH_TOKEN` from the
environment only and never writes it to disk.

## What is hand-written vs generated

* **Hand-written:** `README.md` prose, the Stack table, project cards, `config.py` identity strings, colour tokens in `themes.py`, metric documentation.
* **Generated:** the six SVGs in `assets/`, the lines between `<!-- live:repo -->` and `<!-- /live:repo -->` in `README.md`, `data/stats.json`, `data/cache.json`.

To add another repository to the project cards' live metadata, add it to
`LIVE_REPOS` in `scripts/profilegen/config.py` and wrap the line in `README.md`
with the matching markers:

```html
<!-- live:my-repo -->
<sub><code>TypeScript</code>  ·  ★ 3  ·  last push 1 Jan 2026</sub>
<!-- /live:my-repo -->
```

Missing markers or repositories are reported as warnings and skipped — they
never break a run.

## Editing the design

1. Change tokens in `scripts/profilegen/themes.py` (contrast-checked for both themes) or layout constants in `scripts/profilegen/render.py`.
2. Run `python scripts/generate_profile.py --offline` to re-render from the existing snapshot.
3. Run `python scripts/generate_profile.py --validate`.
4. Commit the regenerated SVGs together with the script change.

## Troubleshooting

* **`stats/contributors` returns 202** — GitHub computes these on demand. The client polls with backoff; if it still cannot get them the repository is marked `unavailable`/`stale` and reported, never silently zeroed.
* **Rate limits** — short waits (`Retry-After`, or a reset within 75 s) are slept through; longer ones abort the run cleanly without touching committed files.
* **Nothing committed although the run succeeded** — that is expected: the graphics are deterministic, so identical statistics produce identical files.
