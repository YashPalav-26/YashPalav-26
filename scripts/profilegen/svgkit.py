"""Small, dependency-free helpers for building clean GitHub-safe SVG.

Only static SVG 1.1 + inline CSS is emitted: no scripts, no external
resources, no animation.  Every document carries ``role="img"`` plus a
``<title>`` and ``<desc>`` that spell out the numbers for screen readers.
"""

from __future__ import annotations

from html import escape

FONT_SANS = (
    "Inter, 'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', "
    "Helvetica, Arial, sans-serif"
)
FONT_MONO = (
    "ui-monospace, 'Cascadia Mono', 'Cascadia Code', 'SF Mono', Menlo, Consolas, "
    "'Liberation Mono', 'Courier New', monospace"
)


# ------------------------------------------------------------------ numbers
def num(value: float, places: int = 2) -> str:
    """Compact, deterministic number formatting for SVG attributes."""
    if isinstance(value, int):
        return str(value)
    text = f"{value:.{places}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def fmt_int(value: int | float) -> str:
    return f"{int(round(value)):,}"


def fmt_compact(value: int) -> str:
    """1,945 -> 1,945; 204989 -> 204,989 (kept exact, never rounded to 'k')."""
    return fmt_int(value)


def esc(value) -> str:
    return escape(str(value), quote=True)


def text_width(text: str, size: float, *, mono: bool = False, weight: int = 400, spacing: float = 0.0) -> float:
    """Rough advance width used only for layout decisions (with slack)."""
    if mono:
        width = len(text) * size * 0.602
    else:
        wide = set("MWQOGC@#%&")
        narrow = set("iljtfrI.,:;'|!()[]·-")
        total = 0.0
        for char in text:
            if char in wide:
                total += 0.8
            elif char in narrow:
                total += 0.31
            elif char == " ":
                total += 0.26
            elif char.isupper():
                total += 0.66
            elif char.isdigit():
                total += 0.6
            else:
                total += 0.53
        if weight >= 600:
            total *= 1.04
        width = total * size
    if spacing and len(text) > 1:
        width += (len(text) - 1) * spacing
    return width


def truncate(text: str, size: float, max_width: float, *, mono: bool = False, weight: int = 400) -> str:
    if text_width(text, size, mono=mono, weight=weight) <= max_width:
        return text
    ellipsis = "…"
    clipped = text
    while clipped and text_width(clipped + ellipsis, size, mono=mono, weight=weight) > max_width:
        clipped = clipped[:-1]
    return (clipped.rstrip() + ellipsis) if clipped else ellipsis


