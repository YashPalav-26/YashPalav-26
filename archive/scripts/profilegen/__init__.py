"""Generate the SVG graphics and live README blocks for YashPalav-26/YashPalav-26.

Pipeline:  GitHub API -> snapshot (data/stats.json) -> SVG renders (assets/*.svg)
           -> README live-metadata blocks.

Only the Python standard library is used.
"""

__version__ = "1.0.0"
