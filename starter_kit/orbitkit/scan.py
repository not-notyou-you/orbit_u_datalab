"""Find DataLab files in a download folder.

DataLab has written its fused HDF5 files in three folder layouts over time,
and its download ZIPs store paths relative to the dataset root, so folder
names cannot be trusted. This module therefore looks at file NAMES only and
searches the whole folder tree:

    fusion_{YYYYMMDD}_{raw|processed}.h5                        older files
    fusion_{YYYYMMDD}_{hybrid|cooccurrence|fullcoverage}_{level}.h5

    land_distance.tif, water_occurrence.tif                     reference rasters

    modis_{YYYYMMDD}_{flood|ndvi|ndwi}.tif                       GOLD (COG) files
    gpm_rain_{24h|72h|7d}_{YYYYMMDD}.tif
    S1?_IW_..._{VV|VH}[_lee|_crop].tif                          (_crop: level RAW)

ZIP files found in the folder are extracted once into ``.orbitkit_unzipped/``
next to them (re-extracted only if the ZIP changes), so the kit can be pointed
at a folder of untouched downloads.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

UNZIP_DIRNAME = ".orbitkit_unzipped"

FUSION_RE = re.compile(
    r"^fusion_(?P<date>\d{8})(?:_(?P<suffix>hybrid|cooccurrence|fullcoverage))?_(?P<level>raw|processed)\.h5$",
    re.IGNORECASE,
)
STRATEGY_BY_SUFFIX = {"hybrid": "HYBRID", "cooccurrence": "CO_OCCURRENCE", "fullcoverage": "FULL_COVERAGE"}

MODIS_TIF_RE = re.compile(r"^(?:\d{8}_)?modis_(?P<date>\d{8})_(?P<band>flood|ndvi|ndwi)\.tif$", re.IGNORECASE)
GPM_TIF_RE = re.compile(r"^(?:\d{8}_)?gpm_rain_(?P<win>24h|72h|7d)_(?P<date>\d{8})\.tif$", re.IGNORECASE)
S1_TIF_RE = re.compile(
    r"^(?P<sat>S1[ABCD])_IW_\w*?_(?P<date>\d{8})T(?P<time>\d{6})\w*?_(?P<band>VV|VH)(?:_lee|_crop)?\.tif$",
    re.IGNORECASE,
)
S1_PRODUCT_RE = re.compile(r"(?P<sat>S1[ABCD])_IW_[A-Z0-9]+_[A-Z0-9]+_(?P<start>\d{8}T\d{6})_\d{8}T\d{6}_(?P<abs>\d{6})_")

REFERENCE_NAMES = {"land_distance.tif": "land_distance", "water_occurrence.tif": "water_occurrence"}

# Folders that never hold analysis files: skipping them keeps a scan of a
# full-dataset download fast (raw/ can hold tens of GB of SAFE archives).
_SKIP_DIRS = {"raw", "silver", "_work", "_granule_cache", "preview", "__pycache__", ".ipynb_checkpoints"}
# Since layout D15 a dataset keeps its analysis rasters per level in
# {source}/RAW/ and {source}/PROCESSED/ (e.g. modis/RAW/modis_..._flood.tif).
# A "raw" folder directly under one of these source folders is such a level
# folder and is read; any other "raw" folder (the older {date}/raw/ tier with
# SAFE archives) is still skipped, and so are _granule_cache/ (.hdf/.nc4
# granules) and _work/.
_SOURCE_DIRS = {"sentinel-1", "sentinel1", "modis", "gpm-imerg", "gpm"}


def _skip_dir(name: str, parent: str | None) -> bool:
    """Whether folder ``name`` (inside folder ``parent``) is left out of a scan."""
    low = name.lower()
    if low == "raw" and parent is not None and parent.lower() in _SOURCE_DIRS:
        return False
    return low in _SKIP_DIRS


@dataclass
class FusionFile:
    path: Path
    date: date
    level: str                    # RAW | PROCESSED
    strategy_from_name: str | None
    layout: str                   # strategy | flat | legacy


@dataclass
class GoldFile:
    path: Path
    date: date
    source: str                   # sentinel1 | modis | gpm
    layer: str                    # fusion-style name, e.g. sentinel1/VV, modis/FLOOD
    level: str
    satellite: str | None = None
    time_utc: str | None = None   # HHMMSS for Sentinel-1
    abs_orbit: int | None = None


@dataclass
class ScanResult:
    root: Path
    fusion: list[FusionFile] = field(default_factory=list)
    gold: list[GoldFile] = field(default_factory=list)
    reference: dict[str, list[Path]] = field(default_factory=dict)
    zips: list[Path] = field(default_factory=list)
    zip_errors: list[str] = field(default_factory=list)
    skipped_partial: list[Path] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.fusion and not self.gold


def _parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


def _wanted_member(name: str) -> bool:
    """Members of a DataLab download the kit reads; everything else stays zipped."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    dirs = name.replace("\\", "/").split("/")[:-1]
    if any(_skip_dir(d, dirs[i - 1] if i else None) for i, d in enumerate(dirs)):
        return False
    return bool(FUSION_RE.match(base) or base.lower() in REFERENCE_NAMES or MODIS_TIF_RE.match(base)
                or GPM_TIF_RE.match(base) or S1_TIF_RE.match(base))


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> int:
    """Extract only kit-relevant members; returns how many."""
    dest_resolved = dest.resolve()
    members = [i for i in zf.infolist() if not i.is_dir() and _wanted_member(i.filename)]
    for info in members:
        target = (dest / info.filename).resolve()
        if not str(target).startswith(str(dest_resolved)):
            raise ValueError(f"unsafe path inside ZIP: {info.filename}")
    for info in members:
        zf.extract(info, dest)
    return len(members)


