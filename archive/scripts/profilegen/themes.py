"""Colour tokens for the two themes every graphic is rendered in.

"night" carries on the deep-indigo / mint / amber palette of the original
pixel-desk banner; "day" is its warm-paper counterpart.  Language colours are
ordered to stay distinguishable in both themes.
"""

THEMES = {
    "dark": {
        "name": "night",
        "bg": "#0D0E1E",
        "bg2": "#141731",
        "bg3": "#1C2040",
        "line": "#282D55",
        "grid": "#1D2244",
        "text": "#EFEEFB",
        "text2": "#A8A6CC",
        "text3": "#8583AE",
        "mint": "#7EE8E0",
        "mint_soft": "#3EB9B2",
        "amber": "#FFB86C",
        "violet": "#A78BFA",
        "blue": "#7DA7FF",
        "rose": "#F38BA8",
        "heat": ["#1A1E3C", "#1F5361", "#24808A", "#3CB6B0", "#8FEDE5"],
        "glow": "#7EE8E0",
        "bar_alpha": [1.0, 0.78, 0.62, 0.5, 0.4, 0.32],
        "lang_palette": ["#7EE8E0", "#FFB86C", "#A78BFA", "#7DA7FF", "#F38BA8", "#72709B"],
    },
    "light": {
        "name": "day",
        "bg": "#FBFAF6",
        "bg2": "#FFFFFF",
        "bg3": "#F1EDE3",
        "line": "#E2DCCF",
        "grid": "#E9E4D8",
        "text": "#1B1A2E",
        "text2": "#565473",
        "text3": "#726F8B",
        "mint": "#0B7A74",
        "mint_soft": "#2AA39B",
        "amber": "#A55508",
        "violet": "#6A58DC",
        "blue": "#2F6FEB",
        "rose": "#C23F66",
        "heat": ["#EDE9DE", "#B5DFD9", "#77C8C1", "#2EA199", "#0B6E68"],
        "glow": "#0E8A83",
        "bar_alpha": [1.0, 0.78, 0.62, 0.5, 0.4, 0.32],
        "lang_palette": ["#0B7A74", "#B85F0C", "#6A58DC", "#2F6FEB", "#C23F66", "#726F8B"],
    },
}


def get_theme(name: str) -> dict:
    try:
        return THEMES[name]
    except KeyError as error:
        raise ValueError(f"unknown theme {name!r}; expected one of {sorted(THEMES)}") from error
