#!/usr/bin/env python3
"""Build the content of the Models page (web/models.html) from the research notebooks.

Reads the two notebooks that use Orbit-U DataLab's fused HDF5 files, maps their
cells onto the page's uniform stages (see scripts/models_src/<study>.toml) and
writes, per study, into web/models/<study>/:

    meta.json              stages, sections, models, results (small, loaded first)
    stage-<slug>.json      notebook cells of one stage   (loaded when opened)
    model-<slug>.json      notebook cells of one model   (loaded when opened)
    img/cNNN-K.webp        image outputs, recompressed
    the_notebook.ipynb     scrubbed copy for download

plus web/models/index.json (the two study cards) and, per study, the card art
(card-map.webp: neon map from the model repo's artefak/; card-app.webp: the app
screenshot in scripts/models_src/shots/), see scripts/models_card_art.py.

Hand-written text (stage/model summaries, results tables, decisions) lives in the
TOML files; everything else comes from the notebook, so the page always matches
it. Rebuild after a notebook changes.

The notebooks themselves are only read, never modified. Private paths
(C:\\Users\\<name>\\...), kernel names and study-specific strings listed in the
TOML are scrubbed from every output, including the downloadable copy, and the
build fails if a denied pattern survives.

Dependencies (keep them out of DataLab's venv/; use a separate venv):
    pip install Pillow markdown-it-py numpy

Usage, from the repo root:
    python scripts/build_models_content.py
    python scripts/build_models_content.py --wajo ../watch_wajo/the_notebook.ipynb \\
        --jabodetabek ../water-on-jabodetabek/the_notebook.ipynb
"""
from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import html
import io
import json
import re
import shutil
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path

from markdown_it import MarkdownIt
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from models_card_art import build_card_art  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = Path(__file__).resolve().parent / "models_src"
STUDIES = ("jabodetabek", "wajo")          # order of the cards on the page
# Uniform sub-steps of every model page; titles live in web/models.js.
MODEL_STEPS = ("concept", "input", "architecture", "training", "results", "tradeoffs")

IMG_MAX_W = 1800          # px; wider figures are downscaled
IMG_QUALITY = 80          # WebP quality
TEXT_MAX = 12_000         # chars per text output before it is cut

# Patterns that must not appear anywhere in the published files.
DENY = [
    re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?!~)", re.I),
    re.compile(r"/home/[A-Za-z]", re.I),
    re.compile(r"BigData", re.I),
    re.compile(r"notyou", re.I),
    re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"),
]

# ---------------------------------------------------------------- scrubbing
USER_PATH = re.compile(r"[A-Za-z]:([\\/]+)Users\1[^\\/\s\"'<>]+", re.I)
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class Scrubber:
    """Removes private paths and applies the study's literal replacements."""

    def __init__(self, cfg: dict):
        self.replace = [(r["from"], r["to"]) for r in cfg.get("replace", [])]
        self.drop_lines = [re.compile(p) for p in cfg.get("drop_lines", [])]

    def text(self, s: str) -> str:
        s = USER_PATH.sub(lambda m: "~", s)
        for a, b in self.replace:
            s = s.replace(a, b)
        return s

    def lines(self, s: str) -> str:
        """Stream text: drop configured lines (and the line right after a dropped
        warning, which is the source line Python prints with it)."""
        if not self.drop_lines:
            return s
        out, skip_next = [], False
        for line in s.split("\n"):
            if skip_next and line.startswith("  "):
                skip_next = False
                continue
            skip_next = False
            if any(p.search(line) for p in self.drop_lines):
                skip_next = True
                continue
            out.append(line)
        return "\n".join(out)


