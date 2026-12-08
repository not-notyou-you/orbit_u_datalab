# Section 9 — Example Use: Next-Acquisition Surface Water Extent Prediction

Nov 6, 2026 · @big data

## 9.1 Purpose and task

To show that the dataset supports spatio-temporal learning, we predict the binary surface water map of the next Sentinel-1 acquisition from earlier acquisitions and auxiliary layers. The target is open-water extent (VV < −15 dB) at 50 m, not water depth or water level.

For a target scene acquired on day D, every input is available before the acquisition:

- Sentinel-1 water and VV of the two previous scenes and of the latest scene from the same orbit track (4–12 days earlier; median lead time 8 days in the test period).
- GPM IMERG rainfall over days D−2..D−1 and D−6..D−1, plus an antecedent precipitation index built from them. Day D is excluded because the daily GPM accumulation ends 12.75 h after the 11:15 UTC acquisition.
- MODIS NDVI and NDWI from the latest cloud-free MOD09A1 observation on or before D, with its observation age.

The task is therefore a next-acquisition nowcast, with a lead time equal to the gap since the last SAR observation.

## 9.2 Experimental setup

All 137 scenes (2023-01-10 to 2026-06-30) were used. The first two scenes only provide history, leaving 135 targets split in time order into 94 training (2023-02-03 to 2025-10-02), 20 validation (2025-10-10 to 2026-01-30) and 21 test targets (2026-02-07 to 2026-06-30).

| Model | Input | Parameters |
| --- | --- | --- |
| Persistence | water at scene k−1 | – |
| Persistence-2 | water at scene k−2 | – |
| Persistence-T | water at the latest same-track scene | – |
| LightGBM | 17 per-pixel features | 672 boosting rounds |
| ConvLSTM | 3 frames × 18 channels, recurrent | 503,873 |
| DA-ResUNet-T | 3 frames stacked as 54 channels; residual blocks, dual attention, attention gates | 489,422 |

Deep learning models were trained on 64 × 64 patches with focal + Dice loss, AdamW and early stopping on validation PR-AUC; each was trained with three seeds and the seed-averaged prediction is reported. Thresholds were set to maximise F1 on validation pixels.

Scores are reported for three strata: all land pixels; the dynamic zone (historical water frequency 0.05–0.75); and new inundation (pixels observed dry in scenes k−1, k−2 and the latest same-track scene). Uncertainty comes from a paired spatial block bootstrap (128 × 128 pixel blocks, 1000 iterations) and a per-scene Wilcoxon signed-rank test with Holm correction. Point PR-AUC values are exact; bootstrap intervals use a 5000-bin histogram approximation.

## 9.3 Results on the 2026 test period

All learned models clearly beat persistence, and DA-ResUNet-T has the highest PR-AUC in every stratum (Table 9.1, Figure 7). Persistence-T is the strongest baseline (F1 0.688 vs 0.580 for Persistence), showing that comparing scenes from the same orbit track matters for SAR water maps.

**Table 9.1.** Test scores (21 scenes, 54.1 million land pixels, ensemble of 3 seeds). Persistence has no PR-AUC because it gives binary predictions; it scores F1 = 0 on new inundation by definition.

