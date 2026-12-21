"""SVG renderers for the profile graphics.

Three self-contained cards, each rendered in a dark and a light theme from one
snapshot:

* ``banner``    - identity banner with a sparkline of real weekly contributions
* ``telemetry`` - headline GitHub metrics and the language spectrum
* ``activity``  - 52-week contribution heatmap, streaks and where commits went

Rendering is a pure function of the snapshot: no clocks, no randomness, so an
unchanged snapshot always produces byte-identical SVG.
"""

from __future__ import annotations

from datetime import date, timedelta

from .config import IDENTITY
from .svgkit import Svg, esc, fmt_int, num, text_width, truncate
from .themes import get_theme

MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ------------------------------------------------------------------ helpers
def _plural(count: int, word: str, plural: str | None = None) -> str:
    if count == 1:
        return f"{fmt_int(count)} {word}"
    return f"{fmt_int(count)} {plural or word + 's'}"


def _calendar_weeks(calendar: dict) -> list[list[int | None]]:
    """Group the flat daily counts into Sunday-first week columns."""
    counts = calendar.get("counts") or []
    if not counts or not calendar.get("start"):
        return []
    start = date.fromisoformat(calendar["start"])
    lead = (start.weekday() + 1) % 7  # Sunday = 0
    cells: list[int | None] = [None] * lead + list(counts)
    return [cells[i : i + 7] for i in range(0, len(cells), 7)]


def _month_label(iso: str | None) -> str:
    if not iso:
        return "—"
    parsed = date.fromisoformat(iso)
    return f"{MONTHS_SHORT[parsed.month - 1]} {parsed.year}"


def _since_label(iso: str | None) -> str:
    if not iso:
        return ""
    parsed = date.fromisoformat(iso[:10])
    return f"{MONTHS_SHORT[parsed.month - 1].upper()} {parsed.year}"


def _card(width: int, height: int, theme: dict, *, title: str, desc: str) -> Svg:
    svg = Svg(width, height, title=title, desc=desc)
    svg.define(f'<clipPath id="cardClip"><rect width="{width}" height="{height}" rx="20"/></clipPath>')
    svg.rect(0, 0, width, height, fill=theme["bg"], rx=20)
    return svg


def _card_border(svg: Svg, width: int, height: int, theme: dict) -> None:
    svg.add(
        f'<rect x="0.75" y="0.75" width="{num(width - 1.5)}" height="{num(height - 1.5)}" rx="19.25" '
        f'fill="none" stroke="{theme["line"]}" stroke-width="1.5"/>'
    )


def _pill(svg: Svg, x: float, y: float, text: str, theme: dict, *, dot: str | None = None) -> float:
    """Draw a hairline pill with optional status dot; returns its width."""
    size = 9.5
    spacing = 1.25
    label_w = text_width(text, size, mono=True, weight=600, spacing=spacing)
    pad_l = 12
    pad_r = 13
    dot_w = 9.5 if dot else 0
    width = pad_l + dot_w + label_w + pad_r
    height = 24
    svg.rect(x, y, width, height, fill=theme["bg2"], rx=12, stroke=theme["line"], stroke_width=1)
    cursor = x + pad_l
    if dot:
        svg.circle(cursor + 2.6, y + height / 2, 2.6, fill=dot)
        cursor += dot_w
    svg.text(cursor, y + height / 2 + size * 0.36, text, size=size, fill=theme["text2"], weight=600, mono=True, spacing=spacing)
    return width


