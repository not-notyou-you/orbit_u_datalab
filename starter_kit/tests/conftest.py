"""Shared fixtures for the kit tests.

Run from the kit folder:  python -m pytest tests
End-to-end notebook runs (slow, need nbclient + ipykernel):  ORBITKIT_E2E=1 python -m pytest tests
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "tests"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Keep caches and config lookups out of the kit folder and the user's files."""
    monkeypatch.setenv("ORBITKIT_CACHE", str(tmp_path / "_kitcache"))
    monkeypatch.delenv("ORBITKIT_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)


def _toml(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "/") + '"'


def write_config(tmp_path: Path, folder: Path, **extra) -> Path:
    lines = ["[data]", f'folder = "{Path(folder).as_posix()}"', "[run]", 'mode = "quick"',
             f'output = "{(tmp_path / "results").as_posix()}"', f'cache = "{(tmp_path / "cache").as_posix()}"']
    def emit(name, values):
        lines.append(f"[{name}]")
        subs = {k: v for k, v in values.items() if isinstance(v, dict)}
        for k, v in values.items():
            if not isinstance(v, dict):
                lines.append(f"{k} = {_toml(v)}")
        for k, v in subs.items():
            emit(f"{name}.{k}", v)

    for section, values in extra.items():
        emit(section, values)
    p = tmp_path / "orbitkit.toml"
    p.write_text("\n".join(lines) + "\n", "utf-8")
    return p
