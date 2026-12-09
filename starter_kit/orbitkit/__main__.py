"""Command line: python -m orbitkit {check,init,list,profile} ...

    check   FOLDER   what is in the folder, which components can run, and why not
    init    FOLDER   write orbitkit.toml for this folder (auto values resolved)
    list             components of the kit and whether they are installed
    profile FOLDER   the data profile as JSON
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import KIT_NAME, __version__
from . import config as _config
from .grid import analysis_grid
from .profile import build_profile
from .rules import KIT_ROOT, closure, evaluate_all, installed, load_manifest
from .runtime import estimate


def _w(s: str = "") -> None:
    print(s)


def _table(rows: list[list[str]], head: list[str]) -> None:
    cols = list(zip(*([head] + rows))) if rows else [[h] for h in head]
    widths = [max(len(str(x)) for x in c) for c in cols]
    _w("  " + "  ".join(str(h).ljust(w) for h, w in zip(head, widths)))
    _w("  " + "  ".join("-" * w for w in widths))
    for r in rows:
        _w("  " + "  ".join(str(x).ljust(w) for x, w in zip(r, widths)))


def cmd_check(args) -> int:
    manifest = load_manifest()
    prof, _, _ = build_profile(args.folder, series=args.series, manifest=manifest)
    report(prof, manifest, args.mode, args.folder, args.json)
    return 0 if prof.series else 1


def report(prof, manifest, mode: str = "quick", folder=None, json_path=None) -> None:
    """Print the data check: series, tracks, references, notes, components."""
    _w(f"{KIT_NAME} {__version__}: data check")
    _w(f"Folder: {prof.root}")
    _w(f"Files read: {prof.n_files}")
    _w()
    if prof.series:
        _w("Series found")
        rows = []
        for s in prof.series:
            mark = "*" if s.id == prof.chosen_series else " "
            obs = ", ".join(f"{k} {v}" for k, v in s.n_obs.items()) or "none"
            rows.append([mark + s.id, s.n_files, f"{s.first_date} .. {s.last_date}", obs,
                         "x".join(map(str, s.grid.get("shape") or [])), ",".join(s.layouts)])
        _table(rows, ["series (* = used)", "files", "dates", "label-ready obs", "grid", "layout"])
        s = prof.series_by_id()
        if s:
            _w()
            _w(f"Layers in {s.id}: {', '.join(s.layers)}")
            if s.observed_share is not None:
                _w(f"Observed area: {s.observed_share:.1%} of the grid has a valid MODIS FLOOD value on at least "
                   f"one date" + ("" if s.observed_share >= 0.9 else "; the rest was never observed (not sea)"))
            if s.suspicious:
                _w(f"Suspicious MODIS FLOOD scenes: {len(s.suspicious)} (see Notes)")
            if s.label_sources:
                from .labels import choose_source_why
                src, why = choose_source_why("auto", s.label_sources, s.n_obs)
                _w(f'Label source if [label] source = "auto": {src}. Why: {why}.')
            if s.tracks:
                _w("Sentinel-1 tracks")
                _table([[t["track"], t["direction"], t["rel_orbit"] or "-", t["n"], f"{t['median_coverage']:.0%}"]
                        for t in s.tracks], ["track", "direction", "rel. orbit", "dates", "median coverage"])
    _w()
    _w(f"land_distance.tif   : {prof.reference.get('land_distance') or 'not found'}")
    _w(f"water_occurrence.tif: {prof.reference.get('water_occurrence') or 'not found'}")
    if prof.issues:
        _w()
        _w("Notes")
        for i in prof.issues:
            _w(f"  [{i.level}] {i.message}")
            if i.hint:
                _w(f"          -> {i.hint}")
    _w()
    _w("Components")
    s = prof.series_by_id()
    g = analysis_grid(s.grid, prof.reference.get("land_distance"), mode)[0] if s else None
    rows = []
    for cid, v in prof.components.items():
        c = manifest["components"][cid]
        est = ""
        if g is not None and v["ok"]:
            n = max(s.n_obs.values()) if s.n_obs else 0
            e = estimate(cid, n, list(g.ref_shape), g.step, mode)
            est = f"~{e['minutes']:g} min, {e['ram_gb']:g} GB"
        status = "can run" if v["ok"] else "cannot run"
        rows.append([cid, c["title"], status, "yes" if v["installed"] else "no", est])
    _table(rows, ["id", "title", f"on this data ({mode} mode)", "installed", "estimate"])
    blocked = [(cid, v) for cid, v in prof.components.items() if not v["ok"]]
    if blocked:
        _w()
        _w("Why some components cannot run")
        shown = set()
        for cid, v in blocked:
            key = tuple(v["reasons"])
            _w(f"  {cid}:")
            for r in v["reasons"]:
                _w(f"    - {r}")
            if key not in shown:
                for h in v["hints"]:
                    _w(f"    -> {h}")
                shown.add(key)
    if json_path:
        prof.save(json_path)
        _w()
        _w(f"Profile written to {json_path}")
    if prof.series and folder is not None:
        _w()
        _w("Next: python -m orbitkit init " + str(folder))


def cmd_init(args) -> int:
    target = Path(args.output or (KIT_ROOT / _config.FILE_NAME))
    if target.exists() and not args.force:
        _w(f"{target} already exists. Use --force to overwrite.")
        return 1
    manifest = load_manifest()
    prof, _, _ = build_profile(args.folder, manifest=manifest)
    cfg = _config.load(target if (target.exists() and not args.force) else None)
    folder = Path(args.folder).resolve()
    try:
        rel = os.path.relpath(folder, target.parent.resolve())
        folder_str = rel if not rel.startswith("..") or len(rel) < len(str(folder)) else str(folder)
    except ValueError:  # different drive on Windows
        folder_str = str(folder)
    cfg.set("data.folder", folder_str)
    cfg.set("run.mode", args.mode)
    explain = {}
    s = prof.series_by_id()
    if s:
        explain["data.series"] = f"{s.id} ({max(s.n_obs.values()) if s.n_obs else 0} label-ready observations)"
        if s.label_sources:
            from .labels import choose_source_why
            src, why = choose_source_why("auto", s.label_sources, s.n_obs)
            explain["label.source"] = f"auto would use {src}: {why}"
        g, origin, st = analysis_grid(s.grid, prof.reference.get("land_distance"), args.mode)
        if g is not None:
            explain["grid.step"] = (f"auto would use {st} for the {g.ref_shape[0]} x {g.ref_shape[1]} "
                                    f"reference grid ({origin})")
        if s.tracks:
            explain["filter.drop_tracks"] = "tracks: " + ", ".join(
                f"{t['track']} ({t['n']} dates, median coverage {t['median_coverage']:.0%})" for t in s.tracks)
    if prof.aoi:
        explain["case.lon"] = f"AOI centre is {prof.aoi['center_lon']:.4f}, {prof.aoi['center_lat']:.4f}"
    explain["data.land_distance"] = prof.reference.get("land_distance") or "not found in the folder"
    target.write_text(_config.dumps(dict(cfg), explain), "utf-8")
    _w(f"Wrote {target}")
    _w("Open the notebooks folder in Jupyter and start with 00_check_data.ipynb.")
    return 0


def cmd_list(args) -> int:
    manifest = load_manifest()
    rows = []
    for cid, c in manifest["components"].items():
        deps = [d for d in closure(manifest, [cid]) if d not in (cid, "core")]
        rows.append([cid, c["title"], "yes" if installed(manifest, cid) else "no", ", ".join(deps) or "-"])
    _table(rows, ["id", "title", "installed", "brings in"])
    return 0


def cmd_profile(args) -> int:
    manifest = load_manifest()
    prof, _, _ = build_profile(args.folder, series=args.series, manifest=manifest)
    json.dump(prof.to_dict(), sys.stdout, indent=2, default=str)
    _w()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m orbitkit", description=f"{KIT_NAME} {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="what is in a download folder and what can run on it")
    p.add_argument("folder")
    p.add_argument("--series", default="auto")
    p.add_argument("--mode", default="quick", choices=["quick", "full"])
    p.add_argument("--json", help="also write the profile to this JSON file")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("init", help="write orbitkit.toml for a download folder")
    p.add_argument("folder")
    p.add_argument("--mode", default="quick", choices=["quick", "full"])
    p.add_argument("--output", help="where to write the file (default: kit folder)")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)
    p = sub.add_parser("list", help="components and whether they are installed")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("profile", help="data profile as JSON")
    p.add_argument("folder")
    p.add_argument("--series", default="auto")
    p.set_defaults(fn=cmd_profile)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except FileNotFoundError as exc:
        _w(str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
