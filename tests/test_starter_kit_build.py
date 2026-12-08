# tests/test_starter_kit_build.py
"""Build of the Orbit-U Starter Kit downloads (scripts/build_starter_kit.py)
and the public page that serves them (web/starter-kit.html, D34).

Standard library only: the kit's own tests (starter_kit/tests/) need the kit's
scientific stack and run from the kit folder in their own environment.
"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

_spec = importlib.util.spec_from_file_location("build_starter_kit", ROOT / "scripts" / "build_starter_kit.py")
bsk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bsk)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("starter_kit_web")
    info = bsk.build(out, write=True, rebuild_nb=False)
    return out, info


def test_check_mode_passes_on_the_repository():
    # manifest valid, every file present, notebooks in sync with their sources,
    # no private paths, every partial download self-contained
    assert bsk.main(["--check"]) == 0


def test_committed_downloads_are_up_to_date(built):
    """web/starter-kit/ must be rebuilt whenever the kit changes."""
    out, _ = built
    for name in ("manifest.json", "files.json", bsk.ZIP_NAME):
        committed = WEB / "starter-kit" / name
        assert committed.exists(), f"run python scripts/build_starter_kit.py ({name} missing)"
        assert committed.read_bytes() == (out / name).read_bytes(), \
            f"web/starter-kit/{name} is stale: run python scripts/build_starter_kit.py"


def test_build_is_deterministic(built, tmp_path):
    out, _ = built
    bsk.build(tmp_path, write=True, rebuild_nb=False)
    for name in ("manifest.json", "files.json", bsk.ZIP_NAME):
        assert (tmp_path / name).read_bytes() == (out / name).read_bytes()


def test_manifest_closures_and_files(built):
    out, info = built
    comps = {c["id"]: c for c in info["components"]}
    files = json.loads((out / "files.json").read_text("utf-8"))["files"]
    for cid, c in comps.items():
        cl = c["closure"]
        assert cl[0] == "core" and cl[-1] == cid and len(set(cl)) == len(cl)
        for i, d in enumerate(cl):              # dependencies come before what needs them
            assert set(comps[d]["depends"]) <= set(cl[:i])
        for f in c["files"] + c["requirements"]:
            assert f in files
    # model components pull in their task and, for neural models, the deep-learning base
    assert {"pixelmap", "infra-dl", "infra-tabular"} <= set(comps["px-contextcnn"]["closure"])
    assert "infra-dl" not in comps["px-rf"]["closure"]
    assert info["patch_min_px"] > 0
    assert sum(info["file_bytes"].values()) == sum(len(t.encode("utf-8")) for t in files.values())


def test_full_zip_matches_the_bundle(built):
    out, info = built
    files = json.loads((out / "files.json").read_text("utf-8"))["files"]
    data = (out / bsk.ZIP_NAME).read_bytes()
    assert info["full_zip"]["bytes"] == len(data)
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.testzip() is None
    names = z.namelist()
    assert all(n.startswith(bsk.TOP + "/") for n in names)
    assert sorted(n.split("/", 1)[1] for n in names) == sorted(files)
    for n in names:
        assert z.read(n).decode("utf-8") == files[n.split("/", 1)[1]]
    # nothing that a run writes, and no data, ever ships
    assert not [n for n in names if re.search(r"(^|/)(results|cache)/|\.(h5|tif|npz|pt|joblib)$|orbitkit\.toml$", n)]


def test_private_paths_are_refused():
    with pytest.raises(bsk.BuildError, match="Local paths"):
        bsk.check_private({"a.py": "x = r'C:\\Users\\someone\\data'\n"})
    with pytest.raises(bsk.BuildError, match="Local paths"):
        bsk.check_private({"b.ipynb": '{"text": "/home/alice/fusion"}'})
    bsk.check_private({"LICENSE": "Copyright (c) [NAMA PENCIPTA]\n"})


def test_missing_import_and_cycles_are_refused():
    comps = {"core": {"depends": [], "files": ["orbitkit/__init__.py", "orbitkit/nb.py"]},
             "model": {"depends": ["core"], "files": ["orbitkit/m.py"]}}
    files = {"orbitkit/__init__.py": "", "orbitkit/nb.py": "",
             "orbitkit/m.py": "from . import nb\nfrom .px import deep\n", "orbitkit/px/deep.py": ""}
    with pytest.raises(bsk.BuildError, match="orbitkit.px"):
        bsk.check_imports(comps, files)
    with pytest.raises(bsk.BuildError, match="cycle"):
        bsk.closure({"a": {"depends": ["b"]}, "b": {"depends": ["a"]}}, "a")
    with pytest.raises(bsk.BuildError, match="Unknown component"):
        bsk.closure({"a": {"depends": ["nope"]}}, "a")


# ---------------------------------------------------------------- the web page

EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")


def test_page_is_public_static_and_emoji_free():
    html = (WEB / "starter-kit.html").read_text("utf-8")
    for needed in ('id="dlFull"', 'href="starter-kit/orbitu-starter-kit.zip"', 'id="picker"', 'id="needs"',
                   'id="dlSel"', 'src="icons.js', 'src="starter-kit.js'):
        assert needed in html
    js = (WEB / "starter-kit.js").read_text("utf-8")
    # no authenticated API: only the public health ping and the static files
    targets = re.findall(r"fetch\(\s*([^,)]+)", js)
    assert targets and all(t.strip() == "'/api/health'" or t.strip().startswith("BASE +") for t in targets), targets
    assert set(re.findall(r"/api/[\w/-]*", js)) == {"/api/health"}
    assert "const BASE = 'starter-kit/'" in js
    for name in ("starter-kit.html", "starter-kit.js", "starter-kit.css"):
        assert not EMOJI.search((WEB / name).read_text("utf-8")), name


def test_page_is_linked_from_models_home_and_app():
    assert 'href="starter-kit.html"' in (WEB / "models.html").read_text("utf-8")
    home = (WEB / "index.html").read_text("utf-8")
    assert home.count('href="starter-kit.html"') >= 2          # final call to action and footer
    assert 'href="starter-kit.html"' in (WEB / "app.js").read_text("utf-8")
    icons = (WEB / "icons.js").read_text("utf-8")
    for k in ("download", "check", "terminal", "database", "notebook", "box"):
        assert re.search(rf"^\s*{k}:", icons, re.M), k


def test_docker_image_keeps_the_zip():
    rules = (ROOT / ".dockerignore").read_text("utf-8").splitlines()
    assert "*.zip" in rules and "!web/starter-kit/*.zip" in rules
    assert rules.index("!web/starter-kit/*.zip") > rules.index("*.zip")
