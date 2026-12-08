**[TODO: Authors]**  
**[TODO: Affiliations]**  
**[TODO: Corresponding author email]**

# A multi-sensor dataset of co-registered Sentinel-1 SAR, MODIS, and GPM IMERG stacks for flood inundation modelling in Jabodetabek, Indonesia (2023–2026)

> Draft for the *Data in Brief* data-article template (v.19). Sections follow the template order.
> Items marked **[TODO]** need input from the authors (repository, DOI, author list, funding).
> Numbers quoted below come from the outputs saved in `flood_prediction.ipynb` and from the
> processing code of the data-collection platform (`etl/` in this repository).

---

## Keywords

Synthetic aperture radar; Sentinel-1; MODIS; GPM IMERG; flood inundation; data fusion; HDF5; Jakarta

## Abstract

This article describes a time series of 137 analysis-ready, multi-sensor raster stacks covering the Jabodetabek metropolitan region (Jakarta, Bogor, Depok, Tangerang, Bekasi; 106.4–107.2° E, 5.9–6.7° S) from 10 January 2023 to 30 June 2026. Each stack corresponds to one Sentinel-1 C-band SAR acquisition date and holds, on one common 8800 × 8800 pixel grid (EPSG:4326, ≈10 m), radiometrically calibrated and speckle-filtered VV and VH backscatter, the MODIS near-real-time flood map (MCDWD) with a per-pixel provenance band, NDVI and NDWI derived from MODIS surface reflectance with a per-pixel observation-age band, and 24-hour, 72-hour and 7-day rainfall accumulations from GPM IMERG. A dataset-wide signed land/sea distance raster derived from OpenStreetMap land polygons accompanies the stacks.

All data were acquired and processed automatically by an in-house ingestion platform that queries the Copernicus Data Space Ecosystem and NASA Earthdata archives, calibrates and despeckles the SAR scenes, mosaics multiple frames of one pass, builds cloud-masked optical composites using only observations at or before the SAR acquisition date, and assembles all layers into one gzip-compressed HDF5 file per date. Every layer carries provenance attributes (source date, day offset to the SAR acquisition, valid-pixel fraction, product identifiers, composite rule, and for rainfall the number of hours after the SAR acquisition) so users can filter or audit temporal alignment. 107 stacks come from the ascending pass (≈11:15 UTC) and 30 from the descending pass (≈22:33 UTC).

The stacks can be reused for training and benchmarking pixel-wise flood or surface-water prediction models, for studying the relationship between antecedent rainfall and SAR-detected inundation in a dense tropical megacity, and for comparing SAR-derived water extents with the MODIS flood product.

---

## Specifications table

| | |
|---|---|
| **Subject** | Earth and Planetary Sciences (Remote Sensing) |
| **Specific subject area** | Multi-sensor satellite data fusion for urban flood inundation monitoring and short-term prediction in a tropical megacity. |
| **Type of data** | Raster (HDF5, GeoTIFF), Table (JSON metadata sidecars). Processed, Filtered. |
| **Data collection** | Sentinel-1 IW GRD scenes were retrieved from the Copernicus Data Space Ecosystem (OData API); MODIS MCDWD flood maps and MOD09A1/MOD09GA surface reflectance from NASA LAADS DAAC; GPM IMERG V07 daily precipitation from NASA GES DISC. Processing used Python **[TODO: version]** (rasterio/GDAL, NumPy, SciPy, h5py) on a single workstation with a PostgreSQL/PostGIS catalogue. SAR: σ⁰ calibration from the product LUT, GCP-based reprojection to EPSG:4326, adaptive Lee filter (7×7, 1 look), frame mosaicking. Optical: per-pixel latest-clear composite (≤32 days, never after the SAR date) with State-QA cloud masking. Rainfall: 1/3/7-day sums ending on the SAR date. Dates were included when Sentinel-1 frames covered ≥5% of the AOI. |
| **Data source location** | Jabodetabek, Indonesia. Bounding box 106.4° E – 107.2° E, 6.7° S – 5.9° S (WGS 84). Data processed at **[TODO: institution name and full address]**. |
| **Data accessibility** | Repository name: **[TODO]**  Data identification number: **[TODO DOI]**  Direct URL to data: **[TODO]**  Instructions for accessing these data: **[TODO]** |
| **Related research article** | **[TODO: cite the U-Net vs ConvLSTM flood-prediction article, or state "none"]** |