# ------------------------------------------------------------------- banner
def render_banner(snapshot: dict, theme_name: str) -> str:
    theme = get_theme(theme_name)
    width, height = 960, 252
    metrics = snapshot["metrics"]
    open_to_work = IDENTITY.get("status", "")

    desc = (
        f"Banner for {IDENTITY['name']}, {IDENTITY['role']} in {IDENTITY['location']}. "
        f"{IDENTITY['tagline']} Status: {open_to_work.title()}. "
        f"Contribution signal for the trailing 52 weeks: {fmt_int(metrics['contributions_12mo'])} contributions "
        f"across {fmt_int(metrics['active_days_12mo'])} active days."
    )
    svg = _card(width, height, theme, title=f"{IDENTITY['name']} — {IDENTITY['role']}", desc=desc)

    svg.define(
        '<pattern id="dotGrid" width="18" height="18" patternUnits="userSpaceOnUse">'
        f'<circle cx="1.3" cy="1.3" r="1.1" fill="{theme["grid"]}"/></pattern>'
    )
    svg.define(
        '<linearGradient id="dotsFade" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#ffffff" stop-opacity="0"/>'
        '<stop offset="0.62" stop-color="#ffffff" stop-opacity="0.9"/>'
        '<stop offset="1" stop-color="#ffffff" stop-opacity="1"/></linearGradient>'
    )
    svg.define('<mask id="dotsMask" maskUnits="userSpaceOnUse"><rect width="960" height="252" fill="url(#dotsFade)"/></mask>')
    svg.define(
        '<radialGradient id="glow" cx="0.5" cy="0.5" r="0.5">'
        f'<stop offset="0" stop-color="{theme["glow"]}" stop-opacity="0.13"/>'
        f'<stop offset="1" stop-color="{theme["glow"]}" stop-opacity="0"/></radialGradient>'
    )
    # decorative background, clipped to the rounded card
    svg.add('<g clip-path="url(#cardClip)">')
    svg.add('<ellipse cx="716" cy="140" rx="300" ry="150" fill="url(#glow)"/>')
    svg.add('<rect width="960" height="252" fill="url(#dotGrid)" mask="url(#dotsMask)"/>')
    svg.add("</g>")
    _card_border(svg, width, height, theme)

    # ---- left: identity
    svg.tick_label(52, 64, IDENTITY["role"].upper(), theme, fill=theme["amber"], size=11, spacing=2.2)
    svg.text(50, 122, IDENTITY["name"], size=50, weight=700, fill=theme["text"], spacing=-1.2)
    location = f"{IDENTITY['location']} · {IDENTITY['timezone']}"
    svg.text(52, 154, location, size=14, fill=theme["text2"])
    svg.text(52, 188, IDENTITY["tagline"], size=15.5, weight=400, fill=theme["text"])
    svg.text(52, 222, IDENTITY["stack_line"], size=10.5, fill=theme["text3"], weight=500, mono=True, spacing=1.5)

    # ---- top right: status pill
    if open_to_work:
        size, spacing = 9.5, 1.25
        label_w = text_width(open_to_work, size, mono=True, weight=600, spacing=spacing)
        pill_w = 12 + 9.5 + label_w + 13
        _pill(svg, 916 - pill_w, 27, open_to_work, theme, dot=theme["mint"])

    # ---- right: contribution signal (one bar per week, trailing 52 weeks)
    x0, x1 = 524, 908
    chart_top, base = 90, 182
    svg.tick_label(x0, 66, "CONTRIBUTION SIGNAL", theme, size=10.5, spacing=1.6)
    svg.text(x1, 66, "WEEKLY · TRAILING 52 WEEKS", size=10.5, fill=theme["text3"], weight=600, mono=True, spacing=1.6, anchor="end")

    weeks = _calendar_weeks(snapshot.get("calendar", {}))
    series = [sum(day for day in week if day) for week in weeks] or [0]

    svg.line(x0, base, x1, base, stroke=theme["line"], width=1)

    count = len(series)
    slot = (x1 - x0) / count
    bar_w = max(2.6, slot - 3.1)
    peak_value = max(series) or 1
    for index, value in enumerate(series):
        bx = x0 + index * slot + (slot - bar_w) / 2
        if value <= 0:
            # a 2px mark keeps quiet weeks visible as part of the timeline
            svg.rect(round(bx, 2), round(base - 2, 2), round(bar_w, 2), 2, fill=theme["grid"], rx=1)
            continue
        # square-root heights so quiet weeks stay visible next to busy ones
        height = max(2.0, ((value / peak_value) ** 0.5) * (base - chart_top))
        svg.rect(
            round(bx, 2), round(base - height, 2), round(bar_w, 2), round(height, 2),
            fill=theme["mint"], rx=1.4, opacity=0.86,
        )
    caption = (
        f'<tspan fill="{theme["text"]}" font-weight="700">{fmt_int(metrics["contributions_12mo"])}</tspan>'
        f'<tspan fill="{theme["text2"]}"> contributions</tspan>'
        f'<tspan fill="{theme["text3"]}"> · </tspan>'
        f'<tspan fill="{theme["text"]}" font-weight="700">{fmt_int(metrics["active_days_12mo"])}</tspan>'
        f'<tspan fill="{theme["text2"]}"> active days</tspan>'
    )
    svg.text(x0, 214, caption, size=12, fill=theme["text2"], mono=True, raw=True)

    return svg.render()