# ---------------------------------------------------------------- sanitizing
class Sanitizer(HTMLParser):
    """Whitelist HTML filter for notebook tables and rendered markdown."""

    TAGS = {"table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption", "p", "br",
            "hr", "ul", "ol", "li", "strong", "em", "b", "i", "code", "pre", "blockquote",
            "h3", "h4", "h5", "h6", "a", "span", "div", "sup", "sub", "del", "s"}
    VOID = {"br", "hr"}
    DROP = {"style", "script", "iframe", "object", "embed", "svg", "math", "form"}
    ALIGN = re.compile(r"^\s*text-align:\s*(left|right|center)\s*;?\s*$")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.dropping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.DROP:
            self.dropping += 1
            return
        if self.dropping or tag not in self.TAGS:
            return
        keep = []
        a = dict(attrs)
        if tag in ("th", "td"):
            for k in ("colspan", "rowspan"):
                if a.get(k, "").isdigit():
                    keep.append(f'{k}="{a[k]}"')
            if a.get("style") and self.ALIGN.match(a["style"]):
                keep.append(f'style="{html.escape(a["style"])}"')
        if tag == "a":
            href = (a.get("href") or "").strip()
            if re.match(r"^(https?://|#)", href):
                keep.append(f'href="{html.escape(href)}"')
                if href.startswith("http"):
                    keep.append('target="_blank" rel="noopener noreferrer"')
        self.out.append(f"<{tag}{' ' if keep else ''}{' '.join(keep)}>")

    def handle_endtag(self, tag):
        if tag in self.DROP:
            self.dropping = max(0, self.dropping - 1)
            return
        if self.dropping or tag not in self.TAGS or tag in self.VOID:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.dropping:
            self.out.append(html.escape(data, quote=False))

    @classmethod
    def clean(cls, s: str) -> str:
        p = cls()
        p.feed(s)
        p.close()
        return "".join(p.out).strip()


MD = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table")


def render_md(text: str) -> str:
    # Notebook headings sit under the page's own headings: h1/h2 -> h3, etc.
    text = re.sub(r"^(#{1,6})(\s)", lambda m: "#" * min(6, len(m.group(1)) + 2) + m.group(2),
                  text, flags=re.M)
    return Sanitizer.clean(MD.render(text))


def fix_mojibake(s: str) -> str:
    """'â€”' and friends: UTF-8 read as cp1252. Both notebooks are clean today;
    this keeps a future re-save from showing garbage on the page."""
    if "â€" not in s and "Ã" not in s:
        return s
    try:
        return s.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s.replace("â€”", "—").replace("â€“", "–")


def joined(v) -> str:
    return "".join(v) if isinstance(v, list) else (v or "")


def clean_stream(s: str) -> str:
    s = ANSI.sub("", s)
    # Progress bars rewrite the line with '\r'; keep what was finally shown.
    lines = []
    for line in s.split("\n"):
        parts = [p for p in line.split("\r") if p.strip()]
        lines.append(parts[-1] if parts else "")
    return "\n".join(lines).rstrip()


def cut(s: str) -> str:
    if len(s) <= TEXT_MAX:
        return s
    return s[:TEXT_MAX].rstrip() + f"\n… [{len(s) - TEXT_MAX:,} karakter berikutnya dipotong; lihat notebook]"


def ranges(spec) -> list[int]:
    """'4-54' / '1-2,7' / [3, 5] -> list of cell indices."""
    if isinstance(spec, int):
        return [spec]
    if isinstance(spec, list):
        return [i for s in spec for i in ranges(s)]
    out = []
    for part in str(spec).split(","):
        a, _, b = part.strip().partition("-")
        out.extend(range(int(a), int(b or a) + 1))
    return out


HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(.+)$")


