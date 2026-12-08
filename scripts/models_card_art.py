"""Card art for the Models page home: a neon map of the study area and the app screenshot.

Used by build_models_content.py; writes web/models/<study>/card-map.webp and
card-app.webp.

The map is drawn from the model repo's own artefacts, which are only read:
  - Jabodetabek: land mask (artefak/kondisi_awal.npz "darat") and historical
    flood frequency (artefak/normal.npz "hist_mentah").
  - Wajo: flood frequency, study area and permanent water (artefak/freq_map.npz).
It uses the landing page globe's palette (web/landing.js GLOBE): dark ocean
#07101f, green land #123d2c, and a bright cyan coastline with a tight glow and a
wide halo. On top: two smoothed flood-frequency contours, and permanent water
(lakes) cut out of the land with a glowing shore.

The screenshot is a cropped PNG in scripts/models_src/shots/<study>.png, taken
from the deployed Streamlit app (Streamlit's own toolbar and badges hidden).
Retake it when the app's look changes.

Needs numpy and Pillow (the build's separate venv, not DataLab's venv/).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

MAP_W, MAP_H = 1000, 625          # 16:10, the card's visual area
SHOT_W = 1000
QUALITY = 82

OCEAN = np.array([7, 16, 31], float)           # GLOBE.ocean  #07101f
LAND = np.array([18, 61, 44], float)           # GLOBE.land   #123d2c
CYAN = np.array([0, 240, 255], float)
CORE = np.array([170, 252, 255], float)


def _img(a: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8))


def _arr(im: Image.Image) -> np.ndarray:
    return np.asarray(im, float) / 255


def _blur(a, r):
    return _arr(_img(a.astype(float)).filter(ImageFilter.GaussianBlur(r)))


def _resize(a, w, h):
    return _arr(_img(a.astype(np.float32)).resize((w, h), Image.BILINEAR))


def _smooth(a, r, thr):
    """Blur, then threshold: turns noisy pixels into clean, rounded shapes."""
    return _blur(a, r) >= thr


def _line(mask, width=1):
    e = np.zeros(mask.shape, bool)
    e[1:, :] |= mask[1:, :] != mask[:-1, :]
    e[:, 1:] |= mask[:, 1:] != mask[:, :-1]
    e = e.astype(float)
    if width > 1:
        e = _arr(_img(e).filter(ImageFilter.MaxFilter(width)))
    return e


def _neon(edge, strength=1.0):
    return [(_blur(edge, 10) * 0.9 * strength, CYAN),
            (_blur(edge, 3) * 0.8 * strength, CYAN),
            (edge * 0.85 * strength, CORE)]


def _compose(land, layers) -> Image.Image:
    img = np.where(land[..., None], LAND, OCEAN).astype(float)
    for a, rgb in layers:                       # additive light on land and ocean
        img += a[..., None] * rgb
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def _window(im: Image.Image, left: float, top: float) -> Image.Image:
    """A MAP_W x MAP_H window at pixel scale (a zoom when the render is larger)."""
    w, h = im.size
    x0, y0 = round((w - MAP_W) * left), round((h - MAP_H) * top)
    return im.crop((x0, y0, x0 + MAP_W, y0 + MAP_H))


def _crop(im: Image.Image, top: float) -> Image.Image:
    """16:10 window; `top` is where it starts, as a fraction of the free height."""
    w, h = im.size
    ch = round(w * MAP_H / MAP_W)
    y0 = round(max(0, h - ch) * top)
    return im.crop((0, y0, w, y0 + ch)).resize((MAP_W, MAP_H), Image.LANCZOS)


def _map_jabodetabek(repo: Path) -> Image.Image:
    with np.load(repo / "artefak" / "kondisi_awal.npz") as z:
        land = z["darat"]
    with np.load(repo / "artefak" / "normal.npz") as z:
        hist = np.nan_to_num(z["hist_mentah"].astype(np.float32)).clip(0, 1)
    W = H = 1700                                      # rendered large, then zoomed on the bay
    landf = _smooth(_resize(land, W, H) >= 0.5, 2, 0.5)
    histf = np.where(landf, _resize(hist, W, H), 0)
    hi = _smooth(histf, 3, 0.45) & landf
    mid = _smooth(histf, 4, 0.2) & landf
    layers = [(_blur(hi, 4) * 0.3, CYAN)]
    layers += _neon(_line(mid), 0.3) + _neon(_line(hi), 0.55) + _neon(_line(landf, 3), 1.0)
    return _window(_compose(landf, layers), 0.62, 0.0)  # Jakarta Bay to Tanjung Karawang


def _map_wajo(repo: Path) -> Image.Image:
    with np.load(repo / "artefak" / "freq_map.npz") as z:
        freq = (np.nan_to_num(z["frekuensi"]) / 100).astype(np.float32)
        aoi, perm = z["irisan"], z["permanen"]
    h, w = freq.shape
    W = 1000
    H = round(h * W / w)
    aoif = _smooth(_resize(aoi, W, H) >= 0.5, 3, 0.5)
    permf = _smooth(_resize(perm, W, H), 3, 0.5)
    ff = np.where(aoif, _resize(freq, W, H), 0)
    hi = _smooth(ff, 5, 0.5) & aoif
    mid = _smooth(ff, 6, 0.25) & aoif
    land = aoif & ~permf                              # study area minus the lakes
    layers = [(_blur(permf, 6) * 0.35, CYAN), (permf * 0.12, CYAN)]
    layers += (_neon(_line(mid), 0.3) + _neon(_line(hi), 0.55)
               + _neon(_line(permf, 3), 1.0) + _neon(_line(aoif, 3), 0.9))
    return _crop(_compose(land, layers), 0.72)         # Lake Tempe and the coast


MAPS = {"jabodetabek": _map_jabodetabek, "wajo": _map_wajo}


def build_card_art(sid: str, repo: Path, shots_dir: Path, out_dir: Path) -> dict:
    """Write card-map.webp and card-app.webp; return the card's image fields."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = {}
    if sid in MAPS and (repo / "artefak").is_dir():
        MAPS[sid](repo).save(out_dir / "card-map.webp", "WEBP", quality=QUALITY, method=6)
        fields["map"] = "card-map.webp"
    shot = shots_dir / f"{sid}.png"
    if shot.is_file():
        im = Image.open(shot).convert("RGB")
        im = im.resize((SHOT_W, round(im.height * SHOT_W / im.width)), Image.LANCZOS)
        im.save(out_dir / "card-app.webp", "WEBP", quality=QUALITY, method=6)
        fields["shot"] = "card-app.webp"
    return fields
