"""Quality checks shared by the data check and the notebook session.

Suspicious scenes: a MODIS FLOOD (or Sentinel-1) scene in which nearly every
observed pixel is water while the series is normally mostly dry. Over land
this is far more often cloud, cloud shadow or terrain shadow classed as flood
than a real flood, especially when only a small part of the area is observed.
The default is to flag such scenes and keep them ("warn"), so no data is
removed silently; ``[filter] suspicious_scenes = "drop"`` leaves them out.
"""

from __future__ import annotations

import numpy as np

ACTIONS = ("warn", "drop", "off")


def suspicious(water_share, n_valid, max_share: float = 0.8, margin: float = 0.5) -> np.ndarray:
    """Boolean per scene: water share of its valid pixels >= ``max_share`` and at
    least ``margin`` above the series median water share (so an AOI that is
    mostly lake or sea, where high shares are normal, is not flagged)."""
    w = np.asarray(water_share, float)
    n = np.asarray(n_valid, float)
    seen = (n > 0) & np.isfinite(w)
    if not seen.any():
        return np.zeros(w.shape, bool)
    med = float(np.median(w[seen]))
    return seen & (w >= max_share) & (w >= med + margin)


def describe(dates, water_share, valid_share, limit: int = 6) -> str:
    """'2026-10-29 (100% water, 7.0% of grid observed), ...'"""
    parts = [f"{str(d)[:10]} ({w:.0%} water, {v:.1%} of grid observed)"
             for d, w, v in zip(dates, water_share, valid_share)]
    more = len(parts) - limit
    return ", ".join(parts[:limit]) + (f" and {more} more" if more > 0 else "")


def action_text(action: str) -> str:
    if action == "drop":
        return "left out of the analysis ([filter] suspicious_scenes = \"drop\")"
    return ("kept but flagged; likely cloud/shadow read as flood. To leave them out set "
            "[filter] suspicious_scenes = \"drop\" in orbitkit.toml")
