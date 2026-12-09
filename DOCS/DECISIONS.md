# Architecture Decisions

## D1: Fusion Strategy as User Parameter (Not Hardcoded)

**Decision**: Let users choose CO_OCCURRENCE, FULL_COVERAGE, or HYBRID at dataset creation time.

**Why**: The "best" fusion strategy depends on the research question. Co-occurrence gives perfect temporal alignment (better for ML training) but fewer samples. Full coverage maximizes temporal density (better for monitoring). Making this a user parameter eliminates the need to pick one — and is the core novelty of DataLab (no competitor offers this).

**Trade-off**: More complex pipeline orchestration. Fusion stage must branch on strategy.

**Status implementasi**: strategi baru benar-benar bercabang sejak
`etl/fusion_strategies.py` ada. Sebelum itu `fusion_strategy` cuma *dicatat*
(ditulis ke `f.attrs["fusion_strategy"]` dan `fusion_products`) tapi tidak
pernah jadi percabangan, dan seluruh pipeline berjangkar pada scene S1 —
sehingga ketiga strategi menghasilkan berkas yang identik kecuali satu atribut
teks. Klaim "core novelty" di atas baru benar setelah itu.

Strategi terurai jadi **dua sumbu** — unduh (tanggal aux mana diambil) dan
rakit (tanggal mana jadi berkas HDF5). HYBRID adalah strategi ketiga yang sah
justru karena memilih sumbu berbeda dari masing-masing: unduh seperti
FULL_COVERAGE, rakit seperti CO_OCCURRENCE. Lihat DOCS/PIPELINE.md "Strategies: two
axes, not one" untuk tabelnya.

## D2: Per-Satellite Processing Level (Not Global Toggle)

**Decision**: Each satellite has its own RAW/PROCESSED definition, configured independently. Users can request RAW, PROCESSED, or both per source.

**Why**: "Processing" means fundamentally different things for each sensor. Sentinel-1 RAW vs PROCESSED is about speckle filtering (Lee filter ablation). MODIS RAW vs PROCESSED is about whether derived indices (NDVI, NDWI) are computed. GPM RAW vs PROCESSED is about single-day rainfall vs multi-day accumulation windows. A single global toggle would force all three to the same level, preventing mixed configurations like "filtered S1 + raw MODIS flood map + accumulated GPM rainfall."

**Per-satellite definitions**:
- **S1 RAW**: Calibrate + reproject + crop (no Lee filter, no QA) → ALIGNED
- **S1 PROCESSED**: + Lee filter 7×7 + QA analytics + COG export → DESPECKLED → COG
- **MODIS RAW**: Flood map only (no NDVI/NDWI) → ALIGNED
- **MODIS PROCESSED**: + NDVI + NDWI from reflectance → INDICES → COG
- **GPM RAW**: Daily rainfall only → ALIGNED
- **GPM PROCESSED**: + 24h/72h/7d accumulation → ACCUMULATED → COG

**Trade-off**: More complex UI (per-source checkboxes instead of one toggle) and more complex pipeline orchestration. Mitigated by a "Select All" master toggle for users who don't need fine control.

**Schema impact**: Processing config moves from a TEXT[] column on `datasets` to a separate `dataset_source_config` junction table with per-source `processing_levels`.