---

## Value of the data

- The dataset provides a 3.5-year, 137-date series in which SAR backscatter, optical indices, a satellite flood product and antecedent rainfall are already co-registered on one ≈10 m grid for the whole Jabodetabek region. Users do not need to repeat the download, calibration, reprojection and temporal-matching steps, which together require access to three separate data providers and several hundred gigabytes of source granules.
- Auxiliary layers were matched to each SAR date using only data from that day or the day before, and optical composites use only observations at or before the SAR date. Each layer records its source date, day offset and valid fraction. This makes the stacks suitable for forecasting experiments where information from after the target acquisition must not enter the predictors.
- The series contains both ascending and descending passes with their acquisition times recorded, so researchers can study or control for viewing-geometry effects on SAR water detection in an urban setting.
- The stacks can be reused to train and benchmark machine-learning and deep-learning models (pixel classifiers, U-Net, ConvLSTM and similar) for surface-water mapping or next-acquisition inundation prediction, and to compare SAR-based water extents with the MODIS MCDWD flood product.
- Rainfall accumulations at three windows (24 h, 72 h, 7 days) allow analysis of how antecedent precipitation relates to inundation extent in a monsoon-affected megacity with frequent cloud cover, where optical data alone are often unavailable.

---

## Background

Jabodetabek is one of the most flood-prone metropolitan regions in Southeast Asia. Optical satellites are of limited use during the rainy season because cloud cover over the area frequently reaches 75–100%. C-band SAR from Sentinel-1 observes through clouds, but its 6–12-day revisit and the coarse resolution of rainfall products make it difficult to combine these sources into a consistent training set. The dataset was compiled to support a study comparing deep-learning architectures (U-Net and ConvLSTM) with gradient-boosting and persistence baselines for predicting per-pixel inundation at the next Sentinel-1 acquisition **[TODO: cite related article]**. To make the inputs reproducible, an automated ingestion platform was built that applies the same processing chain to every date and records the provenance of every layer. This article describes the stacks produced by that platform, not the models trained on them.

---

## Data description

### Repository structure **[TODO: adjust to the uploaded layout]**

```
jabodetabek_fusion/
├── hybrid/
│   ├── 2023/   fusion_YYYYMMDD_hybrid_processed.h5            (31 files)
│   │           fusion_YYYYMMDD_hybrid_processed_metadata.json
│   ├── 2024/   ...                                              (35 files)
│   ├── 2025/   ...                                              (44 files)
│   └── 2026/   ...                                              (27 files)
└── masks/
    └── land_distance.tif
```

Each date has one HDF5 stack and one JSON sidecar. The file name holds the feature date (`YYYYMMDD`, date of the Sentinel-1 acquisition), the fusion strategy (`hybrid`) and the processing level (`processed`).

**Table 1.** Temporal coverage of the stacks.

| Year | Stacks | First date | Last date |
|---|---:|---|---|
| 2023 | 31 | 2023-01-10 | **[TODO]** |
| 2024 | 35 | **[TODO]** | **[TODO]** |
| 2025 | 44 | **[TODO]** | **[TODO]** |
| 2026 | 27 | **[TODO]** | 2026-06-30 |
| **Total** | **137** | 2023-01-10 | 2026-06-30 |

**Table 2.** Acquisition geometry. Pass groups were identified from the UTC acquisition time stored in each stack.

| Group | Median acquisition time (UTC) | Local time (WIB) | Stacks |
|---|---|---|---:|
| Ascending | 11:15 | 18:15 | 107 |
| Descending | 22:33 | 05:33 (next day) | 30 |

