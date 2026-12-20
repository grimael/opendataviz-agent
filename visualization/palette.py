"""Accessible light/dark chart palettes (no random or model-chosen colours)."""

from __future__ import annotations

from typing import Any

_PALETTES: dict[str, dict[str, Any]] = {
    "light": {
        "background": "#ffffff",
        "surface": "#f8fafc",
        "text": "#0f172a",
        "muted": "#475569",
        "grid": "#cbd5e1",
        "axis": "#64748b",
        "series": (
            "#1d4ed8",  # blue
            "#b45309",  # amber/brown
            "#047857",  # emerald
            "#7c3aed",  # violet
            "#be123c",  # rose
            "#0e7490",  # cyan
            "#4d7c0f",  # olive green
            "#9f1239",  # dark rose
        ),
    },
    "dark": {
        "background": "#0b1220",
        "surface": "#111c31",
        "text": "#f8fafc",
        "muted": "#cbd5e1",
        "grid": "#334155",
        "axis": "#94a3b8",
        "series": (
            "#93c5fd",  # light blue
            "#fbbf24",  # amber
            "#34d399",  # emerald
            "#c4b5fd",  # violet
            "#fb7185",  # rose
            "#67e8f9",  # cyan
            "#a3e635",  # lime
            "#fda4af",  # pink
        ),
    },
}

SUPPORTED_THEMES: tuple[str, ...] = ("light", "dark")


def get_palette(theme: str = "light") -> dict[str, Any]:
    """Return a copy of the palette for ``light`` or ``dark``."""
    key = (theme or "light").strip().lower()
    if key not in _PALETTES:
        raise ValueError(f"Thème inconnu : {theme!r} (light ou dark).")
    palette = dict(_PALETTES[key])
    palette["series"] = list(palette["series"])
    return palette


def series_color(index: int, theme: str = "light") -> str:
    colors = get_palette(theme)["series"]
    return colors[index % len(colors)]


__all__ = ["SUPPORTED_THEMES", "get_palette", "series_color"]