# ---------------------------------------------------------------- study build
class Study:
    def __init__(self, sid: str, nb_path: Path, out_root: Path):
        self.id = sid
        self.cfg = tomllib.loads((SRC_DIR / f"{sid}.toml").read_text(encoding="utf-8"))
        self.nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.out = out_root / sid
        self.scrub = Scrubber(self.cfg)
        self.title_rules = [(re.compile(r["pattern"]), r["to"]) for r in self.cfg.get("title_rules", [])]
        self.overrides = {int(k): v for k, v in self.cfg.get("cell_override", {}).items()}
        self.images: dict[tuple[int, int], dict] = {}
        self.img_bytes = 0

    # ---- notebook access -------------------------------------------------
    def cell(self, i: int) -> dict:
        c = self.nb["cells"][i]
        if i in self.overrides and "source" in self.overrides[i]:
            c = dict(c, source=self.overrides[i]["source"])
        return c

    def src(self, i: int) -> str:
        return fix_mojibake(self.scrub.text(joined(self.cell(i)["source"])))

    def title(self, t: str) -> str:
        t = fix_mojibake(self.scrub.text(t)).strip()
        for pat, to in self.title_rules:
            t = pat.sub(to, t)
        return t.strip()

    # ---- outputs ----------------------------------------------------------
    def image(self, ci: int, oi: int, b64: str) -> dict:
        key = (ci, oi)
        if key not in self.images:
            im = Image.open(io.BytesIO(base64.b64decode(b64)))
            if im.mode in ("P", "LA"):
                im = im.convert("RGBA")
            if im.width > IMG_MAX_W:
                im = im.resize((IMG_MAX_W, round(im.height * IMG_MAX_W / im.width)), Image.LANCZOS)
            name = f"c{ci:03d}-{oi}.webp"
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=IMG_QUALITY, method=6)
            (self.out / "img").mkdir(parents=True, exist_ok=True)
            (self.out / "img" / name).write_bytes(buf.getvalue())
            self.img_bytes += buf.tell()
            self.images[key] = {"t": "img", "src": f"img/{name}", "w": im.width, "h": im.height}
        return self.images[key]

    def outputs(self, ci: int, pick=None, grep=None) -> list[dict]:
        res = []
        grep_re = re.compile(grep) if grep else None
        for oi, o in enumerate(self.cell(ci).get("outputs", [])):
            if pick is not None and oi not in pick:
                continue
            kind = o.get("output_type")
            data = o.get("data", {})
            if kind == "stream":
                t = self.scrub.lines(clean_stream(self.scrub.text(joined(o.get("text")))))
                if grep_re:
                    t = "\n".join(l for l in t.split("\n") if grep_re.search(l))
                if t.strip():
                    res.append({"t": "text", "text": cut(t)})
            elif kind == "error":
                tb = clean_stream("\n".join(o.get("traceback", [])))
                res.append({"t": "err", "text": cut(self.scrub.text(tb))})
            elif "application/vnd.jupyter.widget-view+json" in data:
                continue                      # tqdm widget; its text twin is noise
            elif "image/png" in data or "image/jpeg" in data:
                res.append(self.image(ci, oi, joined(data.get("image/png") or data.get("image/jpeg"))))
            elif "text/html" in data:
                h = Sanitizer.clean(self.scrub.text(joined(data["text/html"])))
                h = re.sub(r">\s+<", "><", h)          # pandas indents every tag
                for a, b in self.cfg.get("html_replace", {}).get(str(ci), []):
                    h = h.replace(a, b)
                if h:
                    res.append({"t": "table", "html": h})
            elif "text/plain" in data:
                t = clean_stream(self.scrub.text(joined(data["text/plain"])))
                if t.strip():
                    res.append({"t": "text", "text": cut(t)})
        return res

    def code_cell(self, ci: int, pick=None, grep=None, show_code=True) -> dict:
        c = self.cell(ci)
        src = self.src(ci)
        d = {"t": "code", "i": ci, "n": c.get("execution_count"),
             "lines": src.count("\n") + 1 if src else 0,
             "out": self.outputs(ci, pick, grep)}
        if show_code:
            d["src"] = src          # plain text; web/models.js highlights it
        if pick is not None or grep:
            d["partial"] = True
        return d

    # ---- sections from a range of cells ----------------------------------
    @staticmethod
    def is_chapter_heading(line: str) -> bool:
        """'## 1. Setup & Preparation' (a number without a dot part)."""
        m = HEADING.match(line)
        n = NUMBERED.match(m.group(2)) if m else None
        return bool(n) and "." not in n.group(1)

    def build_block(self, block: dict) -> list[dict]:
        """Turn a cell range into sections, splitting at numbered sub-headings
        ('2.10 ...'). A chapter heading ('3. Data Preparation') opens an intro
        section. merge=true keeps the whole range in one section."""
        merge = block.get("merge", False)
        sections: list[dict] = []
        cur = None

        def new(anchor, chapter, title, aux=False):
            nonlocal cur
            cur = {"anchor": anchor, "chapter": chapter, "title": title, "aux": aux, "cells": []}
            sections.append(cur)

        if merge:
            new(block["anchor"], block.get("chapter", ""), block["title"], block.get("aux", False))

        def add_md(ci, text):
            text = text.strip("\n")
            if not text.strip():
                return
            if cur is None:
                new(block.get("anchor", f"c{ci}"), block.get("chapter", ""), block.get("title", ""))
            cur["cells"].append({"t": "md", "i": ci, "html": render_md(text)})

        for ci in ranges(block["cells"]):
            c = self.cell(ci)
            if c["cell_type"] == "markdown":
                text = self.src(ci)
                if merge:
                    # the section title already names the chapter
                    text = "\n".join(l for l in text.split("\n") if not self.is_chapter_heading(l))
                    add_md(ci, text)
                    continue
                buf: list[str] = []
                for line in text.split("\n"):
                    m = HEADING.match(line)
                    n = NUMBERED.match(m.group(2)) if m else None
                    if n:
                        add_md(ci, "\n".join(buf))
                        buf = []
                        num, rest = n.group(1), self.title(n.group(2))
                        chapter = num.split(".")[0]
                        new(num, chapter, rest)
                        continue
                    buf.append(line)
                add_md(ci, "\n".join(buf))
            elif c["cell_type"] == "code":
                src = joined(c["source"])
                if not src.strip() and not c.get("outputs"):
                    continue
                mark = block.get("split_code")
                if mark and not merge:
                    m = re.search(mark, src, re.M)
                    if m:
                        new(f"{block.get('chapter', '')}-{m.group('n')}",
                            block.get("chapter", ""), self.title(m.group("title")))
                if cur is None:
                    new(block.get("anchor", f"c{ci}"), block.get("chapter", ""), block.get("title", ""))
                cur["cells"].append(self.code_cell(ci))
        # a chapter heading followed directly by its first sub-heading leaves an
        # empty intro section
        sections = [s for s in sections if s["cells"]]
        notes = self.cfg.get("section_notes", {})
        for s in sections:
            if s["anchor"] in notes:
                s["note"] = notes[s["anchor"]]
            if block.get("title_override", {}).get(s["anchor"]):
                s["title"] = block["title_override"][s["anchor"]]
        return sections

    def refs(self, refs: list[dict]) -> list[dict]:
        """Explicit cell list for model pages: {cell, out?, grep?, code?}."""
        res = []
        for r in refs:
            ci = r["cell"]
            c = self.cell(ci)
            if c["cell_type"] == "markdown":
                res.append({"t": "md", "i": ci, "html": render_md(self.src(ci))})
            else:
                res.append(self.code_cell(ci, r.get("out"), r.get("grep"), r.get("code", True)))
        return res

    # ---- outputs ----------------------------------------------------------
    def write_json(self, name: str, obj) -> int:
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        (self.out / name).write_text(data, encoding="utf-8")
        return len(data.encode("utf-8"))

    def clean_notebook(self) -> int:
        nb = copy.deepcopy(self.nb)
        nb["metadata"] = {
            "kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
            "language_info": {k: v for k, v in nb["metadata"].get("language_info", {}).items()
                              if k in ("name", "version", "file_extension", "mimetype",
                                       "pygments_lexer", "codemirror_mode", "nbconvert_exporter")},
        }
        for i, c in enumerate(nb["cells"]):
            c["metadata"] = {k: v for k, v in c.get("metadata", {}).items() if k == "tags"}
            if i in self.overrides and "source" in self.overrides[i]:
                c["source"] = self.overrides[i]["source"]
            c["source"] = self.scrub.text(joined(c["source"]))
            for o in c.get("outputs", []):
                if "text" in o:
                    o["text"] = self.scrub.lines(self.scrub.text(joined(o["text"])))
                for mime in ("text/plain", "text/html", "text/markdown"):
                    if mime in o.get("data", {}):
                        o["data"][mime] = self.scrub.text(joined(o["data"][mime]))
                if "traceback" in o:
                    o["traceback"] = [self.scrub.text(t) for t in o["traceback"]]
        data = json.dumps(nb, ensure_ascii=False, indent=1) + "\n"
        (self.out / "the_notebook.ipynb").write_text(data, encoding="utf-8")
        return len(data.encode("utf-8"))

    def build(self) -> dict:
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        cfg = self.cfg
        sizes = {}

        stages_meta = []
        for st in cfg["stages"]:
            sections = []
            for block in st.get("blocks", []):
                sections.extend(self.build_block(block))
            # an anchor must be unique within the stage
            seen = set()
            for s in sections:
                while s["anchor"] in seen:
                    s["anchor"] += "b"
                seen.add(s["anchor"])
            fname = f"stage-{st['slug']}.json"
            sizes[fname] = self.write_json(fname, {"slug": st["slug"], "sections": sections})
            stages_meta.append({
                "slug": st["slug"], "n": st["n"],
                "chapters": st.get("chapters", ""), "summary": st.get("summary", {}),
                "points": st.get("points", []),
                "file": fname,
                "sections": [{"anchor": s["anchor"], "chapter": s["chapter"], "title": s["title"],
                              "aux": s["aux"], "cells": len(s["cells"])} for s in sections],
            })

        models_meta = []
        for m in cfg.get("models", []):
            unknown = set(m["steps"]) - set(MODEL_STEPS)
            if unknown:
                raise SystemExit(f"{self.id}/{m['slug']}: unknown model steps {sorted(unknown)}")
            steps = []
            for slug in MODEL_STEPS:
                step = m["steps"].get(slug, {})
                steps.append({"slug": slug, "text": step.get("text", {}),
                              "facts": step.get("facts", []),
                              "cells": self.refs(step.get("cells", []))})
            fname = f"model-{m['slug']}.json"
            sizes[fname] = self.write_json(fname, {"slug": m["slug"], "steps": steps})
            models_meta.append({k: m[k] for k in m if k != "steps"} | {
                "file": fname,
                "steps": list(MODEL_STEPS)})

        nb_size = self.clean_notebook()
        meta = {
            "id": self.id,
            **{k: cfg[k] for k in ("title", "region", "predicts", "app_url", "repo_note",
                                  "card", "data_note") if k in cfg},
            "notebook": {"href": "the_notebook.ipynb", "bytes": nb_size,
                         "cells": len(self.nb["cells"])},
            "stages": stages_meta,
            "models": models_meta,
            "results": cfg.get("results", {}),
            "significance": cfg.get("significance", []),
            "decision": cfg.get("decision", {}),
        }
        sizes["meta.json"] = self.write_json("meta.json", meta)
        return {"meta": meta, "sizes": sizes, "img_bytes": self.img_bytes,
                "images": len(self.images), "nb_bytes": nb_size}


