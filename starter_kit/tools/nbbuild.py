"""Build .ipynb notebooks from the percent-format sources in notebooks_src/.

Source format (a subset of the "percent" format that Jupytext and VS Code use):

    # %% [markdown]
    # # Title
    # Some text.

    # %%
    print("code")

Standard library only, so the DataLab build script can use it without
installing Jupyter. Usage:

    python tools/nbbuild.py            # notebooks_src/*.py -> notebooks/*.ipynb
    python tools/nbbuild.py OUT_DIR
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
SRC = KIT_ROOT / "notebooks_src"
CELL_RE = re.compile(r"^# %%(?P<md>\s*\[markdown\])?\s*$")

KERNEL = {
    "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
    "language_info": {"name": "python", "pygments_lexer": "ipython3"},
}


def _lines(text: str) -> list[str]:
    parts = text.split("\n")
    return [p + "\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def parse(text: str) -> list[dict]:
    cells: list[tuple[str, list[str]]] = []
    kind, buf = None, []
    for line in text.splitlines():
        m = CELL_RE.match(line)
        if m:
            if kind is not None:
                cells.append((kind, buf))
            kind, buf = ("markdown" if m.group("md") else "code"), []
            continue
        if kind is None:
            continue          # header before the first cell marker is not part of the notebook
        buf.append(line)
    if kind is not None:
        cells.append((kind, buf))

    out = []
    for kind, buf in cells:
        while buf and not buf[0].strip():
            buf.pop(0)
        while buf and not buf[-1].strip():
            buf.pop()
        if not buf:
            continue
        if kind == "markdown":
            src = "\n".join(re.sub(r"^# ?", "", ln) if ln.startswith("#") else ln for ln in buf)
            out.append({"cell_type": "markdown", "metadata": {}, "source": _lines(src)})
        else:
            out.append({"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
                        "source": _lines("\n".join(buf))})
    return out


def to_notebook(text: str) -> dict:
    return {"cells": parse(text), "metadata": dict(KERNEL), "nbformat": 4, "nbformat_minor": 5}


def build(src: Path, dst: Path) -> Path:
    nb = to_notebook(src.read_text("utf-8"))
    for i, c in enumerate(nb["cells"]):
        c["id"] = f"{src.stem[:40]}-{i}".replace("_", "-")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", "utf-8")
    return dst


def build_all(out_dir: Path | None = None) -> list[Path]:
    out_dir = Path(out_dir) if out_dir else KIT_ROOT / "notebooks"
    return [build(p, out_dir / (p.stem + ".ipynb")) for p in sorted(SRC.glob("*.py"))]


if __name__ == "__main__":
    for p in build_all(Path(sys.argv[1]) if len(sys.argv) > 1 else None):
        print(p)
