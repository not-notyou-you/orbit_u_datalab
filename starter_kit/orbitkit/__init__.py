"""Orbit-U Starter Kit: flood analysis and modelling on data downloaded from
Orbit-U DataLab.

The kit ships no data. Point it at a folder of DataLab downloads (extracted or
still zipped) and it works out what is there: which sources, levels, fusion
strategy, dates, grid and Sentinel-1 tracks. From that profile it decides
which analyses and models can run and explains why the others cannot.

Typical use::

    python -m orbitkit check  path/to/downloads     # what is in the folder?
    python -m orbitkit init   path/to/downloads     # write orbitkit.toml
    jupyter lab notebooks/                           # run the stages

Everything region-specific (thresholds, tracks to drop, grid step, case-study
point, status thresholds) is a setting in ``orbitkit.toml`` with a default
derived from the data, never a constant in the code.
"""

__version__ = "1.0.0"

KIT_NAME = "Orbit-U Starter Kit"


def _use_bundled_proj() -> None:
    """Point PROJ at the database bundled with rasterio.

    PostGIS, QGIS and other GIS installers set PROJ_LIB / PROJ_DATA globally
    (common on Windows). When that database is older than the PROJ inside
    rasterio, every EPSG lookup fails with "EPSG code is unknown". The kit only
    needs rasterio's own copy, so it uses it for this process. Set
    ORBITKIT_KEEP_PROJ=1 to keep your environment as it is.
    """
    import importlib.util
    import os
    from pathlib import Path

    if os.environ.get("ORBITKIT_KEEP_PROJ"):
        return
    spec = importlib.util.find_spec("rasterio")
    if spec is None or not spec.submodule_search_locations:
        return
    bundled = Path(list(spec.submodule_search_locations)[0]) / "proj_data"
    if not (bundled / "proj.db").exists():
        return
    for var in ("PROJ_DATA", "PROJ_LIB"):
        cur = os.environ.get(var)
        if cur and Path(cur).resolve() != bundled.resolve():
            os.environ[var] = str(bundled)


_use_bundled_proj()