One ascending stack (2026-06-30) falls on a different phase of the 12-day repeat cycle from the other ascending stacks while having the same acquisition time. This pattern is consistent with a second Sentinel-1 satellite flying the same track.

### HDF5 stack contents

All layers share the same grid: 8800 × 8800 pixels, EPSG:4326, pixel size 0.8°/8800 ≈ 9.09 × 10⁻⁵° (≈10 m), covering the full AOI box. Pixels outside the Sentinel-1 footprint or without valid data are stored as NaN (floating layers) or as the layer's nodata value (categorical layers). Datasets are stored as float32 (categorical layers as integer types) with gzip compression, byte shuffling and 256 × 256 chunks.

**Table 3.** Layers in each `fusion_YYYYMMDD_hybrid_processed.h5`.

| HDF5 path | Source product | Unit / values | Native resolution | Resampling to grid |
|---|---|---|---|---|
| `sentinel1/VV` | Sentinel-1 IW GRD | σ⁰, **linear** (not dB) | 10 m | bilinear (geocoding) |
| `sentinel1/VH` | Sentinel-1 IW GRD | σ⁰, linear | 10 m | bilinear (geocoding) |
| `modis/FLOOD` | MCDWD L3 NRT, `Flood_2Day_250m` gap-filled with `FloodCS_1Day_250m` | MCDWD flood classes (categorical) | 250 m | nearest |
| `modis/FLOOD_SOURCE` | as above | which rule produced the pixel (2-day layer or cloud-shadow-masked 1-day layer) | 250 m | nearest |
| `modis/NDVI` | MOD09A1 (fallback MOD09GA NRT) | −1 to 1 | 500 m | bilinear |
| `modis/NDVI_AGE_DAYS` | as above | days between the observation used and the feature date | 500 m | nearest |
| `modis/NDWI` | MOD09A1 (fallback MOD09GA NRT) | −1 to 1 (McFeeters) | 500 m | bilinear |
| `modis/NDWI_AGE_DAYS` | as above | days | 500 m | nearest |
| `gpm/rainfall_24h` | GPM IMERG V07 daily | mm, day D | 0.1° | nearest |
| `gpm/rainfall_72h` | GPM IMERG V07 daily | mm, days D−2…D | 0.1° | nearest |
| `gpm/rainfall_7d` | GPM IMERG V07 daily | mm, days D−6…D | 0.1° | nearest |

Rainfall is resampled with nearest neighbour so that each ≈11 km IMERG cell remains a uniform block rather than an interpolated gradient.

### Attributes

Root attributes include `feature_date`, `acquisition_datetime` (local) and `acquisition_datetime_utc`, `processing_datetime`, `s1_offset_days`, `temporal_offset_modis`, `temporal_offset_gpm`, the requested `aoi_bbox`, the actual `grid_bbox`, and `grid_offset_row_col`. Each layer carries `units`, `source_date`, `day_offset`, `valid_fraction` and the provenance tags of its source file, for example:

- MODIS indices: `composite_rule` (e.g. *"latest clear observation <= 2023-01-10, at most 32 days"*) and `periods_used` (the MOD09A1 period start dates searched).
- MODIS flood: `flood_composite` (`Flood_2Day_250m`) and `observation_date`.
- GPM: `window_start_utc`, `window_end_utc`, the IMERG run used (Final, Late or Early), and `hours_after_s1_acquisition`.
- Sentinel-1: the identifiers of the scenes mosaicked for that date (`s1_mosaic_scene_ids`) when more than one frame was used.

The first stack (2023-01-10) holds 158 attributes in total.

### JSON sidecar

`fusion_YYYYMMDD_hybrid_processed_metadata.json` repeats the provenance above in plain text: bounding box, grid shape, CRS, source scene identifiers, temporal offsets per source, fusion strategy, processing level per source, and `layer_coverage` (valid-pixel fraction per layer).

### Land/sea distance raster

`masks/land_distance.tif` is a single-band int16 GeoTIFF on the same grid as the stacks. Values are the signed Euclidean distance to the coastline in metres (positive on land, negative at sea, clamped at ±32 000 m, nodata −32768). It was computed from OpenStreetMap land polygons (ODbL). Rivers and lakes are not cut out, so inland water bodies count as land.

