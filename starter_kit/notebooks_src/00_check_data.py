# Orbit-U Starter Kit: notebook 00 (source; built into notebooks/00_check_data.ipynb)

# %% [markdown]
# # 00 · Check your data
#
# This notebook looks at the folder with your DataLab downloads and tells you:
#
# - which **series** it found (a fusion strategy and processing level, for example `HYBRID/PROCESSED`),
#   how many dates each has, and which one the kit will use;
# - which **layers** are present (Sentinel-1 VV/VH, MODIS FLOOD/NDWI/NDVI, GPM rain) and on which dates;
# - the **Sentinel-1 tracks** (orbit direction and relative orbit) found in the acquisition times;
# - which **components** of the kit can run on this data, and for those that cannot, why and what to download.
#
# Nothing is modified in your data folder. ZIP downloads are read in place: only the files the kit
# needs are extracted, once, into a `.orbitkit_unzipped` folder next to each ZIP.
#
# **Before you start:** download one or more datasets from DataLab (the fusion files are enough; GOLD
# COG files also work), put them in one folder, and set `DATA_FOLDER` below. If you already ran
# `python -m orbitkit init FOLDER` in a terminal, leave it as `None`.

# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

from orbitkit import nb, plotting

DATA_FOLDER = None      # for example r"D:/downloads/datalab"  (None = use orbitkit.toml)
MODE = "quick"          # "quick" for a first look, "full" for the final run

# %% [markdown]
# ## 1. Create the configuration file
#
# The kit keeps all settings in one file, `orbitkit.toml`, in the kit folder. The cell below writes it
# for `DATA_FOLDER` if it does not exist yet. Almost every value is `"auto"`: the notebooks derive it
# from the data and print the reason. Open the file to see the detected values as comments, and change
# anything you want to fix by hand.

# %%
if DATA_FOLDER:
    nb.init(DATA_FOLDER, mode=MODE)

# %% [markdown]
# ## 2. What is in the folder
#
# The table *Series found* lists every combination of fusion strategy and processing level. The kit
# works on one series at a time; `*` marks the one with the most usable dates. To use another one,
# set `[data] series` in `orbitkit.toml`.
#
# *Label-ready observations* are dates whose label layer (Sentinel-1 VV, or MODIS FLOOD when there is
# no Sentinel-1) has enough valid pixels to draw a water map. The modelling tasks need a minimum
# number of these.

# %%
profile, table = nb.check(DATA_FOLDER, mode=MODE)

# %% [markdown]
# ## 3. Which layer is available on which date
#
# Each row is one layer of one series; each square a date. Light squares are dates where the layer is
# mostly empty (cloud for MODIS, outside the swath for Sentinel-1). Gaps between squares are dates
# without an observation.

# %%
plotting.setup()
if len(table):
    plotting.availability(table, profile.chosen_series, save_name=None)

# %% [markdown]
# ## 4. Observations of the chosen series
#
# One row per date. `s1_cov`, `flood_cov` and `ndwi_cov` are valid fractions of the whole grid;
# `s1_offset_days` is set for FULL_COVERAGE files, where a Sentinel-1 scene may be borrowed from a
# nearby day (the kit only uses same-day Sentinel-1 for labels unless you change
# `[label] max_s1_offset_days`).

# %%
cols = [c for c in ["date", "level", "layout", "acq_utc", "satellite", "abs_orbit", "s1_offset_days",
                    "s1_cov", "flood_cov", "ndwi_cov", "has_rain"] if c in table]
chosen = table[table["series"] == profile.chosen_series][cols] if len(table) else table
chosen.round(3)

# %% [markdown]
# ## 5. Next steps
#
# - **Exploratory analysis** (`01_eda.ipynb`) runs on as few as two dates.
# - **Time series** (`ts_*` notebooks) forecasts the flooded area of the next observation. It needs a
#   long series (30 or more label-ready dates; a year or more is better).
# - **Pixel map** (`px_*` notebooks) predicts the water map of the next observation pixel by pixel. It
#   needs at least 8 dates.
#
# The *Components* table above says which of these can run on your data. Components you did not
# download show `installed: no`; you can download them separately from the Starter Kit page of DataLab
# and unzip them into this folder.