**Konsekuensi penamaan**: karena "PROCESSED" berarti tiga operasi yang tidak sejenis, tier hasilnya juga tidak bisa satu nama — lihat [D14](#d14-tier-dinamai-per-kontrak-bukan-medallion-supersede-d3).

## D3: Lakehouse (6 Tiers) Instead of Flat Storage

> **Sebagian di-supersede oleh [D14](#d14-tier-dinamai-per-kontrak-bukan-medallion-supersede-d3).** Keputusan *berjenjang vs datar* di bawah ini tetap berlaku; hanya **nama** tier yang berubah. Baca `BRONZE` sebagai `ALIGNED`, `SILVER` sebagai `DESPECKLED`/`INDICES`/`ACCUMULATED` (per source), `GOLD` sebagai `COG`, `FUSION` sebagai `FUSED`.

**Decision**: RAW → ALIGNED → (DESPECKLED | INDICES | ACCUMULATED) → COG → PREVIEW → FUSED tier hierarchy with automatic cleanup.

**Why**:
- RAW enables re-calibration without re-downloading (~1.6 GB/scene saved)
- ALIGNED is the checkpoint before expensive per-source processing
- The rank-2 tier enables quality inspection on processed output
- COG is the analysis-ready single-sensor format
- FUSED is the ML-ready multi-modal format (HDF5)
- Users only keep tiers they need; cleanup frees disk automatically

## D4: HDF5 for Fusion (Not Multi-Band GeoTIFF)

**Decision**: Fused output is HDF5 with grouped datasets, not a single multi-band GeoTIFF.

**Why**: HDF5 supports named groups (`/sentinel1/VV`, `/modis/NDVI`), mixed dtypes (uint8 for FLOOD, float32 for backscatter), internal chunking for efficient slicing, and gzip compression. Multi-band GeoTIFF would flatten everything into anonymous bands with uniform dtype. HDF5 is natively supported by PyTorch, TensorFlow, h5py, xarray.

## D5: PostgreSQL + PostGIS + TimescaleDB (Not NoSQL)

**Decision**: Relational database with spatial and time-series extensions.

**Why**: Structured metadata (scene→product→lineage) maps naturally to relational schema. PostGIS enables spatial queries (bbox intersection). TimescaleDB optimizes time-series queries (alert events, access logs). ACID guarantees protect lineage integrity during parallel processing. TimescaleDB is optional — schema degrades gracefully to plain tables.

## D6: Single-Machine Architecture (MAX_CONCURRENT=2)

**Decision**: No distributed computing, no cloud auto-scaling. Pipeline runs on one machine with a 2-scene concurrency limit.

**Why**: This is a research tool, not a production service competing with GEE or MPC. Single-machine keeps deployment simple, avoids cloud vendor lock-in, and runs offline. The concurrency limit prevents OOM on 8–16 GB machines during memory-intensive stages (Lee filter, HDF5 fusion).

**What we do NOT claim**: Computational superiority over GEE/MPC. They have planet-scale infrastructure; we have parametric configurability on a single machine.

## D7: APScheduler (Not System Cron)

**Decision**: In-process Python scheduler, not OS-level cron.

**Why**: Easy pause/resume, Python-native event handling, no external dependency.

**Correction (found auditing this file against the code)**: this entry used to claim "a PostgreSQL advisory lock ensures only one API worker runs the scheduler in multi-worker deployments." No such lock exists anywhere in the codebase — `etl/live_scheduler.py` starts a plain `APScheduler.BackgroundScheduler` with no cross-process guard of any kind. Running more than one API worker process today means each one runs its own copy of the daily live-ingestion cron, with nothing serializing them. `etl/job_lock.py` (D22) prevents two processes from writing the *same job's* files concurrently once a job is running, but that does not stop the cron from firing the job twice in the first place. This is a real gap, not just a documentation error — either add the advisory lock this entry always claimed to have, or restrict live ingestion to a single designated worker process.

**Update (Live Monitoring, D25)**: the only scheduled job is now `run_live_areas` at 01:00/07:00/13:00/19:00 Asia/Jakarta; the old daily 02:00 LIVE-dataset check is no longer registered. Each area cycle takes an OS file lock (`live-area-{id}`), so two workers can no longer run the *same* area concurrently — but each worker still fires its own cron and the advisory lock still does not exist.

## D8: Vanilla JS Frontend (No React/Vue)

**Decision**: No frontend framework, no build step.

**Why**: The dashboard is a monitoring/configuration UI, not a complex SPA. Vanilla JS + Leaflet keeps deployment trivial (static files served by FastAPI), reduces build complexity, and avoids framework churn. The 4-step wizard and dataset cards don't justify React overhead.

## D9: SHA-256 Lineage Tracking

**Decision**: Every data product gets a SHA-256 checksum. Every transformation edge in `data_lineage` records input and output checksums.

**Why**: Reproducibility guarantee. Given a fusion HDF5 file, the lineage graph traces back to the exact RAW downloads with cryptographic proof that no intermediate was tampered with. No competitor (GEE, openEO, MPC) provides this level of provenance tracking.

## D10: Non-Fatal Auxiliary Sources

**Decision**: MODIS and GPM failures don't fail the pipeline. Missing layers are filled with NaN in fusion output.

**Why**: Optical MODIS is cloud-contaminated during monsoon season. GPM may have latency gaps. Blocking the entire pipeline on auxiliary data would drastically reduce output. NaN fill preserves array shape so downstream consumers (PyTorch DataLoader, etc.) don't crash. Fusion metadata records temporal offsets so consumers know which layers are same-day vs. offset.

## D11: Terminology — "Automated Data Ingestion" (Never "Scraping")

**Decision**: All documentation and code comments use "automated data ingestion" or "ETL harvester."

**Why**: CDSE and NASA Earthdata are authorized APIs with explicit authentication. "Scraping" implies unauthorized access and is factually incorrect. This matters for academic integrity and institutional cooperation.

## D12: No Authentication on API (Deferred) — superseded by D29

**Decision**: API ships without auth. Add before any public exposure.

**Why**: Development velocity. Auth is orthogonal to the core research contribution and can be bolted on (API key middleware or OAuth) without architectural changes. Documented in deployment checklist as a required step.

## D13: Clone Last Config via Backend (Hybrid Strategy)

**Decision**: "Reuse Previous Config" button (originally "Pakai Config Sebelumnya") fetches last dataset config from DB via `GET /api/datasets/last-config`. Falls back gracefully if unavailable.

**Why**: 
- **DB-persisted, not session-dependent** — user's config survives browser close, multiple devices
- **API-first** — aligns with architecture (REST is single source of truth)
- **Graceful fallback** — if fetch fails, button still visible but shows error, doesn't break UX
- **Minimal cost** — single SELECT query on datasets table, ordered by created_at DESC LIMIT 1

**Alternative (not chosen)**: Pure LocalStorage would be faster (no network call) but loses data if user clears cache or switches device. Hybrid (try backend, fallback to localStorage) adds complexity for marginal benefit.

**Constraint**: Endpoint returns config fields (region_id, sources, fusion_strategy, preview_options, date_start, date_end), **not** datasets table keys like dataset_id or name. Date range IS included and pre-filled by the frontend (unlike `name`, which the user must always re-enter) -- it's still just a preset the user can edit before submitting, not a lock, so it doesn't reintroduce accidental duplication risk.

**UI Behavior**:
- Button only shows if at least 1 dataset exists
- Click triggers API call; loading state shown
- On success: form fields auto-populate, focus first editable field
- On failure: inline error message, user can still proceed manually
- User can edit any field after populate (clone is preset, not locked)

## D14: Tier Dinamai per Kontrak, Bukan Medallion (Supersede D3)

**Decision**: Buang kosakata medallion (BRONZE/SILVER/GOLD). Tier dinamai menurut **jaminan yang dipenuhi artefak**, dan khusus tahap "nilai tambah PROCESSED" nama dipecah per-source karena ketiga satelit memang mengerjakan hal yang tidak sejenis.

| Rank | Nama lama | Nama baru | Berlaku untuk | Kontrak |
|---|---|---|---|---|
| 0 | `RAW` | `RAW` | semua | format native vendor (SAFE / HDF4 / NetCDF4), apa adanya |
| 1 | `BRONZE` | `ALIGNED` | semua | EPSG:4326 + crop AOI + satuan fisis |
| 2 | `SILVER` | `DESPECKLED` | sentinel1 | Lee filter 7×7 sudah diterapkan |
| 2 | `SILVER` | `INDICES` | modis | NDVI + NDWI sudah dihitung |
| 2 | `SILVER` | `ACCUMULATED` | gpm | jendela 24h/72h/7d sudah dibangun |
| 3 | `GOLD` | `COG` | semua | Cloud-Optimized GeoTIFF, HTTP range-readable |
| 4 | `FUSION` | `FUSED` | lintas-source | HDF5 multi-modal |
| — | `PREVIEW` | `PREVIEW` | semua | PNG turunan, di luar rantai lineage |

**Why**:

1. **BRONZE/SILVER/GOLD tidak lagi berarti apa yang dijanjikan medallion.** GOLD bukan mutu lebih tinggi dari SILVER — pikselnya identik, hanya dibungkus ulang jadi COG. Itu keputusan *format*, bukan *kualitas*. Medallion juga hanya punya tiga level sementara pipeline ini punya enam; `FUSION` dan `PREVIEW` sudah tidak muat sejak awal.

2. **SILVER adalah satu nama untuk tiga operasi yang berbeda jenis** — Lee filter memperbaiki variabel yang sama, NDVI/NDWI menciptakan variabel baru, akumulasi membuat agregat temporal baru. Ini konsekuensi langsung dari D2 (processing level per-satelit): begitu "PROCESSED" didefinisikan per-sensor, tier hasilnya juga tidak bisa satu nama.

3. **ALIGNED dan COG justru seragam, jadi tidak dipecah.** Ketiga source menjamin hal yang identik di rank 1 dan rank 3. Memberi tiga nama berbeda di situ akan mengarang perbedaan yang tidak ada — kesalahan cermin dari nomor 2 — dan memaksa `storage_breakdown` serta filter `?tier=` memakai tiga kosakata untuk satu konsep.

4. **User tidak pernah memilih tier.** Yang dipilih di UI adalah mode per-satelit (RAW/PROCESSED) dan `fusion_strategy`. Tier adalah konsekuensi, bukan input. Nama yang deskriptif membuat isi folder hasil unduhan bisa dibaca tanpa perlu membuka dokumentasi.

5. **Lineage jadi self-documenting.** Baris `data_lineage` yang berbunyi `aligned → indices` langsung terbaca tanpa harus melihat `transformation_type`.

**Mekanisme — nama dipisah dari peringkat**: `TIER_ORDER` sebagai list tidak lagi memadai karena rank 2 punya tiga nilai. Ganti dengan `rank(tier) -> int` yang mengembalikan 0–4 sesuai tabel di atas. Seluruh aritmetika yang ada tetap hidup tanpa perubahan logika:

- `dataset_manager.compute_max_tier` — `max(..., key=rank)`
- `dataset_manager.compute_tiers_to_delete` — perbandingan indeks jadi perbandingan `rank`
- pemetaan tahap-pipeline → indeks tier tertinggi ([dataset_manager.py:30](../etl/dataset_manager.py#L30))
- aturan fusion "baca tier tertinggi yang tersedia per source" — jadi `max(rank)` per source, hasilnya `COG` untuk PROCESSED dan `ALIGNED` untuk RAW

**Call-site terdampak**:

| Berkas | Yang berubah |
|---|---|
| [etl/dataset_manager.py:28](../etl/dataset_manager.py#L28) | `TIER_ORDER` list → fungsi `rank()`; validasi tier ikut source |
| [etl/folder_manager.py:73](../etl/folder_manager.py#L73) | `TIERS` + `TIER_SOURCES` — rank 2 dipetakan per-source, bukan `SOURCES` penuh |
| [etl/database_client.py:321](../etl/database_client.py#L321) | komentar urutan tier yang harus sinkron dengan `rank()` |
| [etl/module4_gold_export.py](../etl/module4_gold_export.py) | rename → `module4_cog_export.py`; `GOLD_PRODUCT_TYPES` → `COG_PRODUCT_TYPES` |
| [etl/module5_orchestrator.py:650](../etl/module5_orchestrator.py#L650) | pemanggil `compute_tiers_to_delete` |
| `api/schemas.py` | `ProductTierEnum` — nilai baru |
| [api/routes/products.py:72](../api/routes/products.py#L72) | deskripsi query `tier=`; nilai rank 2 butuh `IN (...)` tiga nilai |
| `api/routes/preview.py` (sejak dihapus), [quality.py:217](../api/routes/quality.py#L217), [scenes.py:79](../api/routes/scenes.py#L79) | konstanta `ProductTierEnum.SILVER` / `.GOLD` |
| DB | migration: rename nilai pada kolom `product_tier`; rank 2 dipetakan menurut `source` baris tersebut |

**Trade-off**: query "ambil semua produk tahap-menengah lintas source" tidak lagi satu perbandingan kesetaraan, melainkan `IN ('DESPECKLED','INDICES','ACCUMULATED')`. Ini harga yang disengaja: satu nama seragam di posisi itu hanya benar kalau operasinya seragam, dan operasinya tidak seragam.

**Alternatif yang tidak dipilih**:

- **Nama per-satelit untuk SEMUA rank** (mis. S1 `geocoded` / MODIS `floodmap` / GPM `daily` di rank 1). Ditolak karena memecah dua tier yang kontraknya benar-benar identik — lihat alasan 3. Juga memaksa peneliti menghafal tiga kamus untuk menyebut tahap yang setara saat membandingkan source dalam satu ablation study.
- **CEOS Processing Level (L1/L2/L3/L4)**. Standar komunitas EO dan pemetaannya hampir pas, tapi `L2` tetap satu nama untuk tiga operasi berbeda — tidak menyelesaikan keluhan utama — dan angka lebih buram dibaca di path folder ketimbang kata.
- **Dua sumbu terpisah** (`processing_level` × `artifact_form`). Paling benar secara arsitektur, tapi mengubah kedalaman folder dan seluruh skema DB untuk keuntungan yang sudah dicakup penamaan kontrak.
- **Hapus tier dari API/UI, sisakan internal.** Sebagian sudah terjadi (user memang tidak memilih tier), tapi tier tetap harus muncul di `storage_breakdown` dan file browser, jadi namanya tetap perlu jujur.

**Catatan koreksi dokumentasi** (ketidaksinkronan yang ditemukan saat keputusan ini disusun, harus dibereskan bersama migrasi):

1. ~~DOCS/PIPELINE.md (formerly ETL.md) menyatakan layout `{source}/{processing_level}/{tier}/` sementara kode membangun `{YYYYMMDD}/{tier}/{source}/`.~~ **Sudah dibereskan** oleh relayout D15: layout sekarang `{source}/{RAW|PROCESSED}/` dan docs-nya ditulis ulang. Ironisnya bentuk yang diklaim docs lama justru lebih dekat ke bentuk akhir daripada yang dibangun kode saat itu.
2. DOCS/ARCHITECTURE.md (formerly DESIGN.md) menyebut "RAW tier quirk: tidak ada folder tier RAW". Sudah tidak berlaku — `folder_manager.TIERS` memuat `raw` sebagai tier tersendiri. Dengan D14 catatan quirk ini dihapus seluruhnya: `raw/` (native) dan `aligned/` (georeferenced) adalah dua kontrak berbeda yang namanya masing-masing sudah jelas, sehingga tidak ada lagi yang perlu dijelaskan sebagai pengecualian.

## D15: Amandemen D14 — Tier Bukan Lagi Segmen Path

**Decision**: Layout on-disk berubah jadi sumber-di-depan dengan dua laci per sumber (`{source}/{RAW|PROCESSED}/`). Nama tier kontrak dari D14 (`ALIGNED`, `DESPECKLED`, `INDICES`, `ACCUMULATED`, `COG`) **tidak jadi dipakai sebagai nama folder**; tier tetap hidup sebagai nilai `data_products.product_tier`, kosakata `data_lineage`, dan kunci `storage_breakdown`.

**Why**: D14 menjawab "nama tier mana yang jujur". Relayout menjawab pertanyaan yang lebih dulu perlu dijawab — **apakah tier pantas jadi segmen path sama sekali**. Ternyata tidak: yang paling sering diminta user adalah "ambil Sentinel-1 PROCESSED saja", dan di layout lama itu tersebar di satu folder per tanggal per tier. Begitu sumber dan level jadi dua segmen path, tier tidak menyisakan pekerjaan di jalur.

Pemetaannya jatuh tepat pada definisi D2:

| Tier | Laci | Isi |
|---|---|---|
| `BRONZE` | `{source}/RAW/` | terkalibrasi + ter-crop, tanpa Lee — definisi "S1 RAW" di D2 |
| `GOLD` | `{source}/PROCESSED/` | COG analysis-ready |
| `RAW`, `SILVER` | `_work/` | artefak antara, disapu di akhir job |

**Trade-off yang disengaja**: mengulang Lee filter dengan parameter berbeda berarti mengunduh ulang scene-nya (~1,6 GB), karena ZIP SAFE tidak lagi disimpan. Harganya dibayar supaya `{source}/RAW/` dan `{source}/PROCESSED/` berarti persis seperti yang dijanjikan D2, tanpa artefak lain berebut folder yang sama. Sidecar `metadata_qa.json` ikut hilang; metrik kualitasnya sendiri tetap di tabel `quality_metrics`.

**Konsekuensi lain**:
- Tanggal wajib ada di nama berkas. Ketiga sumber sudah melakukannya; hanya PNG preview yang perlu ditambahi prefiks — tanpa itu render tanggal kedua menimpa tanggal pertama.
- `list_date_dirs` berubah fungsi jadi detektor layout lama (`is_legacy_layout`).
- Dua scene Sentinel-1 pada hari yang sama berbagi satu "kunci scene" di listing, karena tidak ada lagi folder scene. Berkasnya tetap terpisah lewat `product_identifier` di nama.
- `_work/` disapu di akhir SETIAP job, bukan hanya saat `fusion_output_only` — isinya scratch menurut definisinya sendiri.

**Tidak ada migrasi**: dataset pra-relayout dibiarkan apa adanya, dideteksi `is_legacy_layout()`, dan panel Struktur menampilkan pesan "format lama" alih-alih merender pohon dengan kosakata yang sudah tidak berlaku. Berkasnya tetap bisa diunduh utuh.

## D16: Bbox JAWA Dipecah Jadi 4 Sub-Dataset, Bukan Dipersempit

**Decision**: Dataset 26 (JAWA) diganti oleh empat dataset bersebelahan 26a–26d dengan bbox strip membujur. Bbox tunggal yang lebih kecil **tidak dibuat**, karena tidak menghemat apa pun.

**Why**: Bbox JAWA (105,2095467 −8,780418 → 114,6053892 −5,8755039) memuat 333.976 km², 60,4% di antaranya laut. Tetapi extent poligon darat OSM di dalam bbox itu persis sama dengan bbox-nya — Jawa menyentuh keempat sisinya, karena pulaunya memanjang diagonal: ujung barat di utara, ujung timur di selatan. Lautnya bukan margin di tepi, melainkan ruang di dalam rectangle yang tidak diisi pulau. Memangkas tepi mana pun akan memotong daratan.

Penghematan hanya datang dari memecah jadi beberapa kotak (darat + buffer 5 km = 45,96%, batas bawah teoretis):

| Strip | Area | Hemat |
|---|---|---|
| 1 (asal) | 333.976 km² | 0% |
| 2 | 283.077 km² | 15,2% |
| **4** | **238.400 km²** | **28,6%** |
| 8 | 210.514 km² | 37,0% |
| 16 | 196.388 km² | 41,2% |
| 24 | 193.912 km² | 41,9% |

**Empat dipilih, bukan delapan**: 8 strip menghemat 8,4 poin lebih banyak tetapi menggandakan jumlah stack yang diserahkan ke ML engineer. Setelah 8, tiap kotak tambahan hanya menambah overhead orkestrasi.

**Bbox** (sudah dikunci ke kisi terpaku `datasets.fusion_grid` dataset 26, piksel 9,100297437167133e−05°, supaya piksel sub-dataset sejajar induknya):

| Sub | bbox_wkt | Area | Darat | Piksel |
|---|---|---|---|---|
| 26a | `POLYGON ((105.2095467 -7.6066535, 107.5585155 -7.6066535, 107.5585155 -5.8755039, 105.2095467 -5.8755039, 105.2095467 -7.6066535))` | 49.722 km² | 55,5% | 25812×19023 |
| 26b | `POLYGON ((107.5585155 -7.9009571, 109.9074842 -7.9009571, 109.9074842 -5.8788710, 107.5585155 -5.8788710, 107.5585155 -7.9009571))` | 58.060 km² | 56,4% | 25812×22220 |
| 26c | `POLYGON ((109.9074842 -8.4517981, 112.2564530 -8.4517981, 112.2564530 -5.8755039, 109.9074842 -5.8755039, 109.9074842 -8.4517981))` | 73.928 km² | 56,6% | 25812×28310 |
| 26d | `POLYGON ((112.2564530 -8.7804098, 114.6054218 -8.7804098, 114.6054218 -6.8020962, 112.2564530 -6.8020962, 112.2564530 -8.7804098))` | 56.691 km² | 52,9% | 25812×21739 |

Laut turun dari 60,4% ke 44,6%. Batas lat tiap strip = extent darat+5 km di dalam strip itu, dibulatkan ke kisi.

**Satu bbox per dataset adalah batas skema**: `datasets.bbox_wkt` kolom tunggal NOT NULL ([etl/database_client.py:908](../etl/database_client.py#L908)). Karena itu pemecahan berarti empat dataset, bukan empat baris bbox di satu dataset. ML engineer menerima empat stack bersebelahan yang piksel-sejajar, bukan satu.

**Yang TIDAK dijanjikan angka ini**: penghematan **area olahan**, bukan GB unduhan. Setelah diukur (D17), unduhannya justru NAIK.

## D17: Footprint Scene S1 Tidak Pernah Tercatat

**Temuan, belum diperbaiki.** Untuk jendela 1–6 Desember 2025, 18 dari 19 baris `satellite_scenes` menyimpan bbox dataset sebagai `bbox`-nya, bukan footprint SAFE yang sebenarnya; hanya satu baris yang punya footprint nyata (387 km²). Akibatnya setiap pertanyaan "scene mana yang gugur kalau bbox dipersempit" tidak bisa dijawab dari database, dan penghematan biaya unduh D16 tidak terhitung. Perbaikannya: isi `satellite_scenes.bbox` dari footprint di metadata produk saat discovery, lalu hitung ulang.


## D18: Pemecahan Menghemat Olahan tapi Menaikkan Unduhan

**Terukur 2026-09-21**, setelah 26a–26d (dataset 27–30) dibuat dan discovery-nya jalan:

| | Scene S1 di-fetch | Scene unik |
|---|---|---|
| Dataset 26 (satu bbox) | 14 | 14 |
| 26a+26b+26c+26d | 24 | 15 |

Sembilan scene diunduh **dua kali** karena footprint-nya memotong batas strip. Jadi D16 menukar **−28,6% area olahan** dengan **+71% operasi unduh**. Ini menjawab pertanyaan yang D17 sebut belum terjawab: footprint tidak perlu tersimpan di `satellite_scenes` untuk mengukurnya — cukup hitung scene yang ditemukan tiap strip.

Konsekuensinya arah penghematan jadi berlawanan tergantung sumber daya mana yang langka. Kalau kuota/waktu unduh yang mahal, memecah merugikan. Kalau CPU fusi dan disk stack yang mahal, memecah menguntungkan. Batas strip yang digeser supaya jatuh di celah antar-jalur orbit S1 akan mengurangi duplikasi, tetapi belum dicoba.

**Dua kendala operasional yang muncul saat run pertama:**
- Menjalankan empat job serentak memicu **HTTP 429** dari Copernicus; job 23 (JAWA_B) FAILED. Strip harus dijalankan berurutan, bukan paralel.
- Sisa disk 50 GB dari 953 GB. 24 unduhan (~41 GB) plus empat stack fusi (~22 GB) tidak muat. Perlu pembebasan ruang lebih dulu.

## D19: Penggabungan Lintas Dataset, dan Kenapa Strip Jawa Belum Bisa Digabung

**Modul**: [etl/dataset_merge.py](../etl/dataset_merge.py), endpoint `/api/merge/candidates` dan `/api/merge/run`, panel "Merge Datasets" di atas daftar dataset (Dataset Catalog).

Pemecahan AOI (D16) menyisakan N stack terpisah per tanggal. Modul ini menyatukannya kembali dengan **menempel, bukan meresample**: resample akan menginterpolasi backscatter SAR, besaran fisis dalam dB yang rata-ratanya tidak bermakna di batas darat/air. Karena itu grid yang tidak sejajar **ditolak**, bukan dipaksakan — `GridMismatch` ada supaya kegagalannya terang-terangan, bukan diam-diam mengubah angka.

Alurnya dua langkah, LIHAT lalu IZINKAN. `GET /candidates` tidak pernah menulis; `POST /run` tidak pernah menebak kandidat dan menolak kalau `dataset_ids` tidak disebut. Yang tahu apakah beberapa strip itu memang satu pulau yang sama adalah peneliti.

**Temuan yang membatalkan satu klaim D16.** D16 menjanjikan piksel sub-dataset sejajar dengan induknya karena batas strip dikunci ke `datasets.fusion_grid` dataset 26. Dijalankan pada stack yang sungguh ada, penggabungannya menolak — dan benar menolak:

| Dataset | Resolusi grid fusion |
|---|---|
| 26 (dipaku, sudah dihapus) | 9,100297437167133e−05 |
| 27 JAWA_A, 28 JAWA_B | 9,10306849989e−05 |
| 29 JAWA_C, 30 JAWA_D | 9,066768187e−05 |

Mengunci **bbox** ke grid dataset 26 tidak mengunci **grid fusion**-nya. Tiap dataset memaku grid-nya sendiri dari resolusi raster S1 miliknya sendiri, persis seperti yang sudah diperingatkan: grid fusion bukan konstanta, ia ikut scene. Akibatnya jarak bujur yang di grid 26 tepat 25812 piksel menjadi 25804,14 piksel di grid baru — meleset 0,14 piksel, jadi tidak bisa ditempel.

**Perbaikannya tidak butuh kode baru.** `_dataset_grid` sudah menahan diri kalau grid sudah terpaku (`_load_pinned_grid`, [module9_fusion.py:1298-1299](../etl/module9_fusion.py#L1298-L1299)) sebelum memanggil `_pin_grid` ([module9_fusion.py:1433](../etl/module9_fusion.py#L1433)) yang menulis kolomnya. Jadi mengisi kolom itu lebih dulu dengan satu grid bersama untuk keempat strip — resolusi sama, origin berselisih kelipatan bulat piksel — akan membuat fusion memakainya apa adanya. Yang harus dibayar: stack yang sudah terlanjur dirakit di grid lama perlu dirakit ulang.

**Pelajaran untuk pemecahan berikutnya (Sumatra, dan seterusnya)**: grid bersama dipaku ke SEMUA sub-dataset sebelum fusion pertama jalan, bukan disimpulkan dari bbox. Bbox menentukan di mana, grid menentukan di kisi mana — dan hanya yang kedua yang menentukan bisa-tidaknya digabung.


## D20: Layer Referensi Membangun Ulang Diri Saat Grid Berubah

**Penjaga idempoten yang hanya memeriksa keberadaan berkas adalah bug.** `_ensure_land` dan `_ensure_occurrence` dulu mengembalikan `"exists"` begitu `.tif`-nya ada. Ketika keempat strip Jawa dipakukan ke satu grid bersama (D19) setelah masks-nya terlanjur dibuat, keenam berkas itu tertinggal di grid lama dan tidak pernah dibangun ulang:

| Dataset | Mask lama | Grid terpaku |
|---|---|---|
| 27 JAWA_A | 25805 x 19018 | 25907 x 19093 |
| 28 JAWA_B | 25805 x 22214 | 25908 x 22302 |
| 29 JAWA_C | 25908 x 28415 | 25907 x 28415 |

Yang membuatnya berbahaya adalah diamnya. Berkasnya tetap terbuka normal, tidak ada error di mana pun, tapi `mask[r,c]` tidak lagi menunjuk piksel yang sama dengan `stack[r,c]`. Konsumen yang mengindeks keduanya berdampingan membaca lokasi yang salah tanpa pernah diberi tahu — dan pada JAWA_C selisihnya cuma satu kolom, yang tidak akan pernah terlihat dari inspeksi mata.

**Perbaikannya**: penjaga sekarang membandingkan grid berkas yang ada dengan `fusion_grid` terpaku (`_grid_matches`, toleransi setengah piksel supaya galat pembulatan lewat JSON tidak memicu bangun ulang percuma) dan membangun ulang saat berbeda. Pemulihannya **terjadi sendiri** — tidak menunggu seseorang ingat memanggil `force=True`, karena yang menyebabkan kerusakan ini justru tidak adanya seorang pun yang tahu harus melakukannya.

**Padanannya untuk stack sudah ada**: `audit_dataset_grids` ([module9_fusion.py:1361](../etl/module9_fusion.py#L1361)) memeriksa setiap stack terhadap grid terpaku tiap kali fusion menulis, dan memperingati tanpa menggagalkan job. Yang hilang memang hanya sisi mask-nya. Setelah D20, kedua turunan grid punya penjaganya masing-masing.

**Sisa pekerjaan yang TIDAK diperbaiki sendiri**: tiga stack yang lahir sebelum pemakuan tetap di grid lama dan hanya bisa dipulihkan dengan fusi ulang — `27/fusion_20251204`, `27/fusion_20251206`, `28/fusion_20251204`. Audit melaporkannya; memperbaikinya keputusan operator, karena merakit ulang stack berjam-jam tidak boleh dipicu diam-diam oleh penjaga.


## D21: Merakit Ulang Satu Tanggal Tanpa Mengunduh Ulang

**Modul**: [etl/refusion.py](../etl/refusion.py).

Stack fusion bisa jadi usang tanpa scene-nya ikut usang — tiga stack strip Jawa tertinggal di grid lama setelah pemakuan grid bersama (D19). Ternyata tidak ada jalur untuk memperbaikinya:

- `run_dataset_job` **melewati scene yang `scene_is_done`** (CLEANUP/COMPLETED). Job 22 yang diulang selesai dalam 0,04 detik tanpa menyentuh fusion sama sekali.
- Mereset status scene memang memaksa pipeline mengulang, tapi mengulang **dari DOWNLOAD**. Sejak D15 ZIP SAFE tidak disimpan, jadi harganya ~1,7 GB per scene — 17 GB untuk pekerjaan yang tidak butuh satu byte pun dari jaringan, karena raster yang dibutuhkan fusi sudah ada di `sentinel-1/PROCESSED/`.

**Memakai ulang `_finalize_date`, bukan memanggil `create_fusion_stack`.** Dua dari tiga tanggal yang diperbaiki tertutup lebih dari satu frame S1 (JAWA_B 4 Desember: tiga frame). Memanggil `create_fusion_stack` dengan satu `scene_id` akan menghasilkan stack yang cuma memuat satu frame — persis penyakit yang `s1_mosaic` dibuat untuk menyembuhkan. Urutan mosaik → preview → fusi → layer referensi hidup di `_finalize_date`; menirunya berarti membuat salinan kedua yang menyimpang diam-diam begitu salah satunya diubah. Jadi modul ini menyusun `_JobContext` yang sama dan memanggil fungsi yang sama.

**Hasilnya**, tanpa satu pun unduhan:

| Dataset | Tanggal | Frame | Waktu |
|---|---|---|---|
| 27 JAWA_A | 20251206 | 1 | 95 detik |
| 27 JAWA_A | 20251204 | 2 (mosaik) | ~100 detik |
| 28 JAWA_B | 20251204 | 3 (mosaik) | ~200 detik |

Audit grid keempat strip sekarang bersih (11 stack, 0 tidak cocok), dan kandidat penggabungan naik dari 2 jadi **4 tanggal, semuanya bisa digabung**.

**Batasan yang disengaja**: hanya untuk tanggal yang raster PROCESSED-nya masih ada. Tanggal yang rasternya sudah tersapu memang harus lewat pipeline penuh, dan modul ini menolaknya alih-alih menghasilkan stack separuh.

## D22: OS-Level File Lock + Atomic Write, Bukan Penanda Database

**Modul**: [etl/job_lock.py](../etl/job_lock.py), [etl/atomic_write.py](../etl/atomic_write.py). Lihat juga DOCS/PIPELINE.md "Concurrency & Durability Safeguards".

**Kejadian**: dataset 31/32 (21 Sep 2026) berakhir dengan granule GPM korup dan dua event `SCENE_PIPELINE` COMPLETED parsial untuk tanggal yang sama. Penyebabnya `uvicorn --reload`: proses baru mulai sebelum proses lama benar-benar berhenti, `recover_interrupted_jobs()` di proses baru me-resume job yang **masih** dikerjakan proses lama, dan kedua proses menulis berkas yang sama secara bersamaan.

**Decision**: kunci kepemilikan job pakai lock berkas tingkat OS (`msvcrt.locking` di Windows, `fcntl.flock` di POSIX) per `job_id`, bukan penanda di database atau berkas PID. Penulisan berkas keluaran lewat `os.replace()` dari berkas sementara (`atomic_path()`), bukan menulis langsung ke path final.

**Why**:
- **Lock berkas OS, bukan flag database**: satu-satunya properti yang benar-benar dibutuhkan adalah lock harus lepas sendiri begitu proses pemegangnya mati dengan cara apa pun — exit normal, crash, taskkill. Kernel menjamin itu untuk lock berkas. Flag boolean di tabel `dataset_jobs` tidak: proses yang mati sebelum sempat membersihkan flag-nya meninggalkan job terkunci selamanya sampai ada operator yang sadar dan membersihkannya manual.
- **Bukan berkas PID**: PID yang ditinggalkan proses yang di-kill tidak bisa dibedakan dari PID yang masih hidup tanpa menebak, dan OS memakai ulang PID. Lock berkas OS tidak punya masalah itu.
- **`_active_threads` di `dataset_manager` tidak cukup**: itu cuma melindungi dalam satu proses Python. Race yang sebenarnya terjadi ANTAR proses.
- **Atomic write menutup separuh masalah yang lain**: lock mencegah dua proses menulis berkas yang SAMA bersamaan, tapi tidak mencegah pembaca melihat berkas yang SEDANG ditulis (proses lain, atau bahkan proses yang sama di percobaan yang diulang). `atomic_path()` menjamin path akhir selalu berisi versi lama yang utuh atau versi baru yang utuh, tidak pernah di antaranya.

**Trade-off**: kegagalan membuka berkas lock (disk penuh, folder read-only) sengaja **tidak menghentikan job** — job jalan tanpa lock, karena race hanya muncul saat ada dua proses, dan tidak berjalan sama sekali jauh lebih buruk daripada race yang jarang terjadi.

## D23: Live Ingestion sebagai Satu Dataset Tersendiri (`dataset_kind='LIVE'`)

> **Di-supersede oleh [D25](#d25-live-monitoring-per-daerah-satu-dataset-live_area-per-daerah).** Dataset LIVE tunggal tidak lagi dijadwalkan dan tidak tampil di UI; endpoint `/api/live` lamanya dipertahankan hanya untuk kompatibilitas. Gagasan intinya — memakai ulang mesin dataset biasa alih-alih membangun konstruksi terpisah — justru diteruskan oleh D25.

**Decision**: ingestion harian dijalankan atas SATU dataset yang ditandai `dataset_kind='LIVE'` (kolom `datasets.dataset_kind`, [etl/database_client.py:942](../etl/database_client.py#L942)), bukan sebagai flag "jadwalkan ulang" pada dataset mana pun, dan bukan konstruksi terpisah dari tabel `datasets`.

**Why**: seluruh mesin pemrosesan — orchestrator, folder layout, tier cleanup, storage summary, endpoint `/api/datasets/{id}/*` — sudah dibangun di atas "satu baris `datasets`, satu folder, satu rangkaian job". Membuat live ingestion sebagai flag berulang pada dataset APA PUN berarti dataset itu punya dua identitas sekaligus (studi ablasi yang dibekukan pada rentang tanggal tertentu, DAN aliran yang terus tumbuh) — dua konsep yang butuh aturan retensi dan tampilan UI yang bertentangan. Menjadikannya dataset tersendiri berarti seluruh mesin yang sudah ada dipakai ulang tanpa modifikasi; yang baru hanya `live_dataset_sources` (per-satelit enable flag, satu baris per source karena cuma ada satu dataset LIVE) dan `etl/live_scheduler.py` (cron yang menjalankannya).

**Konsekuensi**: `GET /api/datasets` (list biasa) memfilter `dataset_kind=STANDARD` secara eksplisit supaya dataset LIVE tidak muncul di daftar "Dataset Catalog" (dulu "Dataset Saya") bercampur dengan studi ablasi; ia hanya terlihat lewat `/api/live`.

## D24: Layer Referensi Darat/Air sebagai Metadata Non-Fatal, Bukan Bagian Lineage

**Modul**: [etl/reference_layers.py](../etl/reference_layers.py), [etl/land_mask.py](../etl/land_mask.py), [etl/water_occurrence.py](../etl/water_occurrence.py), migrasi [023_reference_land_polygons.sql](../database/migrations/023_reference_land_polygons.sql).

**Decision**: bangun dua raster referensi per dataset — jarak bertanda ke garis pantai (dari poligon darat OSM) dan frekuensi air permanen (dari JRC Global Surface Water) — sebagai berkas `masks/*.tif` di luar rantai `data_products`/`data_lineage` sama sekali, dan jangan pernah gagalkan job kalau pembuatannya gagal.

**Why**:
- **Di luar lineage karena bukan turunan satu scene.** Setiap tier lain di lineage adalah transformasi satu input jadi satu output yang bisa dilacak checksum-nya. Layer referensi bukan itu — ia properti AOI (dari tabel referensi statis + grid fusion dataset), sama untuk seluruh rentang tanggal dataset. Memaksakannya ke `data_products` akan mengarang scene/job asal yang tidak sungguh ada.
- **Non-fatal karena informasi tambahan, bukan mata rantai wajib.** Dataset tanpa layer referensi (dibuat sebelum fitur ini ada, atau tabel `reference_land_polygons`/tile JRC belum termuat) tetap dataset yang sah dan lengkap — FUSED tetap bisa dipakai tanpa masks/. Menggagalkan job berjam-jam karena baris referensi belum termuat akan menghukum kesalahan konfigurasi yang tidak berkaitan dengan pipeline utama.
- **Sungai/danau sengaja tidak dilubangi dari poligon darat.** Luapan sungai adalah sinyal yang justru dicari; melubangi poligon di sana akan membuat piksel banjir sungai selalu terhitung "laut/air", menyembunyikan tepat kejadian yang ingin ditangkap.
- **Idempotensinya harus sadar grid, bukan cuma sadar keberadaan berkas** — lihat D20 untuk bug yang ditemukan justru dari keputusan ini (berkas ada tidak berarti berkas masih cocok dengan grid fusion saat ini).

## D25: Live Monitoring per Daerah, Satu Dataset `LIVE_AREA` per Daerah

**Modul**: [etl/live_monitor.py](../etl/live_monitor.py), [etl/live_cycle.py](../etl/live_cycle.py), `live_metrics/preview/interpret/forecast.py`, migrasi [025](../database/migrations/025_live_monitoring.sql)/[026](../database/migrations/026_live_area_waiting.sql). Brief: `LIVE_MONITORING.md`. Mekanisme lengkap: DOCS/PIPELINE.md "Live Monitoring".

**Latar**: dataset LIVE tunggal (D23) hanya mengunduh dan menumpuk data — tidak ada yang membantu orang awam memahami kondisi daerahnya, dan data tumbuh tanpa batas. Masukan dosen: harus ada otomatisasi yang benar-benar mengurangi kerja, dan tampilan yang bisa dibaca publik.

**Decision**:
- Satu **Daerah Live** = satu baris `live_areas` + satu baris `datasets` ber-`dataset_kind='LIVE_AREA'` yang diproses `run_dataset_job` biasa dengan konfigurasi tetap (3 sumber PROCESSED, simpan COG saja, `CO_OCCURRENCE`, PREVIEW pipeline mati). Prinsip D23 dipertahankan: mesin dataset dipakai ulang, bukan disalin.
- **Scene = tanggal akuisisi Sentinel-1**, bukan hari kalender; retensi 1–12 scene; maksimal 5 daerah.
- Keluaran per scene adalah **angka kecil + 8 PNG + kalimat**, bukan HDF5: metrik disimpan di `live_scenes.metrics` sehingga grafik, forecast, dan audit tetap hidup setelah berkasnya dihapus retensi.
- Kalimat kondisi **rule-based** ("Showing … in … condition because …") dengan satu tabel `THRESHOLDS`, bukan LLM: harus bisa diaudit dan menyebut angka pembanding.
- Forecast **tanpa fitting** (SES/Holt teredam dengan parameter tetap, `ceil(n/3)` langkah): dengan ≤ 12 titik, mengoptimasi parameter cuma menghafal derau.
- `live_scenes`/`live_events` **bukan FK** ke apa pun: log harus hidup lebih lama dari scene, dataset, dan daerah yang dirujuknya.
- Penghapusan **hard delete** yang dibatasi ke root dataset `LIVE_AREA` milik daerah itu (`_LiveFiles`, `UnsafeDeletion`), sehingga berkas dataset biasa mustahil ikut terhapus walau granule-nya identik.
- Siklus antardaerah **diserialkan** (`_CycleGate`, FIFO berdasarkan `last_checked_at`, status `WAITING`) dan berjalan di prioritas rendah terhadap unduhan Dataset Catalog (D26) — Live adalah pekerjaan latar, pengguna yang sedang menunggu dataset-nya didahulukan.

**Penyimpangan yang disengaja dari brief**: brief meminta MODIS LST dan intensitas hujan maksimum GPM. Keduanya tidak ada di pipeline (MODIS = MCDWD flood + indeks MOD09; GPM = IMERG harian), jadi dipakai FLOOD/NDVI/NDWI dan jendela 7 hari — lebih jujur daripada mengarang produk baru hanya untuk kartu.

**Trade-off**: satu siklus pada satu waktu membuat backfill beberapa daerah baru mengantre lama; dataset LIVE lama tidak dimigrasi, hanya dibiarkan.

## D26: Batas Koneksi Global per Penyedia + Antrean Job, Bukan Paralelisme per Job

**Modul**: [etl/download_guard.py](../etl/download_guard.py), [etl/dataset_manager.py](../etl/dataset_manager.py) (`MAX_ACTIVE_JOBS`).

**Kejadian**: setiap job memulai thread-nya sendiri begitu dibuat, dan tiap job membuka `S1_PARALLEL_DOWNLOADS` koneksi CDSE. Lima dataset = 15 unduhan S1 serentak; CDSE membalas 429 dan memutus koneksi, sehingga scene sehat gagal permanen (okt_dec_2025_hybrid: 12 scene, jul_sep_2025_hybrid: 236). Status `QUEUED` hanya label. Tiap scene juga login CDSE sendiri, dan token NASA yang kedaluwarsa diulang-ulang seolah gangguan jaringan.

**Decision**:
- **Slot koneksi global per penyedia** (CDSE 3, LAADS 4, GES DISC 4) yang dibagi semua job dan siklus Live, dengan `PrioritySemaphore` agar Live (`low_priority`) selalu mengalah ke Dataset Catalog.
- **Antrean job nyata**: paling banyak `MAX_ACTIVE_JOBS` (2) job berjalan; sisanya `QUEUED` FIFO dan dimulai saat slot kosong.
- **Token CDSE dibagi** per proses; 401 di tengah unduhan memperbarui token tanpa menghabiskan jatah retry.
- **429/503 menghormati `Retry-After`** (dibatasi 300 s), 429 punya jatah retry sendiri yang lebih longgar; **circuit breaker** per penyedia setelah kegagalan koneksi beruntun.
- **NASA 401/403 gagal cepat** dan dimunculkan sebagai peringatan token di UI — itu masalah kredensial, bukan data, dan mengulanginya hanya membuang waktu lalu menghasilkan lapisan NaN diam-diam.
- `.part` scene yang gagal **tidak disapu** di akhir job supaya retry berikutnya bisa resume.

**Why bukan sekadar menurunkan `S1_PARALLEL_DOWNLOADS`**: batas per job tidak membatasi jumlah job. Yang dibatasi penyedia adalah total koneksi akun, jadi batasnya harus global.

## D27: Laporan Dataset Sinkron, Read-Only, dan Tidak Mengarang Angka

**Modul**: [etl/report_generator.py](../etl/report_generator.py), [etl/report_stats.py](../etl/report_stats.py), [etl/report_forecast.py](../etl/report_forecast.py), [api/routes/report.py](../api/routes/report.py). Isi: DOCS/REPORT.md.

**Decision**:
- **Sinkron**, bukan job + polling: laporan hanya membaca agregat DB, statistik piksel COG MODIS/GPM (~10 ms/berkas), dan merender chart kecil — detik, bukan jam. Pola sama dengan unduhan ZIP.
- **Read-only & terisolasi**: tidak menulis ke DB atau ke produk; kegagalan menjadi HTTP 400, tidak mengganggu ETL.
- **Cache seluruh PDF** di `reports/` dan pakai ulang selama lebih baru dari `datasets.updated_at`; `?force=true` membuat ulang.
- **reportlab**, bukan weasyprint: pure Python, tanpa GTK/Pango yang menyulitkan instalasi Windows.
- **Tidak ada angka contoh dari spesifikasi.** Spesifikasi awal mencontohkan validasi ground-truth, akurasi geolokasi, koherensi interferometrik, dan LST — tidak satu pun diukur pipeline ini. Bagian itu diisi proksi yang benar-benar terukur (konsistensi silang antarsensor, fraksi piksel valid, stabilitas backscatter musiman) dengan catatan eksplisit, atau dikosongkan.
- **Prakiraan konservatif**: horizon = sepertiga periode dataset, model dipilih lewat backtest pada sepertiga akhir, dan model yang tidak mengalahkan metode naif tidak dipakai.

## D28: Antarmuka Berbahasa Inggris, Landing Page Terpisah

**Decision**: seluruh teks UI dan pesan error API diganti dari Bahasa Indonesia ke Bahasa Inggris (tab: Create Dataset, Dataset Catalog, Live Monitoring). `/` kini landing page (`web/index.html`), aplikasi pindah ke `/app`. Komentar kode tetap sebagian besar berbahasa Indonesia, begitu juga entri keputusan ini.

**Konsekuensi**: label lama yang masih muncul di dokumen historis ("Buat Dataset", "Dataset Saya", "Pakai Config Sebelumnya", "Gabungkan Dataset", "format lama") merujuk ke elemen yang sama dengan nama barunya ("Create Dataset", "Dataset Catalog", "Reuse Previous Config", "Merge Datasets", legacy layout notice).

## D29: Access Key Bersama + Sesi Cookie (Supersede D12; untuk browser digantikan D33)

**Decision**: satu access key (env `API_KEY`) melindungi seluruh `/api/*` plus `/docs`, `/redoc`, `/openapi.json` ([api/auth.py](../api/auth.py)). Browser login sekali (`POST /api/auth/login`) dan menerima cookie sesi HttpOnly + `SameSite=Strict` bertanda tangan HMAC; klien non-browser mengirim `X-API-Key` atau `Authorization: Bearer`. Publik tanpa login: landing page + aset statis, `/api`, `/api/health`, `/api/orbits`, `/api/public/stats`, `/api/auth/*`. `API_KEY` kosong = hanya klien loopback tanpa header proxy yang dilayani (403 untuk yang lain). CORS tidak lagi `*`: bawaannya tanpa origin lain, opsional lewat `CORS_ORIGINS`.

**Why**: audit pra-produksi menemukan endpoint penghapusan (`POST /api/storage/cleanup`, `DELETE /api/datasets/{id}`, `POST /api/live/clear`, ...) terbuka untuk siapa pun yang bisa membuka URL, ditambah `allow_origins=["*"]` dengan credentials. Cookie dipilih karena UI memuat preview, unduhan, dan PDF lewat `<img src>`/`<a href>` yang tidak bisa mengirim header. Satu key bersama, bukan akun per pengguna: platform ini dipakai satu lab, dan model user/role adalah perubahan skema yang belum dibutuhkan. Mode lokal tanpa key menjaga pengembangan di laptop tetap tanpa konfigurasi sambil memastikan server yang lupa diberi key tidak terbuka ke jaringan.

**Konsekuensi**: POST/PUT/PATCH/DELETE yang hanya diautentikasi cookie wajib membawa `X-Requested-With: DataLab` (CSRF); `api()` di web/app.js menambahkannya. Landing page tidak lagi membaca daftar dataset/scene/area — angka agregatnya dari `/api/public/stats` (cache 60 detik). Mengganti `API_KEY` membatalkan semua sesi. Bila kelak butuh akun per orang, middleware `require_auth` adalah satu-satunya titik yang berubah.

## D30: Handler Route Sinkron (`def`), Bukan `async def`

**Decision**: seluruh handler di `api/routes/` adalah `def` biasa, yang dijalankan FastAPI di threadpool. Operasi yang dulu kebetulan aman karena berurutan kini dikunci eksplisit ([etl/keyed_lock.py](../etl/keyed_lock.py)): laporan per dataset (`ReportGenerator.generate`), merge/hapus/render ulang per tanggal (`api/routes/merge.py`), dan cleanup storage (satu kunci global).

**Why**: handler `async def` yang memanggil SQLAlchemy sinkron, membaca disk, atau membangun PDF memblokir event loop — selama satu laporan dibuat, seluruh server (termasuk halaman web dan `/api/health`) tidak merespons. `tests/test_auth.py::test_api_route_handlers_are_not_coroutines` menjaga agar tidak ada handler yang kembali menjadi coroutine.

**Konsekuensi**: PDF laporan dan JSON-nya kini ditulis atomik (`etl/atomic_write.py`); dulu pembuatan yang gagal di tengah jalan meninggalkan `report_*.pdf` separuh jadi yang lalu disajikan sebagai cache. Jumlah permintaan bersamaan dibatasi threadpool (40) dan pool koneksi DB (`DB_POOL_SIZE` + `DB_MAX_OVERFLOW`).

## D31: Laporan per Audiens, dengan Ambang dari Regulasi/Standar

**Modul**: [etl/report_analyst.py](../etl/report_analyst.py), [etl/report_weather.py](../etl/report_weather.py), [etl/report_rain_indices.py](../etl/report_rain_indices.py); `?audience=engineer|analyst|weather` di [api/routes/report.py](../api/routes/report.py). Isi: DOCS/REPORT.md, "Audience reports".

**Decision**: selain laporan engineer (tetap default, tidak berubah), ada dua PDF+JSON terpisah: laporan *data analyst* dan buletin *pemantau cuaca* (peringatan dini). Tiga file terpisah, bukan satu PDF bertingkat, supaya tiap pembaca menerima dokumen pendek yang relevan; tiap audiens punya cache sendiri (`report-analyst_*`, `report-weather_*`, nama `report_*` lama dipertahankan).

**Setiap ambang dan metode wajib punya rujukan** (tabel B1–B12 di REPORT.md): status & warna dari Perban BMKG 9/2022; ambang curah hujan tinggi dan kekeringan dari Perban BMKG 9/2019; kelas hujan harian BMKG; indeks ETCCDI; outlier modified z (NIST); tren Mann-Kendall + Sen + Hamed–Rao; kelengkapan bulanan WMO-No. 1203. Yang tidak punya dasar atau tidak didukung data **tidak dihitung**: SPI (WMO-No. 1090 butuh ≥ 20–30 tahun), R95p (butuh baseline 1961–1990), ambang dB air untuk Sentinel-1 (tidak ada nilai baku tunggal).

**Why**: pemantau cuaca bekerja dengan status Waspada/Siaga/Awas BMKG; status yang dikarang sendiri akan menyesatkan. Perban 9/2022 hanya menetapkan tingkatan dan warna tanpa angka mm, sedangkan angka mm ada di Perban 9/2019 — itu yang dipakai.

**Konsekuensi**:
- Status di buletin adalah **indikator** menurut ambang BMKG yang diterapkan pada hujan GPM *teramati*, padahal regulasi menerapkannya pada prakiraan probabilistik BMKG; ini dicetak sebagai "not an official BMKG warning".
- Data hilang tidak ditebak: jumlah periode tidak lengkap = batas bawah (hanya bisa memastikan ambang terlampaui), hitungan hari tanpa hujan yang terpotong = "≥ N hari"/undetermined.
- `HEAVY_RAIN_MM = 20` di `report_forecast.py` sebenarnya batas bawah hujan *sedang* menurut BMKG (lebat = 50–100). Konstanta tidak diubah agar laporan engineer stabil; buletin memberi label yang benar. Perlu diputuskan terpisah apakah laporan engineer ikut dikoreksi.
- WMO-No. 1203 dikutip lewat dokumen WMO CLINO (PDF aslinya tidak terjangkau saat implementasi) — verifikasi ulang bila dokumen asli tersedia.

## D32: Halaman Models Statis dari Notebook, Aplikasi Streamlit Tetap Terpisah

**Modul**: [web/models.html](../web/models.html), [web/models.js](../web/models.js), [web/models.css](../web/models.css), [scripts/build_models_content.py](../scripts/build_models_content.py), [scripts/models_src/](../scripts/models_src/). Isi: DOCS/INTERFACE.md, "Models Page".

**Decision**: dua repo model yang memakai fusion HDF5 DataLab (Watch Wajo, Water on Jabodetabek) ditampilkan di `/models.html`, bertingkat studi → tahap → model, dengan isi yang **diekstrak dari notebook** oleh skrip build menjadi JSON + WebP statis di `web/models/`. Ringkasan per tahap/model ditulis manual di TOML dan digabung saat build. Aplikasi Streamlit tetap di-deploy terpisah dan hanya ditautkan; torch/streamlit tidak dipasang di server DataLab. Fitur "starter kit" ditunda; kemudian dibangun sebagai D34.

**Why**:
- Statis karena `/api/*` dilindungi key (D29) sedangkan halaman ini untuk pengunjung umum; file di `web/` sudah publik dan tidak menambah permukaan API.
- Diekstrak, bukan disalin tangan, supaya angka dan gambar di website selalu sama dengan notebook; cukup build ulang bila notebook berubah.
- Dimuat bertahap (index → meta studi → JSON satu tahap/model saat dibuka → gambar saat sel ditampilkan). Kode dikirim sebagai teks dan diwarnai di browser: HTML hasil pygments membuat JSON 5× lebih besar (±3,4 MB vs ±0,84 MB untuk kedua studi).
- Teks UI mengikuti D28 (Inggris) dengan toggle Indonesia seperti Home, karena seluruh isi riset berbahasa Indonesia; ringkasan manual ditulis dua bahasa, isi notebook apa adanya.

**Konsekuensi**:
- Skrip build menghapus path pribadi (`C:\Users\<nama>\…`), nama kernel, dan peringatan tqdm yang memuat path dari JSON **dan** dari salinan `.ipynb` yang diunduh, lalu gagal bila pola terlarang masih ada. Notebook di repo model tidak disentuh.
- Bab 7 Wajo ("Analisis Tambahan untuk Revisi") tampil sebagai "Analisis Lanjutan": label "(poin N)" dihapus dari judul, intro bab 7 (yang menyebut feedback dosen dan nomor poin) diganti teks netral, dan `revisi`/`REVISI` diganti `lanjutan`/`LANJUTAN` di seluruh sel, termasuk nama folder `hasil/lanjutan/` dan variabel `N_KONFIG_LANJUTAN`. Akibatnya kode bab 7 di website dan di salinan unduhan **tidak lagi identik** dengan notebook milik pemilik repo, walau tetap konsisten dan bisa dijalankan.
- Jabodetabek menjalankan Preprocessing (bab 2) sebelum EDA (bab 3); halaman memakai urutan tahap seragam dan menampilkan nomor bab asli.
- Kartu Wajo menampilkan model yang dipakai aplikasi (1D-CNN seed 43, MAE 33,64 km²), bukan ensembel lima seed di tabel evaluasi (31,70 km²); keduanya dijelaskan di halaman.
- `.gitignore` mengecualikan `web/models/**` dari aturan `*.ipynb`/`*.png`; hasil build ikut di-commit (±4,3 MB gambar+JSON, dua salinan notebook 5–6 MB) agar halaman jalan tanpa menjalankan build.
- Perbaikan sampingan: aturan menu tarik-turun ponsel di style.css (`.floatnav.expanded .floatnav-tabs`) mengalahkan `body.landing .floatnav-tabs { display: none }`, sehingga Home di layar ≤900px terbuka dengan menu yang menutupi hero. Selektor di landing.css dinaikkan spesifisitasnya.

---

## Prototype → DataLab Changelog

What changed conceptually and architecturally from the earlier Orbit-U Prototype to Orbit-U: The DataLab. The DataLab is developed as a new product; this section exists for developer context only. (Merged in from the former `PROTOTYPE_CHANGELOG.md` — see DOCS/README.md for the current doc set.)

### Core Conceptual Shift

**Prototype**: Fixed pipeline. Hardcoded to ingest all three satellites, always run full processing, always produce fusion. No user choice over processing or fusion behavior.

**DataLab**: Parametric pipeline. Users configure satellites, processing level, fusion strategy, and preview options at dataset creation time. The pipeline branches based on these parameters.

### New: Per-Satellite Processing Configuration

**Prototype**: All three satellites always ran with fixed processing. No user choice.

**DataLab**: Each satellite has its own RAW/PROCESSED toggle, configured independently via a new `dataset_source_config` table:

| Source | RAW (skip) | PROCESSED (full) |
|---|---|---|
| Sentinel-1 | Calibrate + crop only (no Lee filter, no QA) | + Lee filter + QA + COG |
| MODIS | Flood map only (no derived indices) | + NDVI + NDWI computation |
| GPM | Daily rainfall only | + 24h/72h/7d accumulation |

The old single `processing_level TEXT[]` column on `datasets` is replaced by a junction table. The `data_products` table gains a `processing_level` column to tag each artifact.

### New: Fusion Strategy Selection

**Prototype**: Fusion always used full-coverage (fuse every S1 date, fill missing MODIS/GPM with ±1 day search, NaN if unavailable).

**DataLab**: Three strategies available:
- `CO_OCCURRENCE`: Only fuse dates where all selected sources have same-day data
- `FULL_COVERAGE`: Fuse every date, fill missing with ±1-2 day or NaN
- `HYBRID`: Daily auxiliary, S1-anchored fusion dates

The `fusion_products` table gains `fusion_strategy` and explicit `temporal_offset_*` columns.

### New: Selective Satellite Ingestion

**Prototype**: Always ingested Sentinel-1 + MODIS + GPM. All three pipelines always ran.

**DataLab**: Users select 1–3 sources, each with its own processing level. Pipeline only runs modules for configured sources. Fusion disabled when only 1 source configured. API `sources` object replaces the old flat `selected_satellites` array.

### New: Configurable Preview Options

**Prototype**: Previews were all-or-nothing (controlled by `generate_preview: true/false`).

**DataLab**: Users select specific preview types: GRAYSCALE, COLORED, COMPOSITE, or any combination. Empty selection = no previews.

### Changed: Dataset Creation API

**Prototype request**:
```json
{
  "location": "Jabodetabek",
  "date_start": "2024-01-01",
  "date_end": "2024-01-31",
  "tiers": ["GOLD", "FUSION"],
  "name": "..."
}
```

**DataLab request**:
```json
{
  "location": "Jabodetabek",
  "date_start": "2024-01-01",
  "date_end": "2024-01-31",
  "name": "...",
  "sources": {
    "sentinel1": { "processing": ["RAW", "PROCESSED"] },
    "modis": { "processing": ["PROCESSED"] },
    "gpm": { "processing": ["RAW"] }
  },
  "fusion_strategy": "CO_OCCURRENCE",
  "preview_options": ["COLORED"]
}
```

`tiers` is no longer user-facing — derived internally. `sources` replaces both `selected_satellites` and `processing_level`.

### Changed: Products API

New filter parameter: `GET /api/products?processing_level=RAW` to retrieve only RAW-level or PROCESSED-level artifacts.

### Changed: Pipeline Orchestrator

**Prototype**: Linear stage sequence, always all stages, same for all sources.

**DataLab**: Per-source conditional branching:
- S1: Stages 4–6 (Lee filter, QA, COG) skipped if S1 config is RAW-only
- MODIS: NDVI/NDWI computation skipped if MODIS config is RAW-only
- GPM: Accumulation windows skipped if GPM config is RAW-only
- Fusion skipped if single source configured
- Fusion strategy selector determines date matching logic
- Preview stage branches on selected preview types

### Changed: Web Dashboard (Tab 1: Buat Dataset)

**Prototype**: Simple form — location, dates, tier checkboxes, create.

**DataLab**: 4-step wizard:
1. Region & Date (same)
2. Satellite & Processing Selection (new — per-satellite cards with individual RAW/PROCESSED toggles + "Pilih Semua" master toggle)
3. Fusion & Preview (new — fusion strategy radio, preview option checkboxes)
4. Review & Create (new — summary before submission)

### Changed: Dataset Cards (Tab 2)

Now display the dataset's configuration: selected satellites, processing level, fusion strategy. Previously only showed name/region/dates/progress.

### Unchanged

These components carry over architecturally (reimplemented, not forked):
- 6-tier lakehouse storage layout
- Sentinel-1 download + calibrate + crop + Lee filter pipeline
- MODIS download + NDVI/NDWI computation
- GPM download + accumulation windows
- SHA-256 lineage tracking
- PostgreSQL + PostGIS + TimescaleDB schema foundation
- APScheduler live ingestion
- Pause/resume/cancel via threading.Event
- Quality scoring formula
- FastAPI REST API structure
- Vanilla JS + Leaflet frontend architecture

### Changed: Fusion HDF5 Output

**Prototype**: One HDF5 per date with a fixed set of eight layers — all three
sensors, always, NaN-filled when a sensor had no data.

**DataLab**: The group/layer names carry over unchanged
(`/sentinel1/VV`, `/modis/FLOOD`, `/gpm/rainfall_24h`, …), but *which* of them
appear is now derived from `dataset_source_config`:

- An unconfigured source contributes no group at all (a configured source with
  no data that day still gets its group, NaN-filled — the distinction matters
  to a consumer).
- A source configured RAW contributes only its raw artifact: `/modis/FLOOD`
  alone, or `/gpm/rainfall_daily` (a new layer name — one day of rainfall, no
  accumulation, so it is deliberately not called `rainfall_24h`).
- A dataset requesting any source at both levels produces **two** stacks per
  date instead of one.

Filenames gain the level: `fusion_{YYYYMMDD}_{raw|processed}.h5` with a matching
`fusion_metadata_{level}.json`. `data_products.band_name` for a fusion row is
`FUSION_RAW` / `FUSION_PROCESSED` rather than `FUSION`.

### Changed: Preview Output

**Prototype**: `preview/{date}/{grayscale,colored}/`, always rendered from GOLD,
with the RGB composite filed under `colored/`.

**DataLab, as first introduced**: `preview/{date}/{RAW|PROCESSED}/{grayscale,colored,composite}/`.
The level chooses the input tier (GOLD for PROCESSED, BRONZE for RAW) and
separates the two renders, which would otherwise overwrite each other's identically
named PNGs. The composite gets its own folder because its sidecar describes a
channel mapping, not a colormap.

**Superseded by D15**: the `{date}/` segment shown above no longer exists. Since the
D15 relayout, preview lives directly at `preview/{RAW|PROCESSED}/{kind}/` off the
dataset root — two segments, not three — with the date carried in each PNG's
filename instead of a folder. See D15 above and DOCS/PIPELINE.md "On-disk layout".

### Database Migration Path

If migrating from Prototype DB to DataLab DB:

```sql
-- New junction table for per-satellite processing config
CREATE TABLE dataset_source_config (
  config_id SERIAL PRIMARY KEY,
  dataset_id INT NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
  source_name VARCHAR(20) NOT NULL,
  processing_levels TEXT[] NOT NULL DEFAULT '{"PROCESSED"}',
  UNIQUE(dataset_id, source_name)
);

-- Backfill: Prototype always ran all 3 sources as PROCESSED
INSERT INTO dataset_source_config (dataset_id, source_name, processing_levels)
SELECT dataset_id, unnest(ARRAY['SENTINEL1','MODIS','GPM']), '{"PROCESSED"}'
FROM datasets;

-- New columns on datasets
ALTER TABLE datasets ADD COLUMN fusion_strategy VARCHAR(20) DEFAULT 'FULL_COVERAGE';
ALTER TABLE datasets ADD COLUMN preview_options TEXT[] DEFAULT '{"GRAYSCALE","COLORED","COMPOSITE"}';

-- Tag existing products
ALTER TABLE data_products ADD COLUMN processing_level VARCHAR(20) DEFAULT 'PROCESSED';

-- Fusion metadata
ALTER TABLE fusion_products ADD COLUMN fusion_strategy VARCHAR(20) DEFAULT 'FULL_COVERAGE';
ALTER TABLE fusion_products ADD COLUMN processing_level VARCHAR(20) DEFAULT 'PROCESSED';
ALTER TABLE fusion_products ADD COLUMN temporal_offset_modis INT;
ALTER TABLE fusion_products ADD COLUMN temporal_offset_gpm INT;
```

Migration 018 then completes the per-level model (see
`database/migrations/018_fusion_per_processing_level.sql`):

```sql
-- Two stacks per date must be able to coexist
ALTER TABLE fusion_products DROP CONSTRAINT uq_fusion_date_region;
ALTER TABLE fusion_products
  ADD CONSTRAINT uq_fusion_date_region_level
  UNIQUE (feature_date, region_id, processing_level);

-- Room for 'FUSION_PROCESSED'
ALTER TABLE data_products ALTER COLUMN band_name TYPE VARCHAR(20);

-- Empty array must unambiguously mean "no previews"
UPDATE datasets SET preview_options = ARRAY['GRAYSCALE','COLORED','COMPOSITE']
WHERE preview_options IS NULL;
ALTER TABLE datasets ALTER COLUMN preview_options SET NOT NULL;
```

## D33: Akun per Pengguna, Baca Publik, Tulis Butuh Login (Supersede D29 untuk Browser)

**Modul**: [api/auth.py](../api/auth.py), [web/auth.js](../web/auth.js), [scripts/manage_users.py](../scripts/manage_users.py), [database/migrations/027_users_and_dataset_owner.sql](../database/migrations/027_users_and_dataset_owner.sql), [api/routes/users.py](../api/routes/users.py) + [web/accounts.html](../web/accounts.html) (halaman Accounts, admin), [028_users_email_username.sql](../database/migrations/028_users_email_username.sql).

**Manajemen akun**: admin mengelola akun di halaman Accounts (`/api/users`, admin-only): tambah, ubah nama/role, reset password, nonaktifkan. Akun tidak pernah dihapus (nama pembuat dataset tetap ada); ganti role/password atau nonaktifkan menaikkan `token_version`. Admin tidak bisa menurunkan/menonaktifkan dirinya sendiri, dan admin aktif terakhir tidak bisa hilang. Username boleh email (migrasi 028). Akun dummy untuk pengujian lokal: `scripts/seed_dummy_users.py`.

**Decision**: tabel `users` (username, display_name, hash scrypt, role `admin`/`user`, `is_active`, `token_version`) dan kolom `datasets.created_by`. Akun dibuat admin lewat `scripts/manage_users.py`; tidak ada registrasi publik. Login lewat tombol di navbar (semua halaman), bukan modal yang mengunci `/app`. Hak akses:

| Aksi | Tanpa login | user | admin |
|---|---|---|---|
| Lihat catalog, detail, preview, laporan, Live Monitoring | ya | ya | ya |
| Unduh ZIP dataset (`GET /api/datasets/{id}/download`) | tidak | ya | ya |
| Create Dataset, tambah/ubah lokasi, last-config, geocode | tidak | ya | ya |
| Merge (run, build preview) | tidak | ya | ya |
| Hapus/pause/resume/cancel/retry dataset | tidak | miliknya saja | semua |
| Konfigurasi Live (`POST/PATCH/DELETE /api/live/*`), storage, hapus/timpa hasil merge | tidak | tidak | ya |

Aturan per path ada di `required_level()` (dependency global `access_guard`); kepemilikan dataset di `require_dataset_manager()` di route. Catalog menampilkan `created_by_name` (nama tampilan, bukan username, karena endpoint-nya publik).

**Why**: pengguna perlu tahu siapa pembuat dataset dan hanya pembuatnya yang boleh menghapus; satu key bersama (D29) tidak bisa membedakan orang. Melihat dibuka untuk umum karena data ini untuk dibagikan; unduhan ZIP (beban besar) dan semua penulisan tetap dibatasi. Penegakan dipindah dari middleware ke dependency sinkron supaya pembacaan baris `users` berjalan di threadpool (D30).

**Konsekuensi**:
- Cookie membawa `user_id.token_version.kedaluwarsa.HMAC`, ditandatangani `SESSION_SECRET` (fallback turunan `API_KEY`, lalu secret acak per proses). Menaikkan `token_version` (ganti password, ganti role, nonaktifkan) mencabut semua sesi akun itu.
- `API_KEY` tetap diterima untuk klien non-browser sebagai akun layanan ber-role admin; dataset yang dibuatnya tidak punya pemilik.
- Dataset lama (`created_by` NULL) dan dataset `LIVE_AREA` hanya bisa dikelola admin. Mode "hanya localhost bila API_KEY kosong" dihapus: baca memang publik, dan tulis butuh akun.
- `/docs`, `/redoc`, `/openapi.json` butuh login atau API key.

---

## D34: Starter Kit yang Diunduh, Bukan Dijalankan di Server

**Modul**: [starter_kit/](../starter_kit/) (paket `orbitkit`, notebook, [manifest.toml](../starter_kit/manifest.toml)), [scripts/build_starter_kit.py](../scripts/build_starter_kit.py), [web/starter-kit.html](../web/starter-kit.html) + [.js](../web/starter-kit.js) + [.css](../web/starter-kit.css), hasil build di `web/starter-kit/`. Isi halaman: DOCS/INTERFACE.md, "Starter Kit Page".

**Decision**: kit analisis dan pemodelan banjir (EDA; time series: baseline, RF, SVR, LSTM, 1D-CNN; peta piksel: persistence, RF, ContextCNN, Temporal Transformer) diunduh pengguna dan dijalankan di komputernya sendiri pada unduhan DataLab miliknya. Kit tidak membawa data atau model terlatih; semua model dilatih dari nol. `starter_kit/manifest.toml` adalah satu-satunya sumber kebenaran komponen (file, dependensi, kebutuhan data). Halaman `/starter-kit.html` publik tanpa login, dengan dua cara unduh: ZIP penuh (file statis) dan "Download selected", yang dirakit **di browser** dari `files.json` (semua file kit sebagai teks) menjadi ZIP dengan folder puncak yang sama. Tidak ada endpoint `/api` baru.

**Why**:
- Pelatihan model (PyTorch, berjam-jam di mode full) tidak boleh membebani server DataLab, dan torch tidak dipasang di server (sama dengan D32).
- Halaman statis mengikuti D32/D33: file di `web/` publik dan tidak menambah permukaan API. Unduhan dataset tetap butuh login (D33); kit sendiri tidak berisi data.
- Satu manifest dipakai tiga pihak: `orbitkit` (`python -m orbitkit check` menilai komponen mana yang bisa jalan pada data pengguna), skrip build (closure dependensi, ZIP, JSON), dan halaman (tabel kebutuhan data, pemilih komponen). Daftar file tidak pernah ditulis dua kali.
- ZIP parsial dirakit di browser (`CompressionStream('deflate-raw')`, cadangan tanpa kompresi) supaya tidak perlu endpoint dinamis atau ZIP untuk setiap kombinasi komponen. Kit hanya berisi teks (±150 KB terkompresi), jadi satu bundel JSON ±400 KB cukup. Tidak ada pustaka pihak ketiga yang perlu di-vendor.
- Kit adalah implementasi baru yang umum, bukan salinan notebook riset, karena notebook Wajo/Jabodetabek terikat wilayah, path, dan ambang mereka. Metode dan kredit mengikuti kedua studi (CREDITS.md).

**Konsekuensi**:
- Skrip build gagal bila: file di manifest hilang; ada modul `orbitkit/*.py` atau sumber notebook yang tidak masuk komponen mana pun; dependensi tidak dikenal atau melingkar; ada path pribadi (`C:\Users\…`, `/home/<nama>/`, `BigData`); `.ipynb` tidak sinkron dengan `notebooks_src/`; atau sebuah komponen (beserta closure-nya) mengimpor modul `orbitkit` yang tidak ikut terunduh (dicek statis dengan `ast`, termasuk sel kode notebook). `--check` memvalidasi tanpa menulis.
- Output deterministik (urutan tetap, timestamp ZIP tetap 2026-01-01, LF), jadi build ulang tanpa perubahan tidak mengubah git. `tests/test_starter_kit_build.py` gagal bila `web/starter-kit/` basi: setiap perubahan di `starter_kit/` harus diikuti `python scripts/build_starter_kit.py`.
- `.gitignore` mengecualikan `web/starter-kit/**` (hasil build di-commit seperti `web/models/`) dan `starter_kit/notebooks/*.ipynb`; `orbitkit.toml`, `cache/`, `results/` di dalam kit diabaikan. `.dockerignore` mengecualikan `web/starter-kit/*.zip` dari aturan `*.zip` supaya ZIP penuh ikut ke image.
- Teks kit dan halaman berbahasa Inggris saja; toggle ID di halaman hanya menerjemahkan navbar dan footer.
- Tes kit sendiri (`starter_kit/tests/`, butuh numpy, h5py, torch, dll.) dijalankan dari folder kit dengan venv terpisah, bukan venv DataLab: `cd starter_kit && python -m pytest tests` (set `ORBITKIT_E2E=1` untuk juga mengeksekusi semua notebook).

---

## D35: Tiga Kegagalan Diam: Mask Daratan Kosong, ZIP Sementara di C:, Fusi Tanpa Sentinel-1

**Modul**: [etl/land_mask.py](../etl/land_mask.py), [etl/reference_layers.py](../etl/reference_layers.py), [api/routes/datasets.py](../api/routes/datasets.py), [etl/folder_manager.py](../etl/folder_manager.py), [api/main.py](../api/main.py), [etl/database_client.py](../etl/database_client.py), [api/schemas.py](../api/schemas.py), [web/app.js](../web/app.js) + [web/app.html](../web/app.html).

**Decision**:
- **Mask daratan**: bila tidak ada poligon `reference_land_polygons` yang memotong AOI, `land_distance.tif` tidak ditulis; `_ensure_land` mengembalikan `"skipped: ..."` dan mencatat `logger.warning`. `land_table_has_rows` membedakan tabel kosong/belum ada (pesan menyebut `ogr2ogr -f PGDUMP`, migrasi 023) dari tabel berisi tapi AOI tidak memotong daratan. Kasus kedua juga dilewati, tidak ditulis sebagai laut.
- **ZIP unduhan**: dibangun di `data/_tmp_downloads/` (sejajar `data/datasets/`), bukan di temp sistem. Berkas dihapus bila pembuatan ZIP gagal, dihapus `BackgroundTask` setelah respons terkirim, dan sisa `dl_*.zip` dibersihkan saat startup API.
- **Fusi tanpa S1** (*disupersede D37*: tanpa S1 kini `FULL_COVERAGE` diterima dan menghasilkan stack MODIS+GPM; yang tetap ditolak 422 hanya `CO_OCCURRENCE`/`HYBRID`): `fusion_strategy` wajib hanya bila sumber >1 **dan** ada `sentinel1`. Tanpa S1 strategi harus null; bila dikirim ditolak 422 (`fusion_strategy must be null without sentinel1: ...`). `fusion_output_only` tanpa strategi tetap ditolak (400). Wizard menonaktifkan pilihan fusi dengan keterangan singkat bila S1 tidak dipilih, dan tidak mengirim strategi.

**Why**:
- Tabel kosong menghasilkan `land_distance` "100% laut" tanpa peringatan. Cakupan tabel tidak bisa dibaca balik dengan andal (`ogr2ogr -spat` menyimpan poligon utuh, jadi `ST_Extent` melebihi cakupan sebenarnya), sehingga "AOI tanpa daratan" tidak bisa dipastikan laut lepas. Layer yang tidak ada terlihat jelas; layer yang salah tidak.
- Temp sistem ada di C: yang nyaris penuh, dan ZIP yang gagal tertinggal (dua sisa 2,6 GB dan 1,6 GB ditemukan). Folder sementara sengaja di luar `data/datasets/` supaya tidak terbaca sebagai dataset oleh `storage` atau `reuse_granule`.
- Fusi berjangkar S1 (`_run_aux_only`: fusi tanpa S1 belum diimplementasikan). Dataset MODIS+GPM diterima dengan strategi lalu selesai tanpa satu pun file fusion.

**Konsekuensi**:
- Dataset AOI laut lepas tidak punya `land_distance.tif`. Status `skipped` menjelaskan alasannya.
- Pembersihan startup aman walau ada unduhan berjalan: di Windows berkas terbuka gagal dihapus (diabaikan), di Linux unlink tidak memutus pembaca.
- Dataset MODIS+GPM lama yang terlanjur menyimpan `fusion_strategy` tidak diubah. Validasi untuk dataset dengan S1 tidak berubah.
- DOCS/INTERFACE.md kini menulis 422 (bukan 400) untuk error validasi body Create Dataset, sesuai handler `RequestValidationError` di `api/main.py`.

## D36: Kandidat Merge per Grid, Grid Sejajar dari Wizard, Cancel di Dalam Unduhan Granule

**Modul**: [etl/dataset_merge.py](../etl/dataset_merge.py), [api/routes/merge.py](../api/routes/merge.py), [etl/module9_fusion.py](../etl/module9_fusion.py) (`aligned_fusion_grid`), [etl/dataset_manager.py](../etl/dataset_manager.py), [api/schemas.py](../api/schemas.py), [etl/download_guard.py](../etl/download_guard.py), [etl/module7_modis_download.py](../etl/module7_modis_download.py), [etl/module8_gpm_download.py](../etl/module8_gpm_download.py), [etl/module5_orchestrator.py](../etl/module5_orchestrator.py), [etl/pipeline_logger.py](../etl/pipeline_logger.py), [web/app.js](../web/app.js) + [web/app.html](../web/app.html) + [web/style.css](../web/style.css).

**Decision**:
- **Kandidat merge**: `find_candidates` mengelompokkan per (tanggal, `processing_level`), lalu per grid yang cocok (crs, ukuran piksel, fase origin), strategi fusi, dan himpunan lapisan; satu stack per dataset, PROCESSED didahulukan (`one_per_dataset`, dipakai juga `POST /api/merge/run`). Kelompok ≥2 dataset menjadi kandidat yang bisa digabung. Stack tanpa pasangan pada tanggal yang juga dimiliki dataset lain dikembalikan sebagai kandidat terhalang dengan `blocked_reason`. Panel Merge menampilkan kandidat terhalang (redup, alasan, tanpa tombol) di bawah yang bisa digabung.
- **Grid sejajar dari wizard**: `CreateDatasetRequest.align_grid_with_dataset_id` (opsional; 422 tanpa `fusion_strategy`). `DatasetManager` memeriksa acuan ada, `COMPLETED`, dan punya `fusion_grid` (400 bila tidak), lalu menulis `fusion_grid` dataset baru saat dibuat: kisi acuan (crs, ukuran piksel, fase) yang diperluas per piksel utuh sampai mencakup AOI baru, bukan grid acuan apa adanya. Listing membawa `has_fusion_grid` dan `grid_aligned_with`.
- **Cancel di dalam unduhan**: event cancel job dipasang per thread (`dg.set_cancel_event`). `_download_with_retry` M7/M8 memeriksanya sebelum tiap attempt dan per chunk; jeda retry memakai event thread. `DownloadCancelled` kini turunan `BaseException`. Orkestrator menangkapnya di `_ingest_aux_days`, `_pipeline_worker` (menguras antrean unduhan sampai sentinel), `_download_one`, dan `run_dataset_job`.

**Why**:
- Pengelompokan lama per tanggal saja memasukkan stack RAW dan PROCESSED dataset 2 (AOI penuh, HYBRID) ke kelompok yang sama dengan strip dataset 5 dan 6 (CO_OCCURRENCE). Lapisannya berbeda, jadi seluruh kelompok terhalang, dan UI yang menyaring kandidat terhalang menyembunyikan panel sepenuhnya.
- Grid acuan apa adanya akan memotong AOI baru ke kotak dataset acuan, karena grid yang dipaku menentukan ekstensi stack (`_dataset_fusion_grid`). Yang dibutuhkan merge hanya selisih origin kelipatan bulat piksel (`GridSignature.compatible_with`). Sebelumnya `fusion_grid` strip harus diisi manual di database.
- Lapisan `except Exception` per tile, band, dan sumber di M7/M8/M9 menelan pembatalan sebagai kegagalan granule, sehingga cancel baru terbaca orkestrator per hari (~10 menit). Pola yang sama dengan `asyncio.CancelledError`: pembatalan bukan kegagalan.

**Konsekuensi**:
- Dua kelompok yang sama-sama bisa digabung pada tanggal yang sama tetap berbagi satu berkas `data/merged/merged_{date}.h5`; menggabung yang kedua butuh `overwrite`. Belum ada nama keluaran per kelompok.
- Grid sejajar hanya untuk acuan EPSG:4326 tanpa rotasi (semua grid yang dipaku module9 memenuhi ini). Resolusi S1 dataset baru di-resample tipis ke kisi acuan, sama seperti grid konstanta AOI.
- Hari aux yang dibatalkan di tengah tidak dihitung ok/gagal dan tidak ditandai selesai, jadi resume mengulanginya. Berkas `.part` dihapus. `plog.stage` menghentikan sampler tanpa mencatat FAILED.
- Kode baru yang menangkap `BaseException` atau memakai `except:` kosong di jalur unduhan akan menelan cancel lagi.

## D37: Fusi Tanpa Sentinel-1 (MODIS+GPM, FULL_COVERAGE, Grid MODIS 500 m)

**Modul**: [etl/database_client.py](../etl/database_client.py) (`_validate_fusion_strategy`), [api/schemas.py](../api/schemas.py), [etl/fusion_strategies.py](../etl/fusion_strategies.py) (`strategies_without_s1`, `grid_family`), [etl/module9_fusion.py](../etl/module9_fusion.py) (`_modis_grid`, `_dataset_fusion_grid`, `create_fusion_stack`), [etl/module5_orchestrator.py](../etl/module5_orchestrator.py) (`_run_aux_only`), [etl/module10_generate_preview.py](../etl/module10_generate_preview.py), [etl/dataset_manager.py](../etl/dataset_manager.py), [etl/dataset_merge.py](../etl/dataset_merge.py), [web/app.js](../web/app.js) + [web/app.html](../web/app.html) + [web/style.css](../web/style.css). Menggantikan butir "Fusi tanpa S1" di D35.

**Decision**:
- **Validasi**: tanpa `sentinel1` dan sumber >1, `fusion_strategy` boleh null (tanpa fusi, seperti sebelumnya) atau `FULL_COVERAGE`. `CO_OCCURRENCE`/`HYBRID` ditolak 422: `without sentinel1 only fusion_strategy FULL_COVERAGE (or null) is allowed: ...`.
- **Hasil**: satu HDF5 per hari (`fusion_{date}_fullcoverage_{level}.h5`) berisi group `modis/` dan `gpm/` saja, tanpa group `sentinel1/`. Atribut root `sources = [MODIS, GPM]`, `grid_family = "modis"`, tanpa `s1_offset_days`. Baris `data_products` menempel ke scene placeholder FUSION per tanggal, dan induk lineage-nya produk MODIS/GPM yang dibaca.
- **Grid**: kisi MODIS 500 m (`MODIS_GRID_RES_DEG` = 1/240°) di atas AOI, origin dibulatkan ke kelipatan 1/240°, dipaku di `datasets.fusion_grid` dengan `origin = family = "modis"`. FLOOD 250 m turun dengan nearest, NDVI/NDWI bilinear, GPM 0,1° naik dengan nearest. Aturan resampling per lapisan sama dengan di grid S1.
- **Orkestrasi**: `_run_aux_only` mengunduh dan memproses aux semua hari lebih dulu, lalu per hari menjalankan PREVIEW (grid preview bersama dari raster MODIS) dan FUSION. Job FAILED bila fusi diminta tapi tidak ada satu stack pun yang ditulis. Dataset MODIS+GPM lama yang menyimpan `CO_OCCURRENCE`/`HYBRID` melewati FUSION dengan peringatan.
- **Keluarga grid**: `fusion_grid.family` bernilai `"s1"` atau `"modis"`. Grid lama tanpa kunci ini dihitung `"s1"`. `align_grid_with_dataset_id` hanya diterima antar keluarga yang sama (400 bila berbeda). Listing membawa `fusion_grid_family`. Merge memisahkan kelompok per keluarga dan menolak campuran dengan alasan "Stacks with and without Sentinel-1 cannot be merged".
- **Wizard**: tanpa S1, CO-OCCURRENCE dan HYBRID dinonaktifkan, muncul pilihan NO FUSION, dan salah satunya wajib dipilih. Catatan `#fusionNeedsS1` menjelaskan grid MODIS 500 m. Toleransi S1 disembunyikan. Daftar acuan grid disaring per keluarga.

**Why**:
- D35 menolak strategi tanpa S1 karena jalurnya belum ada. Deret harian MODIS+GPM tetap berguna sebagai stack yang bisa ditumpuk, misalnya sebagai baseline tanpa SAR atau untuk AOI dan periode yang tidak punya scene S1.
- Hanya FULL_COVERAGE yang punya tanggal fusi tanpa S1. Dua strategi lain merakit per tanggal scene, jadi tanpa S1 rencananya kosong dan dataset akan selesai tanpa satu berkas pun, kegagalan diam yang sama dengan sebelum D35.
- Grid 1/240° adalah sel sinusoidal MODIS 500 m di ekuator dan tepat 2×2 sel MCDWD 250 m. Kisi ini tidak memperhalus data ke resolusi yang tidak dimiliki sensor mana pun. Origin yang dibulatkan membuat dua dataset MODIS+GPM di AOI berbeda selalu sefase, sehingga bisa di-merge tanpa opsi align.
- Kisi S1 (~10 m) dan kisi MODIS tidak pernah sefase. Menyejajarkan dataset tanpa S1 ke kisi S1 berarti meng-upsample MODIS sekitar 50× tanpa manfaat, dan arah sebaliknya merusak resolusi S1.

**Konsekuensi**:
- ~~Seperti dataset ber-S1, tier FUSED hanya masuk `required_tiers` bila ada sumber PROCESSED. Dataset MODIS+GPM yang semuanya RAW (mis. dataset 7) tidak berfusi walau memilih FULL_COVERAGE.~~ Di-supersede [D38](#d38-dataset-raw-only-tetap-berfusi-stack-level-raw): dataset RAW-only berstrategi kini berfusi menjadi stack level RAW.
- `fusion_products.s1_scene_id` dan `source_scenes.s1_scene_id` di sidecar menunjuk scene placeholder FUSION, bukan scene S1, sama seperti hari tanpa S1 pada FULL_COVERAGE ber-S1.
- PREVIEW tanpa S1 hanya dirender di jalur fusi. Dataset MODIS+GPM tanpa strategi tetap tanpa preview, seperti sebelumnya.
- Stack MODIS+GPM dan stack ber-S1 tidak bisa di-merge satu sama lain. Hasil merge membawa `grid_family`.

## D38: Dataset RAW-only Tetap Berfusi (Stack Level RAW)

**Modul**: [etl/database_client.py](../etl/database_client.py) (`derive_required_tiers`), [etl/dataset_manager.py](../etl/dataset_manager.py) (`required_tiers_for_run`, komentar `STAGE_TIER_INDEX`), [etl/module5_orchestrator.py](../etl/module5_orchestrator.py) (`_run_dataset_job`), [etl/refusion.py](../etl/refusion.py), [etl/dataset_merge.py](../etl/dataset_merge.py) (`merge_stacks`), [web/app.js](../web/app.js) (`renderPreviewEmpty`). Menggantikan konsekuensi pertama D37 ("FUSED hanya masuk `required_tiers` bila ada sumber PROCESSED") dan aturan yang sama untuk dataset ber-S1 di docstring lama `derive_required_tiers`.

**Decision**:
- `derive_required_tiers(configs, with_fusion=True)` menambah FUSED apa pun level sumbernya. Dataset yang semua sumbernya RAW dengan strategi fusi mendapat `required_tiers = [RAW, ALIGNED, FUSED]` dan menulis satu stack level RAW per tanggal (`fusion_{date}_{strategi}_raw.h5`) dari artefak ALIGNED, sama dengan stack RAW pada dataset RAW+PROCESSED.
- Berlaku dengan S1 (S1+MODIS+GPM RAW, ketiga strategi) dan tanpa S1 (MODIS+GPM RAW, hanya FULL_COVERAGE). Kombinasi yang tidak bisa dirakit builder tetap ditolak 422 di semua level: `CO_OCCURRENCE`/`HYBRID` tanpa `sentinel1` (pesan D37). Kombinasi lain sudah didukung `create_fusion_stack` lewat `ProcessingPlan.output_levels() == ("RAW",)`.
- Tahap tetap dipangkas per sumber. FUSED (rank 4) membuat `compute_skip_stages` tidak melewati apa pun secara global, tetapi LEE_FILTER/QUALITY_ANALYTICS/GOLD_EXPORT S1 tetap dilewati lewat `SourcePlan.s1_skip_stages()`, dan MODIS/GPM hanya membangun `targets()` level RAW (ALIGNED). `compute_tiers_to_delete` menyimpan rank 0, 1, dan 4, jadi berkas RAW/ALIGNED yang diminta tidak terhapus.
- PREVIEW ikut jalan pada level RAW (dari ALIGNED), tetap tunduk pada `generate_preview`/`preview_options`. Dataset RAW-only tanpa strategi tetap tanpa preview.
- Dataset RAW-only yang dibuat sebelum D38 (mis. dataset 7) menyimpan `required_tiers` tanpa FUSED. Kolomnya tidak ditulis ulang. `required_tiers_for_run()` menambah FUSED di memori run (orchestrator dan `etl/refusion.py`) bila semua sumber RAW dan dataset layak fusi. Dataset dengan sumber PROCESSED tidak disentuh (Daerah Live sengaja menyimpan `["COG"]`).
- Merge: kandidat sudah dikelompokkan per (tanggal, level). Berkas gabungan kini membawa `processing_level` dari stack masukannya (RAW untuk dua dataset RAW-only), bukan selalu PROCESSED.
- Wizard tidak menyembunyikan fusi untuk pilihan RAW-only. Hanya pesan galeri preview kosong yang disesuaikan: preview juga dirender bersama stack fusi.

**Why**:
- Aturan lama beralasan bahwa fusi menyusun stack dari COG. Sejak stack RAW ada (`SourcePlan.tier_for_run` membaca ALIGNED untuk level RAW, D37 e2e menulis `fusion_*_fullcoverage_raw.h5` dari MODIS+GPM RAW), alasan itu tidak berlaku. Akibatnya kegagalan diam: dataset diterima dengan strategi, kartunya menampilkan strategi itu, tetapi job selesai tanpa satu stack pun.
- Menolak strategi untuk RAW-only (alternatif) akan memaksa pengguna memproses PROCESSED hanya untuk mendapat stack, padahal stack RAW justru yang dipakai untuk studi tanpa Lee filter/turunan.

**Konsekuensi**:
- Dataset RAW-only berstrategi kini menghasilkan HDF5 dan PNG preview level RAW, jadi ukurannya bertambah sebesar itu. `fusion_output_only` berlaku seperti biasa (menghapus laci RAW per-satelit setelah stack ditulis).
- Dataset RAW-only lama yang di-retry/resume ikut berfusi tanpa perubahan di database. `datasets.required_tiers` lama tetap tanpa FUSED, jadi kartu/laporan yang membaca kolom itu tidak berubah sampai datasetnya dibuat ulang.

## D39: ZIP Unduhan Tanpa Cache Granule, masks/ untuk Semua Dataset

**Modul**: [etl/folder_manager.py](../etl/folder_manager.py) (`is_internal_path`, `deliverable_files`), [api/routes/datasets.py](../api/routes/datasets.py) (`download_dataset`), [etl/module5_orchestrator.py](../etl/module5_orchestrator.py) (`_dir_size_bytes`, `_pin_reference_grid`, `_ensure_reference_layers`, `_run_aux_only`, `_run_dataset_job`).

**Decision**:
- Semua varian ZIP `GET /api/datasets/{id}/download` (penuh, per tier, per source) membuang `_granule_cache/`, `_work/`, folder `_tmp*`, dan berkas `.part`. Ukuran dataset (`datasets.total_size_bytes`, dihitung `_dir_size_bytes`) juga tidak menghitungnya. Ringkasan storage tetap menghitung cache karena isinya pemakaian disk.
- Di akhir setiap job (jalur tanpa S1 dan jalur S1), orchestrator memanggil `_ensure_reference_layers(jc, pin_grid=True)`. Bila fusion belum memaku `fusion_grid`, grid yang sama dengan pilihan fusion dipaku lebih dulu: tanpa S1 kisi MODIS 500 m, dengan S1 grid AOI pada resolusi raster S1 (tidak dipaku bila belum ada raster S1).
- Dataset 7 yang sudah ada mendapat `masks/` sekali lewat `_ensure_land`/`_ensure_occurrence` di kisi MODIS 500 m. Hanya berkas `masks/` yang ditambah; `fusion_grid`-nya di DB tidak diubah.

**Why**:
- Uji pengguna: ZIP dataset 7 berukuran 6 GB padahal hasilnya sekitar 2 MB, dan 2,16 GB dari 2,35 GB data dataset 2 adalah cache. Cache granule hanya input untuk mosaik/crop, bukan hasil dataset.
- `ensure_reference_layers` butuh grid terpaku dan hanya dipanggil sesudah fusion. Dataset RAW-only/tanpa fusi (dataset 7) tidak pernah memaku grid, jadi `masks/` tidak pernah dibangun, sementara dataset 2 yang berfusi memilikinya.

**Konsekuensi**:
- ZIP dataset 7 turun dari sekitar 6 GB menjadi 0,2 MB, dan dataset 2 dari 2,35 GB menjadi 157 MB. Kartu dataset menampilkan ukuran hasil, bukan ukuran disk.
- `?tier=raw` pada dataset MODIS/GPM yang tier RAW-nya hanya berisi cache kini mengembalikan 404.
- Dataset tanpa fusi kini punya `fusion_grid` terpaku sesudah job pertamanya. Bila nanti difusikan, fusion memakai grid itu, yang sama dengan grid yang akan dipilihnya sendiri.