### Summary statistics

**Table 4.** Per-stack statistics computed in `flood_prediction.ipynb` over land pixels after aggregating the 10 m grid to 5 × 5-pixel blocks (≈50 m, 2527 m² per block; land area 6515 km²). Water is defined there as block-mean VV < −15 dB.

| Variable | Mean | SD | Min | Median | Max |
|---|---:|---:|---:|---:|---:|
| Sentinel-1 valid fraction of land | 0.999 | 0.007 | 0.921 | 1.000 | 1.000 |
| MODIS NDWI valid fraction of land | 0.684 | 0.312 | 0.003 | 0.850 | 0.957 |
| Median land VV (dB) | −6.93 | 0.33 | −7.72 | −6.95 | −5.91 |
| SAR water extent (km²) | 113.3 | 27.9 | 54.1 | 108.0 | 250.2 |
| SAR water fraction of valid land (%) | 1.74 | 0.43 | 0.83 | 1.67 | 3.84 |
| Mean rainfall 24 h (mm) | 7.8 | 10.1 | 0.0 | 5.1 | 62.6 |
| Mean rainfall 72 h (mm) | 23.8 | 21.4 | 0.03 | 17.5 | 96.2 |
| Mean rainfall 7 d (mm) | 57.7 | 40.8 | 0.06 | 51.0 | 181.6 |

**[TODO: Figure 1 – map of the AOI with example VV, NDWI and 7-day rainfall layers for one date; Figure 2 – time series of SAR water extent, rainfall and coverage (e.g. `eda_timeseries.png` from the notebook).]**

---

## Experimental design, materials and methods

### 1. Ingestion platform

All data were collected with an in-house ingestion platform (Python back end with a PostgreSQL/PostGIS/TimescaleDB catalogue and a web interface). A user defines a dataset by area of interest (AOI), date range, the sources to include, the processing level per source, and a fusion strategy. For this dataset the AOI was the Jabodetabek bounding box (106.4–107.2° E, 6.7–5.9° S), all three sources were set to the PROCESSED level, and the fusion strategy was HYBRID. **[TODO: describe how the 2023–2026 period was divided into processing jobs/sub-datasets (date ranges per job) and how their outputs were combined.]**

Every processing stage writes its outputs atomically (temporary file then rename), records lineage edges (source file → product, with SHA-256 hashes) in the catalogue, and is resumable after interruption. Downloads use HTTP range resume, per-provider connection limits, retry with back-off, and stall detection.

### 2. Sentinel-1

1. **Discovery.** Sentinel-1 Level-1 GRD products in Interferometric Wide swath mode (dual polarisation VV+VH) intersecting the AOI were queried from the Copernicus Data Space Ecosystem OData catalogue. Both orbit directions were kept. Before download, the catalogue footprints of all frames on a date were combined, and dates covering less than 5% of the AOI were skipped.
2. **Download.** SAFE archives were downloaded with OAuth2 authentication; VV and VH measurement GeoTIFFs and the calibration annotation were extracted.
3. **Radiometric calibration.** Digital numbers were converted to sigma-nought using the `sigmaNought` look-up table in the calibration annotation, interpolated bilinearly over lines and pixels: σ⁰ = DN² / A²_σ. Values remain in linear scale.
4. **Geocoding.** The calibrated image was reprojected from slant/ground-range geometry to EPSG:4326 using the ground control points embedded in the product (GDAL warp, bilinear resampling).
5. **Crop.** The raster was clipped to the AOI.
6. **Speckle filtering.** An adaptive Lee filter with a 7 × 7 window and an equivalent number of looks of 1 was applied in linear scale. Means and variances were computed only over valid pixels (normalised convolution), so the scene border does not propagate NaN into the image.
7. **Quality metrics.** For each band the platform recorded nodata percentage, backscatter statistics in dB, a speckle index (std/|mean|) and a radiometric range check (−35 to +5 dB), combined into a 0–100 quality score stored in the catalogue.
8. **Cloud-optimised export.** Filtered rasters were written as Cloud-Optimised GeoTIFFs (DEFLATE, 512-pixel blocks, average-resampled overviews).
9. **Mosaicking.** When a pass covered the AOI with more than one frame, all frames of that date were mosaicked (largest coverage first) before fusion, so each date yields one stack.

