# Orbit-U Starter Kit

Notebooks and a small Python package (`orbitkit`) for analysing and modelling floods with data
downloaded from **Orbit-U DataLab**, for any region and any DataLab output.

The kit ships **no data and no trained models**. You point it at your own DataLab downloads; it finds
out what they contain, decides what can run, and trains every model from scratch on your data. When
something cannot run (too few dates, no Sentinel-1, a grid too small for a CNN), it says why and what
to download instead.

Two modelling tasks are included, each with baselines, several models, an honest evaluation and an
export step:

| Task | Question | Models |
|---|---|---|
| **Time series** | How large will the flooded area be at the next satellite observation? | Persistence, same-track persistence, monthly climatology, Random Forest, SVR, LSTM, 1D-CNN |
| **Pixel map** | Which pixels will be water at the next observation? | Persistence, Random Forest, ContextCNN, Temporal Transformer |

The methods follow two Orbit-U studies (see [CREDITS.md](CREDITS.md)); nothing in the kit is specific
to their regions.

---

## 1. What you need

- Python 3.10 or newer, and about 2 GB of free disk for the Python packages (5 GB with PyTorch).
- One or more datasets downloaded from DataLab. Either works:
  - the **fusion files** (`fusion_YYYYMMDD_*.h5`): the full dataset ZIP or the fusion-only download;
  - the **GOLD COG** files (`modis_*.tif`, `gpm_rain_*.tif`, Sentinel-1 `*_VV*.tif`).

  ZIPs can stay zipped. Put everything in one folder (subfolders are fine).
- A GPU is optional. Everything runs on a CPU in `quick` mode; the CNN and Transformer pixel models are
  slow on a CPU in `full` mode.

## 2. Install

From the kit folder, in a terminal:

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate        macOS / Linux:  source .venv/bin/activate
pip install -r requirements/core.txt
```

Then add what your components need (the files that exist in your download):

```bash
pip install -r requirements/eda.txt        # exploratory analysis
pip install -r requirements/tabular.txt    # any modelling task
pip install -r requirements/dl.txt         # LSTM, 1D-CNN, ContextCNN, Transformer (PyTorch)
```

For an NVIDIA GPU, install the CUDA build of PyTorch first, following
<https://pytorch.org/get-started/locally/>, then `requirements/dl.txt`.

## 3. Quick start

```bash
python -m orbitkit check PATH/TO/DOWNLOADS     # what is there, what can run, why not
python -m orbitkit init  PATH/TO/DOWNLOADS     # writes orbitkit.toml
jupyter lab                                    # open notebooks/ and run them in order
```

`check` prints the series it found, the Sentinel-1 tracks, notes about the data and a table of
components with an estimated run time:

```
Components
  id          title                     on this data (quick mode)  installed  estimate
  eda         Exploratory data analysis can run                    yes        ~1 min, 1 GB
  timeseries  Time-series task          cannot run                 yes
  ...
Why some components cannot run
  timeseries:
    - Needs at least 30 label-ready observations; series HYBRID/PROCESSED has 10 ...
    -> Download a longer date range in DataLab: roughly 240 more days for 20 more observation(s); ...
