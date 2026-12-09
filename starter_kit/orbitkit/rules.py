"""Components, their dependencies, and "can component X run on this data?".

Reads ``manifest.toml`` (kit root). A component's effective data needs are the
strictest needs over the component and everything it depends on, so a model
inherits its task's minimum number of observations.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib

KIT_ROOT = Path(__file__).resolve().parent.parent
LABEL_NAMES = {"s1_vv": "Sentinel-1 VV", "s1_vh": "Sentinel-1 VH", "modis_flood": "MODIS FLOOD"}
PATCH_MIN = 16   # smallest patch auto_patch() picks; below it a CNN sees too little context


@dataclass
class Verdict:
    ok: bool
    installed: bool
    reasons: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    needs: dict = field(default_factory=dict)


def load_manifest(path: str | Path | None = None) -> dict:
    p = Path(path) if path else KIT_ROOT / "manifest.toml"
    with open(p, "rb") as f:
        data = tomllib.load(f)
    comps = data.get("components", {})
    for cid, c in comps.items():
        c.setdefault("depends", [])
        c.setdefault("files", [])
        c.setdefault("requirements", [])
        c.setdefault("needs", {})
        for d in c["depends"]:
            if d not in comps:
                raise ValueError(f"component {cid} depends on unknown component {d}")
    closure(data, list(comps))  # raises on cycles
    return data


def closure(manifest: dict, chosen: list[str]) -> list[str]:
    """Chosen components plus everything they depend on, in dependency order."""
    comps = manifest["components"]
    out: list[str] = []
    visiting: set[str] = set()

    def visit(cid: str) -> None:
        if cid in out:
            return
        if cid in visiting:
            raise ValueError(f"dependency cycle at {cid}")
        if cid not in comps:
            raise KeyError(f"unknown component {cid}")
        visiting.add(cid)
        for d in comps[cid]["depends"]:
            visit(d)
        visiting.discard(cid)
        out.append(cid)

    for cid in ["core", *chosen]:
        visit(cid)
    return out


def files_for(manifest: dict, chosen: list[str]) -> list[str]:
    comps = manifest["components"]
    seen: list[str] = []
    for cid in closure(manifest, chosen):
        for f in comps[cid]["files"] + comps[cid]["requirements"]:
            if f not in seen:
                seen.append(f)
    return seen


def requirement_files(manifest: dict, chosen: list[str]) -> list[str]:
    comps = manifest["components"]
    out: list[str] = []
    for cid in closure(manifest, chosen):
        for r in comps[cid]["requirements"]:
            if r not in out:
                out.append(r)
    return out


def effective_needs(manifest: dict, cid: str) -> dict:
    comps = manifest["components"]
    need: dict = {}
    for c in closure(manifest, [cid]):
        n = comps[c]["needs"]
        if "label_any" in n:
            need["label_any"] = sorted(set(need.get("label_any", n["label_any"])) & set(n["label_any"])) \
                if "label_any" in need else list(n["label_any"])
        if "min_obs" in n:
            need["min_obs"] = max(need.get("min_obs", 0), int(n["min_obs"]))
        if "min_grid_px" in n:
            v = PATCH_MIN if n["min_grid_px"] == "patch" else int(n["min_grid_px"])
            need["min_grid_px"] = max(need.get("min_grid_px", 0), v)
        if "modules" in n:
            need["modules"] = sorted(set(need.get("modules", [])) | set(n["modules"]))
    return need


def installed(manifest: dict, cid: str, root: Path = KIT_ROOT) -> bool:
    return all((root / f).exists() for f in manifest["components"][cid]["files"])


# Typical spacing of label-ready observations when a series has fewer than two
# of them to measure it from: the Sentinel-1 repeat cycle of one satellite.
DEFAULT_LABEL_GAP_DAYS = {"s1_vv": 12.0, "s1_vh": 12.0}


def label_gap_days(s, source: str) -> tuple[float, str]:
    """Days between label-ready observations of ``source`` and how that was found.

    Measured as the median gap between label-ready dates when there are at
    least two. Otherwise Sentinel-1 uses its 12-day repeat cycle and MODIS the
    density of clear observations in the downloaded range (days downloaded per
    label-ready observation): cloudy days do not count as observations.
    """
    gap = (getattr(s, "label_gap_days", None) or {}).get(source)
    if gap:
        return max(float(gap), 1.0), "measured"
    if source in DEFAULT_LABEL_GAP_DAYS:
        return DEFAULT_LABEL_GAP_DAYS[source], "repeat cycle"
    n = max(int(s.n_obs.get(source, 0)), 1)
    return max((int(s.span_days) + 1) / n, 1.0), "density"


def longer_range_hint(s, source: str, missing: int) -> str:
    gap, how = label_gap_days(s, source)
    days = max(int(round(missing * gap)), 1)
    name = LABEL_NAMES[source]
    if how == "measured":
        every = "about one per day" if gap < 1.5 else f"about one every {gap:.0f} days"
        basis = f"label-ready {name} observations in this series come {every} (median gap)"
    elif how == "repeat cycle":
        basis = f"assuming one label-ready {name} observation every ~{gap:.0f} days (Sentinel-1 repeat cycle)"
    else:
        basis = (f"this series has {s.n_obs.get(source, 0)} label-ready {name} observation(s) in "
                 f"{int(s.span_days) + 1} days, about one every {gap:.0f} days")
    return (f"Download a longer date range in DataLab: roughly {days} more days for {missing} more "
            f"observation(s); {basis}.")


def evaluate(manifest: dict, cid: str, profile, grid_hw: tuple[int, int] | None = None,
             label_source: str | None = None) -> Verdict:
    need = effective_needs(manifest, cid)
    v = Verdict(ok=True, installed=all(installed(manifest, c) for c in closure(manifest, [cid])), needs=need)
    s = profile.series_by_id() if profile is not None else None

    for m in need.get("modules", []):
        if importlib.util.find_spec(m) is None:
            v.ok = False
            req = "requirements/dl.txt" if m == "torch" else "requirements/tabular.txt"
            v.reasons.append(f"Python package '{m}' is not installed.")
            v.hints.append(f"pip install -r {req}")

    data_needed = any(k in need for k in ("label_any", "min_obs", "min_grid_px"))
    if data_needed and s is None:
        v.ok = False
        v.reasons.append("No usable data series in the folder.")
        v.hints.append("Run `python -m orbitkit check <folder>` and follow its advice.")
        return v
    if s is None:
        return v

    if label_source and label_source != "auto":
        sources = [label_source]
    else:  # the same automatic choice the notebooks make (labels.choose_source_why)
        from .labels import choose_source
        auto = choose_source("auto", s.label_sources, s.n_obs)
        sources = [auto] if auto else []
    if "label_any" in need:
        usable = [x for x in sources if x in need["label_any"] and x in s.label_sources]
        if not usable:
            v.ok = False
            want = " or ".join(LABEL_NAMES[x] for x in need["label_any"])
            v.reasons.append(f"Needs flood labels from {want}; series {s.id} has none.")
            v.hints.append("In DataLab, create a dataset that includes Sentinel-1 (best) or MODIS, then download it.")
            sources = []
        else:
            sources = usable
    if "min_obs" in need and sources:
        best = max(sources, key=lambda x: s.n_obs.get(x, 0))
        have = s.n_obs.get(best, 0)
        if have < need["min_obs"]:
            v.ok = False
            v.reasons.append(
                f"Needs at least {need['min_obs']} label-ready observations; series {s.id} has {have} "
                f"({LABEL_NAMES[best]}, {s.first_date} to {s.last_date}).")
            v.hints.append(longer_range_hint(s, best, need["min_obs"] - have))
            alt = [x for x in s.label_sources
                   if x != best and x in need.get("label_any", s.label_sources)
                   and s.n_obs.get(x, 0) >= need["min_obs"]]
            if alt:
                x = max(alt, key=lambda a: s.n_obs.get(a, 0))
                v.hints.append(f'Or use {LABEL_NAMES[x]} labels, which have {s.n_obs[x]} label-ready observations: '
                               f'set [label] source = "{x}" in orbitkit.toml.')
    if "min_grid_px" in need:
        hw = grid_hw
        if hw is None and s.grid.get("shape"):
            # Same rule as the notebooks (nb.session): land_distance.tif when present, quick mode.
            from .grid import analysis_grid
            g, _, _ = analysis_grid(s.grid, (getattr(profile, "reference", None) or {}).get("land_distance"))
            hw = g.shape if g else None
        if hw and min(hw) < need["min_grid_px"]:
            v.ok = False
            v.reasons.append(f"Grid after aggregation is {hw[0]} x {hw[1]} pixels; image patches need at "
                             f"least {need['min_grid_px']} on each side.")
            v.hints.append("Lower [grid] step in orbitkit.toml, or use a larger area of interest.")
    return v


def evaluate_all(manifest: dict, profile, grid_hw=None, label_source=None) -> dict:
    return {cid: evaluate(manifest, cid, profile, grid_hw, label_source).__dict__
            for cid in manifest["components"]}