### 3. MODIS

1. **Flood map.** The MCDWD L3 near-real-time product (`MCDWD_L3_NRT`; standard archive `MCDWD_L3` when NRT was unavailable) was downloaded from NASA LAADS DAAC for the feature date. The 2-day composite layer (`Flood_2Day_250m`) was used, and its gaps were filled from the cloud-shadow-masked 1-day layer (`FloodCS_1Day_250m`). The second band records which rule produced each pixel. The 10° × 10° geographic tiles were mosaicked, reprojected (nearest) and cropped.
2. **Surface reflectance.** MOD09A1 8-day 500 m surface reflectance was used; for the most recent period not yet published, daily MOD09GA NRT was used instead. Pixels were masked when the State QA flagged them as cloudy or mixed, cloud shadow, average or high cirrus, internal cloud, or fill, and when reflectance was outside the valid range (−100 to 16 000, scale 0.0001).
3. **Indices.** NDVI = (NIR − Red)/(NIR + Red) using bands 2 and 1; NDWI (McFeeters) = (Green − NIR)/(Green + NIR) using bands 4 and 2. Indices were computed on the native sinusoidal grid before reprojection.
4. **Latest-clear composite.** For each pixel, the most recent cloud-free observation at or before the feature date within a 32-day look-back was selected. Observations after the feature date were never used. The age of the selected observation (days) is stored in the `*_AGE_DAYS` band.

### 4. GPM IMERG

1. **Product.** Daily IMERG V07 precipitation (variable `precipitation`, mm/day) was downloaded from NASA GES DISC. For each day the Final Run (`GPM_3IMERGDF`, gauge-calibrated) was used when available, otherwise the Late Run (`GPM_3IMERGDL`) and then the Early Run (`GPM_3IMERGDE`). The run used is recorded per layer.
2. **Accumulation.** For feature date D, the 24 h layer is the daily value of D, the 72 h layer is the sum of D−2 to D, and the 7-day layer is the sum of D−6 to D.
3. **Grid.** The IMERG grid was snapped to an exact 0.1° lattice anchored at −180°/90° and cropped to the cells overlapping the AOI.

### 5. Fusion

1. **Strategy.** With the HYBRID strategy, MODIS and GPM were downloaded for every day in the date range, and one stack was assembled for each Sentinel-1 acquisition date.
2. **Common grid.** All stacks were written on one dataset-wide grid: the AOI box at the resolution of the Sentinel-1 rasters (8800 × 8800 pixels). Scenes covering only part of the AOI are placed at their pixel offset and the rest is NaN, so the series can be stacked directly.
3. **Temporal matching.** For a feature date D, MODIS and GPM files of date D were used, with D−1 as a fallback when D was unavailable. Date D+1 was never used. The applied offset is stored per layer.
4. **Reprojection.** Auxiliary layers were reprojected onto the common grid: nearest neighbour for categorical layers, age bands and rainfall; bilinear for NDVI and NDWI.
5. **Writing.** Layers were written one at a time to HDF5 (gzip, shuffle, 256 × 256 chunks) together with root and per-layer attributes and the JSON sidecar.
6. **Coverage audit.** After each write, the Sentinel-1 `valid_fraction` of every stack was compared with the best stack in the dataset to flag dates that might have been assembled from only part of a pass.

### 6. Reference layer

The land/sea distance raster was computed on the fusion grid by rasterising OpenStreetMap land polygons and applying a two-sided Euclidean distance transform (metres, with latitude-dependent pixel spacing).

### 7. Post-processing used in the related study (optional for reuse)

The notebook `flood_prediction.ipynb` **[TODO: include in repository]** reads the stacks as follows; these steps are not applied to the released files:

