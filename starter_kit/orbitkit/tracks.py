"""Group Sentinel-1 acquisitions into tracks without region-specific rules.

DataLab files do not store the relative orbit. Over one area of interest,
each relative orbit passes at (almost) the same UTC time of day every cycle,
so acquisitions are clustered by time of day: a new cluster starts wherever
two sorted acquisition times are more than ``gap_minutes`` apart. Within a
cluster the satellite (S1A/S1B/S1C, from ``source_paths`` when the file has
it) further splits tracks.

Pass direction comes from local solar time (UTC + longitude / 15 h):
Sentinel-1 crosses the equator near 06:00 local descending and 18:00 local
ascending. The relative orbit number is filled in only when the absolute
orbit is readable (GOLD file names, newer ``source_paths``); for S1A and S1B
the conversion is the published (abs - offset) mod 175 + 1. For other
satellites it is left empty rather than guessed.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

REL_ORBIT_OFFSET = {"S1A": 73, "S1B": 27}


def relative_orbit(satellite: str | None, abs_orbit: int | None) -> int | None:
    # abs_orbit is NaN when the file name does not carry the product id (D15
    # level folders: S1A_IW_..._calibrated_VV_crop.tif); NaN is truthy.
    if satellite in REL_ORBIT_OFFSET and abs_orbit and pd.notna(abs_orbit):
        return int((abs_orbit - REL_ORBIT_OFFSET[satellite]) % 175 + 1)
    return None


def direction(utc_minutes: float, lon: float) -> str:
    local_h = (utc_minutes / 60.0 + lon / 15.0) % 24
    return "descending" if local_h < 12 else "ascending"


def assign_tracks(df: pd.DataFrame, lon: float, gap_minutes: float = 10.0) -> pd.DataFrame:
    """Add ``track``, ``direction``, ``rel_orbit`` columns.

    ``df`` needs ``acq_utc`` (tz-aware Timestamp or NaT), ``satellite`` and
    ``abs_orbit`` columns. Rows without an acquisition time get track "unknown".
    """
    df = df.copy()
    df["track"] = "unknown"
    df["direction"] = None
    df["rel_orbit"] = None
    has = df["acq_utc"].notna()
    if not has.any():
        return df
    t = df.loc[has, "acq_utc"]
    minutes = (t.dt.hour * 60 + t.dt.minute + t.dt.second / 60.0).astype(float)
    order = np.argsort(minutes.values)
    sorted_m = minutes.values[order]
    cluster = np.zeros(len(sorted_m), int)
    for i in range(1, len(sorted_m)):
        cluster[i] = cluster[i - 1] + (1 if sorted_m[i] - sorted_m[i - 1] > gap_minutes else 0)
    # wrap-around: a cluster straddling midnight UTC
    if len(sorted_m) > 1 and cluster[-1] > 0 and (sorted_m[0] + 1440 - sorted_m[-1]) <= gap_minutes:
        cluster[cluster == cluster[-1]] = 0
    cl = pd.Series(cluster, index=minutes.index[order]).reindex(minutes.index)

    sats = df.loc[has, "satellite"].fillna("S1")
    labels = {}
    for key in sorted(set(zip(cl.values, sats.values))):
        idx = cl.index[(cl.values == key[0]) & (sats.values == key[1])]
        med = float(np.median(minutes.loc[idx]))
        d = direction(med, lon)
        hhmm = f"{int(med // 60):02d}{int(med % 60):02d}"
        labels[key] = (f"{key[1]}-{'A' if d == 'ascending' else 'D'}-{hhmm}", d)
    for i in minutes.index:
        lab, d = labels[(cl.loc[i], sats.loc[i])]
        df.at[i, "track"] = lab
        df.at[i, "direction"] = d
        df.at[i, "rel_orbit"] = relative_orbit(df.at[i, "satellite"], df.at[i, "abs_orbit"])
    # one relative orbit number per track when any member has it
    for tr, g in df[has].groupby("track"):
        ro = g["rel_orbit"].dropna()
        if len(ro):
            df.loc[df["track"] == tr, "rel_orbit"] = int(ro.mode().iloc[0])
    return df


def track_label(row) -> str:
    """Human label: 'S1A descending 22:28 UTC (orbit 134)'."""
    tr = row["track"]
    if tr == "unknown":
        return "unknown track"
    sat, _, hhmm = tr.split("-")
    s = f"{sat} {row['direction']} {hhmm[:2]}:{hhmm[2:]} UTC"
    if row.get("rel_orbit") not in (None, np.nan) and pd.notna(row.get("rel_orbit")):
        s += f" (orbit {int(row['rel_orbit'])})"
    return s