# ------------------------------------------------------------------- canvas
class Svg:
    """Accumulates SVG elements and renders a complete, well-formed document."""

    def __init__(self, width: int, height: int, *, title: str, desc: str):
        self.width = int(width)
        self.height = int(height)
        self.title = title
        self.desc = desc
        self.defs: list[str] = []
        self.body: list[str] = []
        self.css: list[str] = []

    # -- document level ----------------------------------------------------
    def define(self, snippet: str) -> None:
        self.defs.append(snippet)

    def rule(self, css: str) -> None:
        self.css.append(css)

    def add(self, snippet: str) -> None:
        self.body.append(snippet)

    def render(self) -> str:
        css = []
        css.append(f".s{{font-family:{FONT_SANS}}}")
        css.append(f".m{{font-family:{FONT_MONO}}}")
        css.append("text{font-variant-numeric:tabular-nums}")
        css.extend(self.css)
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            (
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
                f'viewBox="0 0 {self.width} {self.height}" role="img" aria-labelledby="svg-title svg-desc">'
            ),
            f'  <title id="svg-title">{esc(self.title)}</title>',
            f'  <desc id="svg-desc">{esc(self.desc)}</desc>',
            "  <style>",
            *(f"    {line}" for line in css),
            "  </style>",
        ]
        if self.defs:
            lines.append("  <defs>")
            lines.extend(f"    {snippet}" for snippet in self.defs)
            lines.append("  </defs>")
        lines.extend(f"  {snippet}" for snippet in self.body)
        lines.append("</svg>")
        return "\n".join(lines) + "\n"

    # -- primitives ----------------------------------------------------------
    def rect(self, x, y, w, h, *, fill, rx=0, stroke=None, stroke_width=1, opacity=None, extra="") -> None:
        parts = [
            f'x="{num(x)}"', f'y="{num(y)}"', f'width="{num(w)}"', f'height="{num(h)}"',
            f'fill="{fill}"',
        ]
        if rx:
            parts.append(f'rx="{num(rx)}"')
        if stroke:
            parts.append(f'stroke="{stroke}"')
            parts.append(f'stroke-width="{num(stroke_width)}"')
        if opacity is not None:
            parts.append(f'opacity="{num(opacity)}"')
        if extra:
            parts.append(extra)
        self.add(f"<rect {' '.join(parts)}/>")

    def circle(self, cx, cy, r, *, fill, opacity=None, extra="") -> None:
        parts = [f'cx="{num(cx)}"', f'cy="{num(cy)}"', f'r="{num(r)}"', f'fill="{fill}"']
        if opacity is not None:
            parts.append(f'opacity="{num(opacity)}"')
        if extra:
            parts.append(extra)
        self.add(f"<circle {' '.join(parts)}/>")

    def line(self, x1, y1, x2, y2, *, stroke, width=1, opacity=None, dash=None, cap=None) -> None:
        parts = [
            f'x1="{num(x1)}"', f'y1="{num(y1)}"', f'x2="{num(x2)}"', f'y2="{num(y2)}"',
            f'stroke="{stroke}"', f'stroke-width="{num(width)}"',
        ]
        if opacity is not None:
            parts.append(f'opacity="{num(opacity)}"')
        if dash:
            parts.append(f'stroke-dasharray="{dash}"')
        if cap:
            parts.append(f'stroke-linecap="{cap}"')
        self.add(f"<line {' '.join(parts)}/>")

    def path(self, d, *, fill="none", stroke=None, width=None, opacity=None, cap=None, join=None, extra="") -> None:
        parts = [f'd="{d}"', f'fill="{fill}"']
        if stroke:
            parts.append(f'stroke="{stroke}"')
        if width is not None:
            parts.append(f'stroke-width="{num(width)}"')
        if opacity is not None:
            parts.append(f'opacity="{num(opacity)}"')
        if cap:
            parts.append(f'stroke-linecap="{cap}"')
        if join:
            parts.append(f'stroke-linejoin="{join}"')
        if extra:
            parts.append(extra)
        self.add(f"<path {' '.join(parts)}/>")

    def text(
        self,
        x,
        y,
        content,
        *,
        size=13,
        fill="#000000",
        weight=400,
        mono=False,
        anchor="start",
        spacing=None,
        opacity=None,
        raw=False,
        extra="",
    ) -> None:
        """Add a single text element.

        ``raw`` lets callers pass pre-escaped text with inline ``<tspan>``s.
        """
        cls = ' class="m"' if mono else ' class="s"'
        parts = [
            f'x="{num(x)}"', f'y="{num(y)}"', cls,
            f'font-size="{num(size)}"', f'font-weight="{weight}"', f'fill="{fill}"',
        ]
        if anchor != "start":
            parts.append(f'text-anchor="{anchor}"')
        if spacing:
            parts.append(f'letter-spacing="{num(spacing)}"')
        if opacity is not None:
            parts.append(f'opacity="{num(opacity)}"')
        if extra:
            parts.append(extra)
        payload = content if raw else esc(content)
        self.add(f"<text {' '.join(parts)}>{payload}</text>")

    def tick_label(self, x, y, label, theme, *, fill=None, size=10.5, spacing=1.9, tick=True):
        """Signature section label: a short amber tick followed by tracked mono caps."""
        if tick:
            self.rect(x, y - size * 0.92, 2.6, size * 1.05, fill=theme["amber"], rx=1.3)
            x += 10.5
        self.text(x, y, label, size=size, fill=fill or theme["text3"], weight=600, mono=True, spacing=spacing)
        return x + text_width(label, size, mono=True, weight=600, spacing=spacing)
