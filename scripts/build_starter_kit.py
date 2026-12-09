"""Build the Orbit-U Starter Kit downloads for the public web page.

    python scripts/build_starter_kit.py            # build into web/starter-kit/
    python scripts/build_starter_kit.py --check    # validate only, write nothing

Reads starter_kit/manifest.toml (the single source of truth for the kit's
components) and writes, into web/starter-kit/:

    manifest.json           components, dependency closures, data needs, sizes;
                            what web/starter-kit.html renders
    files.json              every kit file as text, keyed by path; the page
                            builds the "Download selected" ZIP from it in the
                            browser (no server endpoint, no login)
    orbitu-starter-kit.zip  the full kit, every component

Before writing it rebuilds the notebooks from starter_kit/notebooks_src/ and
checks that: every listed file exists; every Python file of the orbitkit
package belongs to a component; dependencies exist and have no cycle; no file
contains a local path or user name. The output is deterministic (sorted
entries, fixed timestamps, LF line endings), so rebuilding an unchanged kit
changes nothing in git. Standard library only (DOCS/DECISIONS.md D34).
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # Python 3.10 (venv proyek): tomli dari requirements.txt
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "starter_kit"
OUT = ROOT / "web" / "starter-kit"
ZIP_NAME = "orbitu-starter-kit.zip"
TOP = "orbitu-starter-kit"          # folder inside every ZIP, full or partial
ZIP_TIME = (2026, 1, 1, 0, 0, 0)

# Things that must never ship: absolute user paths and machine-specific names.
PRIVATE = [
    re.compile(r"[A-Za-z]:[\\/]+Users[\\/]", re.I),
    re.compile(r"/home/[a-z_][a-z0-9_-]*/", re.I),
    re.compile(r"/Users/[A-Za-z0-9_.-]+/"),
    re.compile(r"\\AppData\\|/AppData/", re.I),
    re.compile(r"BigData", re.I),
]
# Patterns that look private but are part of the kit's own documentation.
PRIVATE_OK = ["[NAMA PENCIPTA]"]

TASK_ORDER = {"core": 0, "infra": 1, "eda": 2, "timeseries": 3, "pixelmap": 4}
KIND_ORDER = {"core": 0, "infra": 1, "stage": 2, "task": 3, "model": 4}


class BuildError(Exception):
    pass


def load_manifest() -> dict:
    with open(KIT / "manifest.toml", "rb") as f:
        m = tomllib.load(f)
    if m.get("schema") != 1:
        raise BuildError(f"Unknown manifest schema {m.get('schema')!r}")
    return m


def closure(comps: dict, cid: str, seen: tuple = ()) -> list[str]:
    """cid and everything it depends on, dependencies first."""
    if cid in seen:
        raise BuildError("Dependency cycle: " + " -> ".join([*seen, cid]))
    if cid not in comps:
        raise BuildError(f"Unknown component {cid!r}" + (f" (needed by {seen[-1]})" if seen else ""))
    out: list[str] = []
    for d in comps[cid].get("depends", []):
        for x in closure(comps, d, (*seen, cid)):
            if x not in out:
                out.append(x)
    out.append(cid)
    return out


def files_of(comp: dict) -> list[str]:
    return list(comp.get("files", [])) + list(comp.get("requirements", []))


def read_text(rel: str) -> str:
    p = KIT / rel
    if not p.is_file():
        raise BuildError(f"Listed in manifest.toml but missing: starter_kit/{rel}")
    try:
        text = p.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise BuildError(f"Not UTF-8 text: starter_kit/{rel} (the kit ships text files only)") from None
    return text.replace("\r\n", "\n")


def check_private(files: dict[str, str]) -> None:
    bad = []
    for rel, text in files.items():
        t = text
        for ok in PRIVATE_OK:
            t = t.replace(ok, "")
        for rx in PRIVATE:
            m = rx.search(t)
            if m:
                line = t[:m.start()].count("\n") + 1
                bad.append(f"starter_kit/{rel}:{line}: {m.group(0)!r}")
    if bad:
        raise BuildError("Local paths or private names in kit files:\n  " + "\n  ".join(bad))


def check_coverage(listed: set[str]) -> None:
    """Every module of the package must belong to some component, or a partial
    download could miss a file that another file imports."""
    missing = sorted(p.relative_to(KIT).as_posix() for p in (KIT / "orbitkit").rglob("*.py")
                     if "__pycache__" not in p.parts and p.relative_to(KIT).as_posix() not in listed)
    if missing:
        raise BuildError("Python files not listed in any component of manifest.toml:\n  " + "\n  ".join(missing))
    src = {p.stem for p in (KIT / "notebooks_src").glob("*.py")}
    nbs = {Path(p).stem for p in listed if p.startswith("notebooks/")}
    if src - nbs:
        raise BuildError("Notebook sources with no component: " + ", ".join(sorted(src - nbs)))


def _module(rel: str) -> str:
    parts = rel[:-3].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _code(rel: str, text: str) -> str:
    if rel.endswith(".ipynb"):
        nb = json.loads(text)
        return "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    return text


def orbitkit_imports(rel: str, text: str, known: set[str]) -> set[str]:
    """orbitkit modules that a .py file or a notebook imports (anywhere, also
    inside functions)."""
    try:
        tree = ast.parse(_code(rel, text))
    except SyntaxError as e:
        raise BuildError(f"starter_kit/{rel}: {e}") from None
    me = _module(rel).split(".") if rel.endswith(".py") else []
    pkg = me if rel.endswith("__init__.py") else me[:-1]
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                mod = ".".join(pkg[:len(pkg) - (node.level - 1)] + ([node.module] if node.module else []))
            else:
                mod = node.module or ""
            if mod.split(".")[0] != "orbitkit":
                continue
            out.add(mod)
            out |= {f"{mod}.{a.name}" for a in node.names if f"{mod}.{a.name}" in known}
        elif isinstance(node, ast.Import):
            out |= {a.name for a in node.names if a.name.split(".")[0] == "orbitkit"}
    return out


def check_imports(comps: dict, files: dict[str, str]) -> None:
    """A partial download must never import a module it does not contain."""
    known = {_module(f) for f in files if f.endswith(".py")}
    bad = []
    for cid in comps:
        have = {f for d in closure(comps, cid) for f in files_of(comps[d])}
        mods = {_module(f) for f in have if f.endswith(".py")}
        for f in sorted(have):
            if f.endswith((".py", ".ipynb")):
                miss = orbitkit_imports(f, files[f], known) - mods
                if miss:
                    bad.append(f"{cid}: starter_kit/{f} imports {', '.join(sorted(miss))}")
    if bad:
        raise BuildError("A component would be downloaded without modules it imports (add a file or a "
                         "dependency in manifest.toml):\n  " + "\n  ".join(bad))


def rebuild_notebooks(check_only: bool = False) -> None:
    """Rebuild notebooks/ from notebooks_src/; with check_only, build into a
    temporary folder and fail if the committed notebooks differ."""
    import tempfile
    sys.path.insert(0, str(KIT / "tools"))
    try:
        import nbbuild
    finally:
        sys.path.pop(0)
    if not check_only:
        nbbuild.build_all(KIT / "notebooks")
        return
    with tempfile.TemporaryDirectory() as tmp:
        nbbuild.build_all(Path(tmp))
        def lf(path: Path) -> bytes:
            return path.read_bytes().replace(bytes([13, 10]), bytes([10]))
        stale = [p.name for p in sorted(Path(tmp).glob("*.ipynb"))
                 if not (KIT / "notebooks" / p.name).exists() or lf(KIT / "notebooks" / p.name) != lf(p)]
    if stale:
        raise BuildError("Notebooks out of date with notebooks_src/ (run without --check): " + ", ".join(stale))


def collect(manifest: dict) -> tuple[list[dict], dict[str, str]]:
    comps = manifest["components"]
    files: dict[str, str] = {}
    out = []
    for cid, c in comps.items():
        for key in ("title", "summary", "task", "kind"):
            if not c.get(key):
                raise BuildError(f"Component {cid!r} has no {key}")
        cl = closure(comps, cid)
        own = files_of(c)
        for rel in own:
            files.setdefault(rel, read_text(rel))
        out.append({"id": cid, "title": c["title"], "summary": c["summary"], "task": c["task"], "kind": c["kind"],
                    "depends": list(c.get("depends", [])), "closure": cl, "files": own,
                    "requirements": list(c.get("requirements", [])), "needs": dict(c.get("needs", {})),
                    "gpu": c.get("gpu", "no"),
                    "notebooks": [Path(f).stem for f in c.get("files", []) if f.endswith(".ipynb")]})
    check_coverage(set(files))
    check_private(files)
    check_imports(comps, files)
    for c in out:
        c["bytes"] = sum(len(files[f].encode("utf-8")) for f in c["files"])
        allf = {f for d in c["closure"] for f in files_of(comps[d])}
        c["closure_bytes"] = sum(len(files[f].encode("utf-8")) for f in allf)
    out.sort(key=lambda c: (TASK_ORDER.get(c["task"], 9), KIND_ORDER.get(c["kind"], 9), list(comps).index(c["id"])))
    return out, dict(sorted(files.items()))


def make_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, text in files.items():
            info = zipfile.ZipInfo(f"{TOP}/{rel}", ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, text.encode("utf-8"))
    return buf.getvalue()


def kit_version() -> str:
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', read_text("orbitkit/__init__.py"), re.M)
    if not m:
        raise BuildError("No __version__ in orbitkit/__init__.py")
    return m.group(1)


def patch_min() -> int:
    """Smallest grid side for patch models ("min_grid_px = patch"), from orbitkit/rules.py."""
    m = re.search(r"^PATCH_MIN\s*=\s*(\d+)", read_text("orbitkit/rules.py"), re.M)
    if not m:
        raise BuildError("No PATCH_MIN in orbitkit/rules.py")
    return int(m.group(1))


def build(out_dir: Path = OUT, write: bool = True, rebuild_nb: bool = True) -> dict:
    """write=False validates only (notebooks must already be up to date);
    rebuild_nb=False leaves starter_kit/notebooks/ untouched (tests)."""
    if rebuild_nb or not write:
        rebuild_notebooks(check_only=not write)
    manifest = load_manifest()
    comps, files = collect(manifest)
    data = make_zip(files)
    content_hash = hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()
    info = {
        "name": "Orbit-U Starter Kit",
        "version": kit_version(),
        "content_sha256": content_hash,
        "top_folder": TOP,
        "patch_min_px": patch_min(),
        "full_zip": {"file": ZIP_NAME, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                     "files": len(files)},
        "files_bundle": "files.json",
        "file_bytes": {f: len(t.encode("utf-8")) for f, t in files.items()},
        "components": comps,
    }
    if write:
        out_dir.mkdir(parents=True, exist_ok=True)
        _write(out_dir / "manifest.json", json.dumps(info, indent=1, ensure_ascii=False) + "\n")
        _write(out_dir / "files.json", json.dumps({"top_folder": TOP, "files": files}, ensure_ascii=False,
                                                  separators=(",", ":")) + "\n")
        p = out_dir / ZIP_NAME
        if not p.exists() or p.read_bytes() != data:
            p.write_bytes(data)
    return info


def _write(path: Path, text: str) -> None:
    if not path.exists() or path.read_text("utf-8") != text:
        path.write_text(text, "utf-8", newline="\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="validate only, write nothing")
    ap.add_argument("--out", type=Path, default=OUT, help="output folder (default web/starter-kit/)")
    a = ap.parse_args(argv)
    try:
        info = build(a.out, write=not a.check)
    except BuildError as e:
        print(f"build_starter_kit: {e}", file=sys.stderr)
        return 1
    z = info["full_zip"]
    print(f"Orbit-U Starter Kit {info['version']}: {len(info['components'])} components, {z['files']} files, "
          f"full ZIP {z['bytes'] / 1024:.0f} KB" + ("" if a.check else f" -> {a.out}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