# ---------------------------------------------------------------- telemetry
def render_telemetry(snapshot: dict, theme_name: str) -> str:
    theme = get_theme(theme_name)
    width = 960
    margin = 44
    content_w = width - margin * 2
    metrics = snapshot["metrics"]
    excluded = snapshot.get("excluded_repos") or []
    since = _since_label(snapshot.get("profile", {}).get("created_at"))

    height = 384 + (22 if excluded else 0)

    desc = (
        f"GitHub telemetry for {snapshot['username']}: "
        f"{fmt_int(metrics['commits'])} commits, {fmt_int(metrics['loc_net'])} net lines of code "
        f"({fmt_int(metrics['loc_additions'])} added, {fmt_int(metrics['loc_deletions'])} deleted), "
        f"{fmt_int(metrics['total_stars'])} stars on {fmt_int(metrics['public_repos'])} public repositories, "
        f"{fmt_int(metrics['followers'])} followers, {fmt_int(metrics['contributions_12mo'])} contributions, "
        f"{fmt_int(metrics['pull_requests_12mo'])} pull requests and {fmt_int(metrics['repos_contributed_12mo'])} "
        f"repositories with commits in the trailing year. Language shares: "
        + ", ".join(f"{item['name']} {item['share']:.1f}%" for item in snapshot["languages"][:6])
        + "."
    )
    svg = _card(width, height, theme, title=f"{IDENTITY['name']} — GitHub telemetry", desc=desc)
    _card_border(svg, width, height, theme)

    # ---- header
    svg.tick_label(margin, 52, "GITHUB TELEMETRY", theme)
    header_right = (
        f'<tspan fill="{theme["text2"]}">{esc(IDENTITY["handle"])}</tspan>'
        f'<tspan fill="{theme["text3"]}"> · ON GITHUB SINCE {esc(since)}</tspan>'
    )
    svg.text(width - margin, 52, header_right, size=10.5, fill=theme["text3"], weight=600, mono=True, spacing=1.4, anchor="end", raw=True)

    # ---- headline tiles
    tiles_y, tiles_h = 76, 116
    gap = 14
    tile_w = (content_w - gap * 3) / 4

    tiles = [
        (
            "COMMITS",
            fmt_int(metrics["commits"]),
            f'<tspan fill="{theme["text2"]}">authored on default branches</tspan>',
        ),
        (
            "LINES OF CODE",
            fmt_int(metrics["loc_net"]),
            (
                f'<tspan fill="{theme["mint"]}" font-weight="600">+{fmt_int(metrics["loc_additions"])}</tspan>'
                f'<tspan fill="{theme["text3"]}" dx="3">/</tspan>'
                f'<tspan fill="{theme["amber"]}" font-weight="600" dx="3">−{fmt_int(metrics["loc_deletions"])}</tspan>'
            ),
        ),
        (
            "STARS",
            fmt_int(metrics["total_stars"]),
            f'<tspan fill="{theme["text2"]}">on my repositories</tspan>',
        ),
        (
            "REPOSITORIES",
            fmt_int(metrics["public_repos"]),
            f'<tspan fill="{theme["text2"]}">public · forks excluded</tspan>',
        ),
    ]
    for index, (label, value, caption) in enumerate(tiles):
        x = margin + index * (tile_w + gap)
        svg.rect(round(x, 2), tiles_y, round(tile_w, 2), tiles_h, fill=theme["bg2"], rx=14, stroke=theme["line"], stroke_width=1)
        svg.text(x + 18, tiles_y + 31, label, size=10, fill=theme["text3"], weight=600, mono=True, spacing=1.4)
        value_size = 34.0
        inner_w = tile_w - 36
        if text_width(value, value_size, weight=700) > inner_w:
            # keep very large figures inside their tile
            value_size = max(18.0, round(value_size * inner_w / text_width(value, value_size, weight=700), 1))
        svg.text(x + 18, tiles_y + 77, value, size=value_size, fill=theme["text"], weight=700, spacing=-0.6)
        svg.text(x + 18, tiles_y + 100, caption, size=11.5, fill=theme["text2"], raw=True)

    # ---- secondary strip
    strip_y, strip_h = 206, 52
    svg.rect(margin, strip_y, content_w, strip_h, fill=theme["bg2"], rx=14, stroke=theme["line"], stroke_width=1)
    strip = [
        ("FOLLOWERS", fmt_int(metrics["followers"])),
        ("CONTRIBUTIONS · 1Y", fmt_int(metrics["contributions_12mo"])),
        ("PULL REQUESTS · 1Y", fmt_int(metrics["pull_requests_12mo"])),
        ("REPOS COMMITTED TO · 1Y", fmt_int(metrics["repos_contributed_12mo"])),
    ]
    cell_w = content_w / 4
    for index, (label, value) in enumerate(strip):
        x = margin + index * cell_w
        if index:
            svg.line(x, strip_y + 13, x, strip_y + strip_h - 13, stroke=theme["line"], width=1)
        svg.text(x + 18, strip_y + 21, label, size=9.5, fill=theme["text3"], weight=600, mono=True, spacing=1.3)
        svg.text(x + 18, strip_y + 43, value, size=17, fill=theme["text"], weight=650)

    # ---- language spectrum
    label_y = 294
    svg.tick_label(margin, label_y, "LANGUAGE SPECTRUM", theme)
    svg.text(
        width - margin, label_y, "SHARE OF BYTES · PUBLIC REPOSITORIES", size=9.5,
        fill=theme["text3"], weight=600, mono=True, spacing=1.3, anchor="end",
    )

    languages = snapshot.get("languages") or []
    total_bytes = sum(item["bytes"] for item in languages) or 1
    top = languages[:4]
    rest_bytes = sum(item["bytes"] for item in languages[4:])
    # widths come from raw byte counts so segments always fill the bar exactly
    segments = [(item["name"], item["bytes"], item["share"]) for item in top]
    if rest_bytes > 0:
        segments.append(("Other", rest_bytes, round(rest_bytes * 100.0 / total_bytes, 2)))

    bar_y, bar_h = 310, 10
    seg_gap = 2.5
    usable = content_w - seg_gap * (len(segments) - 1)
    cursor = margin
    for index, (name, size_bytes, share) in enumerate(segments):
        seg_w = usable * (size_bytes / total_bytes)
        svg.rect(round(cursor, 2), bar_y, round(seg_w, 2), bar_h, fill=theme["lang_palette"][index % len(theme["lang_palette"])], rx=3)
        cursor += seg_w + seg_gap

    legend_y = 350
    palette = theme["lang_palette"]
    column_w = content_w / max(1, len(segments))
    for index, (name, size_bytes, share) in enumerate(segments):
        lx = margin + index * column_w
        svg.circle(lx + 4, legend_y - 4.2, 4, fill=palette[index % len(palette)])
        svg.text(lx + 14, legend_y, name, size=12.5, fill=theme["text"], weight=600)
        svg.text(lx + 14 + text_width(name, 12.5, weight=600) + 7, legend_y, f"{share:.1f}%", size=11.5, fill=theme["text3"], mono=True)

    if excluded:
        note = (
            f"{len(excluded)} repositor{'y' if len(excluded) == 1 else 'ies'} could not be measured "
            f"(GitHub contributor stats pending) — totals exclude {'it' if len(excluded) == 1 else 'them'}."
        )
        svg.text(margin, height - 18, note, size=10.5, fill=theme["amber"])

    return svg.render()