def _zip_candidates(root: Path):
    """ZIPs outside skipped folders, excluding Sentinel-1 SAFE archives."""
    for f in _walk(root):
        low = f.name.lower()
        if low.endswith(".zip") and not low.endswith(".safe.zip") and UNZIP_DIRNAME not in f.parts:
            yield f


def extract_zips(root: Path) -> tuple[list[Path], list[str]]:
    """Extract the DataLab files of each download ZIP into .orbitkit_unzipped/<name>/ once.

    A ZIP is only opened if it is not a Sentinel-1 SAFE archive and not inside
    a {date}/raw/ tier or another skipped folder; from it, only fusion HDF5, GOLD COGs and
    reference rasters are extracted.
    """
    zips, errors = [], []
    for z in sorted(_zip_candidates(root)):
        try:
            with zipfile.ZipFile(z) as zf:
                if not any(_wanted_member(i.filename) for i in zf.infolist()):
                    continue
        except (zipfile.BadZipFile, OSError) as exc:
            errors.append(f"{z.name}: {exc}")
            continue
        zips.append(z)
        dest = z.parent / UNZIP_DIRNAME / z.stem
        stamp = dest / ".orbitkit_zip.json"
        sig = {"size": z.stat().st_size, "mtime": int(z.stat().st_mtime)}
        if stamp.exists():
            try:
                if json.loads(stamp.read_text("utf-8")) == sig:
                    continue
            except (OSError, ValueError):
                pass
        try:
            dest.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(z) as zf:
                _safe_extract(zf, dest)
            stamp.write_text(json.dumps(sig), "utf-8")
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            errors.append(f"{z.name}: {exc}")
    return zips, errors


def _walk(root: Path):
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        for e in entries:
            if e.is_dir():
                if not _skip_dir(e.name, d.name):
                    stack.append(e)
            elif e.is_file():
                yield e


def _layout_of(path: Path, strategy_suffix: str | None) -> str:
    parent = path.parent.name.lower()
    if parent == "fusion" and re.fullmatch(r"\d{8}", path.parent.parent.name):
        return "legacy"
    if strategy_suffix or parent in ("hybrid", "co-occurrence", "full-coverage"):
        return "strategy"
    return "flat"


def _gold_level(path: Path) -> str:
    parts = {p.upper() for p in path.parts}
    if "RAW" in parts or "BRONZE" in parts or "ALIGNED" in parts:
        return "RAW"
    return "PROCESSED"


def scan(root: str | Path, extract: bool = True) -> ScanResult:
    root = Path(root).expanduser()
    if not root.exists():
        raise FileNotFoundError(f"Folder not found: {root}")
    res = ScanResult(root=root)
    if root.is_file() and root.suffix.lower() == ".zip":
        root = root.parent
        res.root = root
    if extract:
        res.zips, res.zip_errors = extract_zips(root)

    seen: set[tuple] = set()
    for f in _walk(root):
        name = f.name
        low = name.lower()
        if low.endswith(".partial"):
            res.skipped_partial.append(f)
            continue
        if low in REFERENCE_NAMES:
            res.reference.setdefault(REFERENCE_NAMES[low], []).append(f)
            continue
        m = FUSION_RE.match(name)
        if m:
            suffix = (m.group("suffix") or "").lower() or None
            ff = FusionFile(
                path=f, date=_parse_date(m.group("date")), level=m.group("level").upper(),
                strategy_from_name=STRATEGY_BY_SUFFIX.get(suffix) if suffix else None,
                layout=_layout_of(f, suffix),
            )
            # The same file can sit in the folder twice (a ZIP and its own
            # extraction). Keep one copy per (name, size).
            key = ("fusion", name.lower(), f.stat().st_size)
            if key not in seen:
                seen.add(key)
                res.fusion.append(ff)
            continue
        if not low.endswith(".tif"):
            continue
        g = None
        m = MODIS_TIF_RE.match(name)
        if m:
            g = GoldFile(f, _parse_date(m.group("date")), "modis", f"modis/{m.group('band').upper()}", _gold_level(f))
        m = m or GPM_TIF_RE.match(name)
        if g is None and m:
            g = GoldFile(f, _parse_date(m.group("date")), "gpm", f"gpm/rainfall_{m.group('win').lower()}", _gold_level(f))
        if g is None:
            m = S1_TIF_RE.match(name)
            if m:
                orbit = None
                pm = S1_PRODUCT_RE.search(str(f))
                if pm:
                    orbit = int(pm.group("abs"))
                g = GoldFile(f, _parse_date(m.group("date")), "sentinel1", f"sentinel1/{m.group('band').upper()}",
                             _gold_level(f), satellite=m.group("sat").upper(), time_utc=m.group("time"),
                             abs_orbit=orbit)
        if g is not None:
            key = ("gold", name.lower(), f.stat().st_size)
            if key not in seen:
                seen.add(key)
                res.gold.append(g)

    res.fusion.sort(key=lambda x: (x.date, x.level, x.strategy_from_name or ""))
    res.gold.sort(key=lambda x: (x.date, x.layer))
    return res
