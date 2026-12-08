"""Shared figure style, colours and helpers."""

from __future__ import annotations

from pathlib import Path

import numpy as np

PRIMARY = "#2a78d6"
RAIN = "#4a3aa7"
GREY = "#9ca3af"
DARK = "#1f2937"
WATER = "#2a78d6"
DRY = "#e7e5df"
SPLIT_COLORS = {"history": "#9ca3af", "train": "#2a78d6", "val": "#eda100", "test": "#e34948"}
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#7c3aed", "#0891b2", "#9ca3af"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

_SAVE_DIR: Path | None = None
_DPI = 150


def setup(save_dir: Path | None = None, dpi: int = 150) -> None:
    """Apply the kit style; figures saved with ``save`` go to ``save_dir``."""
    global _SAVE_DIR, _DPI
    import matplotlib
    import matplotlib.pyplot as plt
    if save_dir is not None:
        _SAVE_DIR = Path(save_dir)
        _SAVE_DIR.mkdir(parents=True, exist_ok=True)
    _DPI = dpi
    if matplotlib.get_backend().lower() == "agg":
        pass
    plt.rcParams.update({
        "figure.dpi": 100, "savefig.dpi": dpi, "font.size": 10, "axes.titlesize": 11,
        "axes.titleweight": "bold", "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.alpha": 0.25, "grid.linewidth": 0.6, "lines.linewidth": 1.6,
        "legend.frameon": False, "image.interpolation": "nearest",
    })


def save(fig, name: str) -> Path | None:
    if _SAVE_DIR is None:
        return None
    p = _SAVE_DIR / f"{name}.png"
    fig.savefig(p, dpi=_DPI, bbox_inches="tight")
    return p


def water_cmap():
    import matplotlib.colors as mcolors
    c = mcolors.ListedColormap([DRY, WATER])
    return c.with_extremes(bad="white") if hasattr(c, "with_extremes") else c


def color_cycle(names):
    return {n: PALETTE[i % len(PALETTE)] for i, n in enumerate(names)}


def map_axes(ax, title: str | None = None, geographic: bool = True):
    if title:
        ax.set_title(title)
    ax.set_xlabel("Longitude" if geographic else "x")
    ax.set_ylabel("Latitude" if geographic else "y")
    ax.grid(False)


def show_map(ax, arr, grid, title=None, cmap="viridis", vmin=None, vmax=None, colorbar=None, fig=None):
    a = np.asarray(arr, float)
    im = ax.imshow(a, cmap=cmap, vmin=vmin, vmax=vmax, extent=grid.extent(), interpolation="nearest")
    map_axes(ax, title, grid.geographic)
    if colorbar and fig is not None:
        fig.colorbar(im, ax=ax, fraction=0.046, label=colorbar)
    return im


def availability(table, chosen: str | None = None, save_name: str | None = "00_availability"):
    """One row per series and source: a mark on every date that has the layer,
    shaded by its valid fraction. ``table`` is the observation table from
    ``build_profile`` / ``nb.check``."""
    import matplotlib.pyplot as plt
    import pandas as pd
    t = table.copy()
    t["date"] = pd.to_datetime(t["date"])
    rows = []
    for sid, g in t.groupby("series", sort=True):
        for col, name in (("s1_cov", "Sentinel-1 VV"), ("flood_cov", "MODIS FLOOD"), ("ndwi_cov", "MODIS NDWI")):
            if col in g and (g[col] > 0).any():
                rows.append((f"{sid}  {name}", g["date"], g[col].fillna(0)))
        if "has_rain" in g and g["has_rain"].any():
            rows.append((f"{sid}  GPM rain", g["date"], g["has_rain"].astype(float)))
    if not rows:
        print("No layer with valid pixels was found.")
        return None
    fig, ax = plt.subplots(figsize=(14, 0.45 * len(rows) + 1.6))
    for i, (lab, d, v) in enumerate(rows):
        m = v > 0
        sc = ax.scatter(d[m], [i] * int(m.sum()), c=v[m], cmap="Blues", vmin=0, vmax=1, s=18, marker="s",
                        edgecolor="none")
    ax.set_yticks(range(len(rows)), [r[0] for r in rows], fontsize=8)
    for lbl in ax.get_yticklabels():
        if chosen and lbl.get_text().startswith(chosen + " "):
            lbl.set_fontweight("bold")
    ax.invert_yaxis()
    ax.set_title("Which layer is available on which date (shade = valid fraction; bold = series used)")
    fig.colorbar(sc, ax=ax, fraction=0.02, pad=0.01)
    plt.tight_layout()
    if save_name:
        save(fig, save_name)
    return fig
