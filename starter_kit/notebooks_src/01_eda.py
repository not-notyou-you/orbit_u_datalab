# Orbit-U Starter Kit: notebook 01 (source; built into notebooks/01_eda.ipynb)

# %% [markdown]
# # 01 · Exploratory data analysis
#
# A first, careful look at the flood signal in your data before any model is trained. The notebook
# adapts to what you downloaded: sections that need something your data does not have (a rain layer,
# several Sentinel-1 tracks, a year of dates) print `[skipped]` with the reason instead of failing.
#
# Every figure is saved to `results/eda/figures/` and every table to `results/eda/tables/`.
#
# **How water is defined.** With Sentinel-1, a pixel is water when its VV backscatter is below a
# threshold (`[label] threshold_db`, default -15 dB): calm water reflects the radar signal away from
# the satellite and looks dark. Without Sentinel-1 the kit uses the MODIS FLOOD product (250 m,
# cloud-limited). The settings that define the label and the land mask are printed by the first cell.

# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

from orbitkit import nb, eda

S = nb.session("eda")

# %% [markdown]
# ## 1. Inventory and analysis mask
#
# One pass over the data: for every date the kit records the track, the coverage class, rain and
# vegetation summaries and the water area.
#
# **Coverage classes.** A Sentinel-1 swath can cut through the area. Dates are *full* when they cover
# at least 99% of the typical best land coverage, *slightly cut* from 85%, and *heavily cut* below that.
# Heavily cut dates and tracks that are usually cut are left out of the area series (the reason is
# printed above), because a smaller footprint would read as less water.
#
# **Intersection mask.** Areas are measured inside the pixels that every used date observes, so a
# change in the series is a change in water, not in footprint.

# %%
inv = eda.prepare(S)

# %%
eda.land_mask(S)

# %%
eda.composition(S)

# %%
eda.coverage_maps(S)

# %% [markdown]
# ## 2. The flooded-area time series
#
# The main signal for the time-series task: water area inside the intersection mask on each date,
# with the rain from GPM (when the series has it) and the mean backscatter on land.

# %%
eda.area_series(S)

# %%
eda.descriptive(S)

# %%
eda.distribution(S)

# %% [markdown]
# ## 3. Trend, anomalies and seasonality
#
# The trend is a straight line through the series (its p-value says whether the slope could be
# chance) plus a rank correlation with time that does not assume a straight line. Anomalies are dates
# far from a rolling median, measured in robust (median absolute deviation) units.
#
# Wet months are the months whose mean rain is above the median month, taken from your own GPM data,
# so no regional calendar is assumed.

# %%
eda.trend_anomalies(S)

# %%
eda.seasonality(S)

# %%
eda.decomposition(S)

# %% [markdown]
# ## 4. Stationarity and memory
#
# Forecasting models assume the series behaves the same over time. ADF (null hypothesis: not
# stationary) and KPSS (null hypothesis: stationary) are read together; when they disagree the series
# needs differencing or has a trend. The partial autocorrelation suggests how many past observations
# carry information: the time-series task uses it as a starting point for the lookback window.

# %%
eda.stationarity(S)

# %%
eda.autocorrelation(S)

# %% [markdown]
# ## 5. Rain and other drivers
#
# How strongly the flooded area follows rain, and with what delay. The correlation matrix and the
# variance inflation factors (VIF) show which scene-level variables carry the same information.

# %%
eda.rain_relation(S)

# %%
eda.feature_correlation(S)

# %% [markdown]
# ## 6. Sentinel-1 tracks
#
# Sentinel-1 passes over an area on several tracks (ascending and descending, different relative
# orbits). Each sees the ground from a different angle, so the same water can give a slightly
# different backscatter. If the tracks differ after removing the seasonal cycle, one fixed threshold
# reads them differently; the time-series task can calibrate one threshold per track.

# %%
eda.tracks(S)

# %%
eda.gaps(S)

# %% [markdown]
# ## 7. Where the water is
#
# Flood frequency is the share of used dates on which each pixel is water. Pixels that are almost
# always water are permanent water bodies; pixels in between are where floods come and go, which is
# what the pixel-map task has to predict.

# %%
eda.frequency(S)

# %%
eda.extreme_maps(S)

# %%
eda.scene_grid(S)

# %%
eda.scene_detail(S)

# %% [markdown]
# ## 8. Change between dates
#
# Water that appears and water that recedes between consecutive observations. Large *newly flooded*
# areas are the events a forecast is most useful for, and the hardest to predict.

# %%
eda.change_detection(S)

# %%
eda.class_balance(S)

# %%
eda.s1_vs_modis(S)

# %% [markdown]
# ## 9. Case-study area
#
# A small window for a closer look. Set `[case] lon`, `lat` and `radius_km` in `orbitkit.toml` to pick
# your own place; by default the kit takes the AOI centre, or the most dynamic window when the centre
# is mostly sea.

# %%
eda.case_study(S)

# %% [markdown]
# ## 10. Summary

# %%
eda.summary(S)
