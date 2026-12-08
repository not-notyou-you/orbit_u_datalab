# Credits

The Orbit-U Starter Kit generalises the methods of two Orbit-U studies so that they can run on any
region and any DataLab output. Neither study's data or trained models are included.

## Watch Wajo

Forecasting the flooded area of Kabupaten Wajo (South Sulawesi, Indonesia) at the next Sentinel-1
observation from Sentinel-1, MODIS and GPM IMERG data fused by Orbit-U DataLab.
Application: <https://watchwajo.streamlit.app/>

The time-series task follows its approach: flooded area measured inside a fixed intersection mask;
Sentinel-1 tracks identified from acquisition times, with partial tracks dropped and one water
threshold calibrated per track; baselines (persistence, same-track persistence, monthly climatology);
Random Forest, SVR, LSTM and 1D-CNN; chronological splits; block bootstrap confidence intervals,
Diebold-Mariano tests and permutation importance. Its exploratory analysis (coverage classes, track
comparison, stationarity, autocorrelation, rain lag, frequency classes, change detection) is the basis
of the EDA notebook.

## Water on Jabodetabek

Predicting the water map of Jabodetabek (Greater Jakarta, Indonesia) pixel by pixel at the next
observation, from Sentinel-1, MODIS, GPM IMERG and distance to the coastline fused by Orbit-U DataLab.
Application: <https://water-on-jabodetabek.streamlit.app/>

The pixel-map task follows its approach: per-pixel persistence and Random Forest; a spatial-temporal
ContextCNN and a temporal Transformer trained on patches; PR-AUC on all pixels and on pixels that
change, recall on newly flooded pixels, spatial block bootstrap and a fit diagnosis. Its trend,
anomaly, class-balance and case-study analyses are part of the EDA notebook.

## Data sources

The kit reads data produced by Orbit-U DataLab from:

- Copernicus Sentinel-1 (European Space Agency), radar backscatter;
- MODIS (NASA), the MCDWD flood product and vegetation and water indices;
- GPM IMERG (NASA/JAXA), precipitation;
- coastline distance and surface-water occurrence reference layers, when included in the download.

Please cite these sources as their providers ask when you publish results.