1. VV pixels were kept if finite, above −35 dB and on land; VV was averaged in linear scale over 5 × 5 blocks (≈50 m) and converted to dB. Blocks with less than 80% valid sub-pixels were discarded, with a 2-block buffer around discarded areas. Rainfall and MODIS layers were block-averaged.
2. A binary water label was derived as VV < −15 dB. The share of land pixels labelled water at −20/−18/−16/−15/−14 dB averaged 0.13/0.47/1.20/1.74/2.44% across the 137 dates.
3. Scene-level quality control flagged dates with Sentinel-1 coverage below 30% or with a robust z-score of water extent above 4. Five dates (2023-02-27, 2026-01-18, 2026-01-30, 2026-02-23, 2026-03-27) exceeded the z-score limit and were inspected visually; none was excluded, and no date fell below the coverage limit.
4. Pass groups were assigned from the UTC acquisition time (groups separated by more than 5 minutes).

### Software

Python **[TODO: version]**; rasterio/GDAL, NumPy, SciPy, h5py, SQLAlchemy, PostgreSQL with PostGIS and TimescaleDB. **[TODO: state whether the platform source code is released, with URL and licence.]**

---

## Limitations

- Sentinel-1 scenes were geocoded with the embedded ground control points without terrain correction or thermal-noise removal. Geolocation and radiometry may therefore be less accurate on slopes in the southern (Bogor) part of the AOI.
- Backscatter is stored in linear σ⁰ (not γ⁰ or dB); users must convert before thresholding in dB.
- The IMERG day spans 00:00–24:00 UTC. For ascending passes (≈11:15 UTC) the 24 h layer therefore includes up to about 12.7 hours of rainfall after the SAR acquisition; for descending passes (≈22:33 UTC) about 1.5 hours. The exact offset is stored in `hours_after_s1_acquisition`.
- MODIS NDWI covered on average 68% of land (minimum 0.3%) because of persistent cloud cover. Index observations can be up to 32 days old.
- Ascending acquisitions dominate (107 of 137), and revisit intervals are irregular (mostly 12 days, occasionally longer).
- IMERG cells (≈11 km) are much coarser than the 10 m grid.

## Ethics statement

The authors have read and follow the ethical requirements for publication in *Data in Brief* and confirm that the current work does not involve human subjects, animal experiments, or any data collected from social media platforms.

## CRediT author statement

**[TODO]**

## Acknowledgements

Sentinel-1 data: contains modified Copernicus Sentinel data (2023–2026), accessed via the Copernicus Data Space Ecosystem. MODIS and GPM IMERG data: NASA LAADS DAAC and NASA GES DISC, accessed via NASA Earthdata. Land polygons © OpenStreetMap contributors (ODbL). **[TODO: funding statement]**

## Declaration of competing interests

The authors declare that they have no known competing financial interests or personal relationships that could have appeared to influence the work reported in this paper.

## References **[TODO: format and complete]**

1. [Related research article — TODO]
2. [Dataset in repository — TODO]
3. Torres, R., et al. (2012). GMES Sentinel-1 mission. *Remote Sensing of Environment*, 120, 9–24.
4. Lee, J.-S. (1980). Digital image enhancement and noise filtering by use of local statistics. *IEEE TPAMI*, PAMI-2(2), 165–168.
5. Huffman, G. J., et al. (2023). GPM IMERG Final Precipitation L3 1 day 0.1 degree × 0.1 degree V07. NASA GES DISC.
6. Vermote, E. (2021). MOD09A1 MODIS/Terra Surface Reflectance 8-Day L3 Global 500m SIN Grid V061. NASA LP DAAC.
7. NASA LANCE. MODIS/Aqua+Terra Global Flood Product L3 NRT (MCDWD_L3_NRT).
8. McFeeters, S. K. (1996). The use of the Normalized Difference Water Index (NDWI) in the delineation of open water features. *International Journal of Remote Sensing*, 17(7), 1425–1432.
9. OpenStreetMap contributors. Land polygons, osmdata.openstreetmap.de.