# ----------------------------------------------------------------- activity
def render_activity(snapshot: dict, theme_name: str) -> str:
    theme = get_theme(theme_name)
    width = 960
    margin = 44
    content_w = width - margin * 2
    metrics = snapshot["metrics"]
    calendar = snapshot.get("calendar") or {}
    breakdown = (snapshot.get("commit_breakdown_12mo") or [])[:5]

    rows = max(1, len(breakdown))
    bars_top = 372
    row_h = 27
    height = bars_top + rows * row_h + 26

    span = f"{_month_label(calendar.get('start'))} – {_month_label(calendar.get('end'))}"
    streak_current = metrics["current_streak"]
    streak_longest = metrics["longest_streak"]

    desc = (
        f"Contribution activity for {snapshot['username']} from {span}: "
        f"{fmt_int(metrics['contributions_12mo'])} contributions on {fmt_int(metrics['active_days_12mo'])} active days. "
        f"Longest streak {_plural(streak_longest, 'day')}, current streak {_plural(streak_current, 'day')}. "
        f"Commits by repository over the same period: "
        + ", ".join(f"{item['repo']} {fmt_int(item['commits'])}" for item in breakdown)
        + "."
    )
    svg = _card(width, height, theme, title=f"{IDENTITY['name']} — contribution activity", desc=desc)
    _card_border(svg, width, height, theme)

    # ---- header
    svg.tick_label(margin, 52, "CONTRIBUTION ACTIVITY", theme)
    svg.text(
        width - margin, 52, span.upper(), size=10.5, fill=theme["text3"], weight=600,
        mono=True, spacing=1.4, anchor="end",
    )

    # ---- heatmap (Sunday-first columns, one square per day)
    cell, gap = 12, 4
    pitch = cell + gap
    grid_x0, grid_y0 = 68, 96
    counts_flat = calendar.get("counts") or []
    levels_flat = calendar.get("levels") or []
    start_iso = calendar.get("start")
    if not counts_flat or not start_iso:
        counts_flat, levels_flat = [0], [0]
        start_iso = "2024-01-07"
    start_date = date.fromisoformat(start_iso)
    lead = (start_date.weekday() + 1) % 7  # Sunday = 0

    for index, value in enumerate(counts_flat):
        column, row = divmod(index + lead, 7)
        level = levels_flat[index] if index < len(levels_flat) else (1 if value else 0)
        svg.rect(
            grid_x0 + column * pitch,
            grid_y0 + row * pitch,
            cell,
            cell,
            fill=theme["heat"][max(0, min(4, level))],
            rx=3,
        )

    # month labels above the column in which each month starts
    last_label_column = -10
    for index in range(len(counts_flat)):
        day = start_date + timedelta(days=index)
        column = (index + lead) // 7
        if day.day == 1 and column - last_label_column >= 2:
            svg.text(
                grid_x0 + column * pitch, 84, MONTHS_SHORT[day.month - 1], size=10,
                fill=theme["text3"], weight=500, mono=True,
            )
            last_label_column = column

    # weekday labels
    for row, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        svg.text(grid_x0 - 10, grid_y0 + row * pitch + cell * 0.76, name, size=10, fill=theme["text3"], anchor="end")

    # caption + legend under the grid
    legend_y = grid_y0 + 7 * pitch + 14
    svg.text(grid_x0, legend_y, "ONE SQUARE = ONE DAY · UTC", size=9.5, fill=theme["text3"], weight=600, mono=True, spacing=1.2)
    less_w = text_width("LESS", 9.5, mono=True, weight=600, spacing=1.2)
    more_w = text_width("MORE", 9.5, mono=True, weight=600, spacing=1.2)
    legend_cells = 5
    cells_w = legend_cells * cell + (legend_cells - 1) * 3.5
    legend_x = width - margin - (less_w + 9 + cells_w + 9 + more_w)
    svg.text(legend_x, legend_y, "LESS", size=9.5, fill=theme["text3"], weight=600, mono=True, spacing=1.2)
    cell_x = legend_x + less_w + 9
    for index in range(legend_cells):
        svg.rect(cell_x + index * (cell + 3.5), legend_y - 11, cell, cell, fill=theme["heat"][index], rx=3)
    svg.text(cell_x + cells_w + 9, legend_y, "MORE", size=9.5, fill=theme["text3"], weight=600, mono=True, spacing=1.2)

    # ---- divider + streak metrics
    divider_y = legend_y + 22
    svg.line(margin, divider_y, width - margin, divider_y, stroke=theme["line"], width=1)

    stat_y = divider_y + 30
    stats = [
        ("CONTRIBUTIONS · 1Y", fmt_int(metrics["contributions_12mo"]), None),
        ("ACTIVE DAYS · 1Y", fmt_int(metrics["active_days_12mo"]), f"of {fmt_int(metrics['calendar_days'])}"),
        ("CURRENT STREAK", fmt_int(streak_current), "day" if streak_current == 1 else "days"),
        ("LONGEST STREAK", fmt_int(streak_longest), "day" if streak_longest == 1 else "days"),
    ]
    stat_cell = content_w / 4
    for index, (label, value, suffix) in enumerate(stats):
        x = margin + index * stat_cell
        svg.text(x, stat_y, label, size=9.5, fill=theme["text3"], weight=600, mono=True, spacing=1.4)
        svg.text(x, stat_y + 33, value, size=28, fill=theme["text"], weight=700, spacing=-0.4)
        if suffix:
            value_w = text_width(value, 28, weight=700)
            svg.text(x + value_w + 8, stat_y + 33, suffix, size=12, fill=theme["text2"], weight=500)

    # ---- where the commits went
    header_y = stat_y + 66
    svg.tick_label(margin, header_y, "WHERE THE COMMITS WENT", theme)
    svg.text(
        width - margin, header_y, "COMMIT CONTRIBUTIONS · 1Y", size=9.5, fill=theme["text3"],
        weight=600, mono=True, spacing=1.3, anchor="end",
    )

    if breakdown:
        max_commits = max(item["commits"] for item in breakdown) or 1
        name_x = margin
        bar_x0 = 172
        bar_x1 = 814
        bar_max = bar_x1 - bar_x0
        value_x = width - margin
        for index, item in enumerate(breakdown):
            baseline = bars_top + index * row_h + 12
            bar_y = baseline - 12
            alpha = theme["bar_alpha"][min(index, len(theme["bar_alpha"]) - 1)]
            name = truncate(item["repo"], 11.5, 150, mono=True)
            svg.text(name_x, baseline, name, size=11.5, fill=theme["text2"], mono=True, weight=index == 0 and 600 or 400)
            svg.rect(bar_x0, bar_y, bar_max, 12, fill=theme["bg3"], rx=6)
            fill_w = max(12.0, bar_max * item["commits"] / max_commits)
            svg.rect(bar_x0, bar_y, round(fill_w, 1), 12, fill=theme["mint"], rx=6, opacity=alpha)
            svg.text(value_x, baseline + 1, fmt_int(item["commits"]), size=11.5, fill=theme["text"], weight=600, mono=True, anchor="end")

    return svg.render()


RENDERERS = {
    "banner": render_banner,
    "telemetry": render_telemetry,
    "activity": render_activity,
}
