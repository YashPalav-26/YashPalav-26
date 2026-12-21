"""Editorial and identity configuration.

Everything hand-written that the generator needs lives here, so the SVG
renderers never hard-code personal details.
"""

USERNAME = "YashPalav-26"
BRANCH = "main"
RAW_BASE = f"https://raw.githubusercontent.com/{USERNAME}/{USERNAME}/{BRANCH}"

IDENTITY = {
    "name": "Yash Palav",
    "handle": "@YashPalav-26",
    "role": "Full-Stack Developer",
    "location": "Mumbai, Maharashtra, India",
    "timezone": "UTC+5:30",
    "tagline": "Local-first web apps, with backends that hold up.",
    "stack_line": "TYPESCRIPT · REACT · JAVA · SPRING BOOT · NODE · MYSQL",
    "status": "OPEN TO WORK",
}

# Repositories whose live GitHub metadata is injected into README.md between
# the matching markers:
#     <!-- live:fluid-deck --> ...generated... <!-- /live:fluid-deck -->
# Missing markers are skipped with a warning, never treated as an error.
LIVE_REPOS = ("fluid-deck", "medbook")

# Files written by the generator (relative to the repository root).
GENERATED_SVGS = (
    "assets/banner-dark.svg",
    "assets/banner-light.svg",
    "assets/telemetry-dark.svg",
    "assets/telemetry-light.svg",
    "assets/activity-dark.svg",
    "assets/activity-light.svg",
)

# The two themes every SVG is rendered in.  "dark" is the night-shift palette
# the pixel desk banner used to use; "light" is its daylight counterpart.
THEMES = ("dark", "light")