| Model | PR-AUC all | PR-AUC dynamic | PR-AUC new | F1 all | F1 dynamic | F1 new | Area error (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Persistence | – | – | – | 0.580 | 0.409 | 0.000 | +4.8 |
| Persistence-2 | – | – | – | 0.677 | 0.572 | 0.000 | +7.3 |
| Persistence-T | – | – | – | 0.688 | 0.588 | 0.000 | +7.2 |
| LightGBM | 0.805 | 0.666 | 0.292 | 0.738 | 0.620 | 0.278 | +7.1 |
| ConvLSTM | 0.809 | 0.672 | 0.269 | 0.732 | 0.633 | 0.258 | +16.2 |
| DA-ResUNet-T | 0.827 | 0.696 | 0.300 | 0.747 | 0.642 | 0.248 | +8.1 |

The paired bootstrap finds DA-ResUNet-T better than ConvLSTM in PR-AUC for all three strata (Δ = +0.018, +0.024 and +0.030; all p\_Holm < 0.001), and better than LightGBM on all land pixels and the dynamic zone. Per scene, however, none of these gaps is significant after Holm correction (DA-ResUNet-T wins 12–17 of 21 scenes, p\_Holm ≥ 0.07). On new inundation, LightGBM has the highest F1 (0.278), and all models remain weak: about one in six to one in five newly wet pixels is found (recall 0.17–0.21) at a precision of 0.41–0.45. The variation across seeds is small (std of PR-AUC 0.003 for DA-ResUNet-T, 0.008 for ConvLSTM).

## 9.4 Temporal cross-validation

Across years, the three learned models perform about equally, so the ranking in Section 9.3 should not be read as a general result. In rolling-origin cross-validation each test year (2024, 2025, 2026) is predicted by models trained only on earlier years (24, 53 and 89 training targets; one seed per fold). Every learned model again stays well above persistence (Figure 9).

**Table 9.2.** Mean ± standard deviation over the three folds.

| Model | PR-AUC all | PR-AUC dynamic | PR-AUC new | F1 all | F1 new |
| --- | --- | --- | --- | --- | --- |
| Persistence | – | – | – | 0.645 ± 0.076 | 0.000 |
| Persistence-T | – | – | – | 0.718 ± 0.032 | 0.000 |
| LightGBM | 0.817 ± 0.031 | 0.623 ± 0.032 | 0.260 ± 0.005 | 0.747 ± 0.041 | 0.198 ± 0.063 |
| ConvLSTM | 0.809 ± 0.019 | 0.620 ± 0.044 | 0.236 ± 0.003 | 0.745 ± 0.031 | 0.169 ± 0.007 |
| DA-ResUNet-T | 0.813 ± 0.018 | 0.623 ± 0.041 | 0.237 ± 0.011 | 0.745 ± 0.030 | 0.192 ± 0.010 |

LightGBM has the highest PR-AUC for all land pixels in 2024 and 2025 and for new inundation in all three folds, while DA-ResUNet-T leads only in the 2026 fold. Differences between the learned models (≤ 0.01 in PR-AUC on all land pixels) are smaller than the differences between years (up to 0.05), so the year being predicted matters more than the choice of model.

## 9.5 Data quality checks

The SAR water label agrees only moderately with the independent MODIS MCDWD water product, and the auxiliary layers carry no information from after the scene date.

- **SAR label vs MCDWD.** On the 76 scenes with at least 10% valid MCDWD land pixels, median F1 is 0.58 at 50 m and 0.61 at 250 m. The SAR label is precise (median precision 0.89 at 250 m) but finds only about half of the MCDWD water (median recall 0.46), and only 3% (median) of MCDWD class-3 “flood” pixels are water in the SAR label. Water areas correlate weakly across dates (Spearman 0.33). MCDWD is a 250 m optical product that is limited by clouds and known to over-detect water in cloud shadow and urban areas, while a VV threshold misses water under vegetation or among buildings. The two layers are therefore not interchangeable, and MCDWD is supplied for validation, not as a label. On the test scenes, the model predictions agree with MCDWD about as well as the SAR label itself (F1 0.60–0.62 vs 0.56 at 250 m).
- **MODIS observation age.** The ingest keeps, per pixel, the latest cloud-free MOD09A1 observation on or before D within 32 days, using the per-pixel observation day (`sur_refl_day_of_year`). Observations after D are removed before resampling. Ages are never negative and do not pile up at 0 (3.3% of land pixels at age 0 vs 5.7% at age 1). Because of persistent cloud cover, 53% of land pixels are on average more than 8 days old; users should check `NDVI_AGE_DAYS` and `NDWI_AGE_DAYS` and discard pixels with no valid age (about 1% per scene).
- **GPM timing.** All 137 scenes have GPM layers ending on day D (offset 0). Users predicting from rainfall should subtract `rainfall_24h` to exclude day D, as done here.
- **Completeness.** All 137 H5 files load, and Sentinel-1 covers on average 99.9% of land pixels (minimum 92%).

## 9.6 Limitations and figure captions

The example shows what the dataset supports, not an operational forecast.

- The label is a VV threshold, so it inherits SAR limitations (Section 9.5) and describes extent, not depth.
- New inundation stays hard to predict: about 0.33% of its pixels turn wet, and the best F1 is 0.28.
- Lead time is shorter in the validation and test periods (median 6–8 days) than in training (12 days), because the descending track appears more often from late 2025.
- The cross-validation uses one seed per fold; fold-level gaps smaller than the seed variability (about 0.01 in PR-AUC) should not be interpreted.
- Code and full results are in the companion notebook (`trinity_flood_v8_kaggle50m.ipynb`), with software versions in `results_v8/environment.json`.

**Figure 6.** Training curves. (a) Training loss and (b) validation PR-AUC of ConvLSTM and DA-ResUNet-T per epoch; thick lines are the mean over the three seeds while all seeds are training, thin lines single seeds. (c) Validation PR-AUC of LightGBM per boosting round; the dotted line marks the selected round (672).

**Figure 7.** Precision–recall curves on the 2026 test period for (a) all land pixels, (b) the dynamic zone and (c) new inundation. Legends give the exact average precision (AP); markers show the persistence baselines, which lie at (0, 0) in panel (c) by definition; the dashed line is the prevalence.

**Figure 8.** Test scene 2026-03-27, the test scene with the most new inundation (66.0 km²). (a) SAR water observation, (b–d) predictions of LightGBM, ConvLSTM and DA-ResUNet-T, (e) pixels classified correctly by only DA-ResUNet-T (blue, 0.08% of land) or only ConvLSTM (orange, 0.12%); the differences concentrate on the north-eastern coast. White = sea or no data.

**Figure 9.** Rolling-origin temporal cross-validation: PR-AUC (a–c) and F1 (d–f) per test year for all land pixels, the dynamic zone and new inundation; one seed per fold.