```

You can also skip the terminal: open `notebooks/00_check_data.ipynb`, set `DATA_FOLDER` in the first
cell and run it.

## 4. The notebooks

Run them in order. Each one starts with `S = nb.session("<component>")`, which loads the settings,
checks the data, loads it onto the analysis grid (cached after the first run) and prints every
automatic decision with its reason.

| Notebook | What it does |
|---|---|
| `00_check_data` | Data check, configuration file, availability of each layer per date |
| `01_eda` | Exploratory analysis: coverage, tracks, flooded-area series, rain, seasonality, stationarity, autocorrelation, frequency maps, change detection, case-study area |
| `ts_02_prepare` | Time series: area series, features, lags, chronological split, lookback choice |
| `ts_10_baselines` | Persistence, same-track persistence, monthly climatology |
| `ts_11_random_forest`, `ts_12_svr` | Conventional models with time-series cross-validation |
| `ts_20_lstm`, `ts_21_cnn1d` | Deep models, several seeds |
| `ts_90_evaluate` | Compares the models you ran: MAE, RMSE, R², skill vs persistence, bootstrap confidence intervals, Diebold-Mariano tests, permutation importance; warns when no model beats the mean, persistence or the monthly climatology, when predictions are almost constant, and when the test dates are much wetter than the training dates |
| `ts_99_export` | Best model, predictions and `meta.json` |
| `px_02_prepare` | Pixel map: per-pixel features, sequences, split by date |
| `px_10_persistence` | Persistence baseline |
| `px_11_random_forest` | Per-pixel Random Forest |
| `px_20_contextcnn`, `px_21_transformer` | Spatial-temporal CNN and temporal Transformer, trained on patches |
| `px_90_evaluate` | PR-AUC (all pixels and pixels that change), F1, recall on new floods, spatial bootstrap confidence intervals, fit diagnosis |
| `px_99_export` | Best model, prediction maps and `meta.json` |

Notebooks for components you did not download are simply absent; the evaluation notebooks compare
only the models that have results.

Results go to `results/<task>/` (`eda`, `timeseries`, `pixelmap`; each with `figures/`, `tables/`, predictions, models). Cached grids go to
`cache/`; delete it to force a reload.

## 5. Quick and full mode

`[run] mode` in `orbitkit.toml`:

- **quick** (default): a coarser analysis grid, fewer training samples, fewer epochs and seeds. Meant
  for a first pass on a laptop; minutes per notebook.
- **full**: the settings of the research notebooks. Hours for the deep models; a GPU helps.

`python -m orbitkit check FOLDER --mode full` shows the estimated time and memory for each component.

## 6. What the kit adapts to

| Variation in your download | What the kit does |
|---|---|
| Fusion strategy HYBRID, CO_OCCURRENCE or FULL_COVERAGE; RAW or PROCESSED | Treats each combination as a separate *series* and uses the one with the most usable dates (`[data] series` to choose) |
| Older and newer folder layouts, ZIPs or extracted | Reads files by name anywhere in the folder, including the level folders `modis/RAW/`, `sentinel-1/RAW/` and `gpm-imerg/RAW/`; skips raw downloads (SAFE archives, `_granule_cache/`); extracts only the needed files from ZIPs, once |
| Sentinel-1 present | Water label = VV below a threshold (`[label] threshold_db`) |
| No Sentinel-1 (MODIS + GPM only) | Water label from MODIS FLOOD; areas measured on cloud-free pixels |
| Sentinel-1 and MODIS, with few Sentinel-1 dates | `[label] source = "auto"` uses Sentinel-1 VV (10 m radar, sees through clouds) when it has at least 2 label-ready observations (the fewest any component needs, the EDA) or at least as many as MODIS; otherwise the source with the most label-ready observations, so a short download with one Sentinel-1 date still runs on MODIS. The choice is the same in every notebook (prepared data and models share one label) and is printed with its reason. A task that needs more observations than the chosen source has suggests the other source when that one has enough; set `[label] source` to override |
| FULL_COVERAGE days with Sentinel-1 borrowed from a nearby day | Only same-day Sentinel-1 is used as a label (`[label] max_s1_offset_days`) |
| Several Sentinel-1 tracks; a track that only clips the area | Detects tracks from acquisition times; drops tracks that rarely cover the area; can calibrate one threshold per track |
| `land_distance.tif` present / absent | Land mask from it, or sea detected as persistently dark water touching the image edge (`[landmask] fallback`, `none` for inland areas) |
| Dates on slightly different grids | Everything is resampled onto one analysis grid |
| Large grids | Aggregated by an automatic factor (`[grid] step`) |
| No `land_distance.tif` | The finest MODIS/GPM grid is the reference (never the ~10 km IMERG grid); `check` and the notebooks use the same grid rule |
| No rain layer | Rain features and rain sections are skipped |

## 7. Configuration

All settings are in `orbitkit.toml` (see `orbitkit.example.toml` for every option with a comment).
Most are `"auto"`; the notebooks print the value they chose and why. Settings can also be overridden
in a notebook: `nb.session("eda", label__threshold_db=-16)`.

## 8. Components and partial downloads

The kit is split into components (listed in `manifest.toml`). The DataLab Starter Kit page lets you
download everything or only some components; dependencies are added automatically (for example
ContextCNN brings in the pixel-map task and the deep-learning base). To add a component later,
download it and unzip it into this folder.

```bash
python -m orbitkit list        # components, whether installed, what each brings in
```

## 9. Troubleshooting

- **"No DataLab files found"**: the folder has neither `fusion_*.h5` nor GOLD `.tif` files. In DataLab,
  open the dataset and download it.
- **"Needs at least N label-ready observations"**: the series is too short for that component.
  Download a longer date range, or use the components that can run.
- **A notebook stops with "ORBIT-U STARTER KIT: this stage cannot run"**: read the reasons under it;
  they are the same as in `python -m orbitkit check`.
- **`EPSG code is unknown` or other PROJ errors**: another program set `PROJ_LIB`. The kit switches
  to the PROJ data bundled with rasterio automatically; set `ORBITKIT_KEEP_PROJ=1` to disable that.
- **Out of memory**: use `quick` mode or raise `[grid] step`.

## 10. Tests

The kit's tests are not part of the ZIP you download: they live in the source repository, in
`starter_kit/tests/` next to the kit files. In a copy of the repository, from the `starter_kit` folder:

```bash
pip install pytest
python -m pytest tests                     # synthetic DataLab downloads, about 2 minutes
ORBITKIT_E2E=1 python -m pytest tests      # also executes the notebooks (needs nbclient)
```

With the ZIP alone, `python -m orbitkit check PATH/TO/DOWNLOADS` is the quick way to confirm the kit
reads your data.

## License

MIT, see [LICENSE](LICENSE). Credits for the methods: [CREDITS.md](CREDITS.md).