# ---------------------------------------------------------------- checks
def walk_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_strings(v)


def deny_check(out_root: Path) -> list[str]:
    bad = []
    for p in sorted(out_root.rglob("*")):
        if p.suffix not in (".json", ".ipynb"):
            continue
        for s in walk_strings(json.loads(p.read_text(encoding="utf-8"))):
            if s.startswith("iVBOR") or len(s) > 200_000:   # base64 images in the .ipynb
                continue
            for pat in DENY:
                m = pat.search(s)
                if m:
                    bad.append(f"{p.relative_to(out_root)}: {pat.pattern!r} -> …{s[max(0, m.start()-30):m.end()+30]!r}…")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--wajo", type=Path, default=ROOT.parent / "watch_wajo" / "the_notebook.ipynb")
    ap.add_argument("--jabodetabek", type=Path,
                    default=ROOT.parent / "water-on-jabodetabek" / "the_notebook.ipynb")
    ap.add_argument("--out", type=Path, default=ROOT / "web" / "models")
    args = ap.parse_args(argv)
    out_root: Path = args.out.resolve()
    if out_root.name != "models" or out_root.parent.name != "web":
        ap.error("--out must be a web/models directory (the build replaces its study folders)")
    out_root.mkdir(parents=True, exist_ok=True)

    paths = {"wajo": args.wajo, "jabodetabek": args.jabodetabek}
    cards, digest = [], hashlib.sha256()
    for sid in STUDIES:
        if not paths[sid].is_file():
            print(f"notebook not found for {sid}: {paths[sid]}", file=sys.stderr)
            return 2
        r = Study(sid, paths[sid], out_root).build()
        meta = r["meta"]
        art = build_card_art(sid, paths[sid].parent, SRC_DIR / "shots", out_root / sid)
        cards.append({"id": sid, **{k: meta[k] for k in ("title", "region", "predicts", "app_url", "card")
                                    if k in meta}, **art})
        total_json = sum(r["sizes"].values())
        print(f"{sid:12s} json {total_json/1024:7.1f} KB in {len(r['sizes'])} files "
              f"(largest {max(r['sizes'].values())/1024:.1f} KB) | {r['images']} images "
              f"{r['img_bytes']/1024:7.1f} KB | notebook {r['nb_bytes']/1024/1024:.1f} MB")
        for p in sorted((out_root / sid).rglob("*")):
            if p.is_file() and p.suffix != ".ipynb":
                digest.update(p.name.encode())
                digest.update(p.read_bytes())

    index = {"build": digest.hexdigest()[:10], "studies": cards}
    (out_root / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n",
                                         encoding="utf-8")
    bad = deny_check(out_root)
    if bad:
        print("\nDenied patterns found in the output:", *bad, sep="\n  ", file=sys.stderr)
        return 1
    print(f"build {index['build']} -> {out_root.relative_to(ROOT)}  (no private patterns found)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
