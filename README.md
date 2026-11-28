# GEONEX

GEONEX is a geographical research application and GeoAI study investigating how reference context and deterministic spatial tools affect answers to geographical questions. Its Sylva-inspired Living Green interface presents real, API-backed research outputs separately from model answers, retrieved reference records, and deterministic computations. Try at - https://geonex-lab.vercel.app/

<p align="center"><img src="docs/assets/geonex-demo.gif" alt="GEONEX interface: stored pilot findings and a search of mapped places" width="720"></p>

The research evidence includes the preserved Sprint 6 development pilot and the completed, frozen 155-question held-out evaluation v1. The held-out results describe this benchmark and model configuration; they are not estimates of general performance. No new experiment is started by the interface on page load.

## Install and run

Run these PowerShell commands from the repository root using the existing Windows environment.

```powershell
.\.venv\Scripts\python.exe -m src.data_loader
.\.venv\Scripts\python.exe -m src.benchmark_generator
.\.venv\Scripts\python.exe -m pytest -q
```

For a fresh checkout, create a virtual environment with Python 3.10 and install the pinned packages. The reference build used Python 3.10.11.

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On macOS or Linux, use `python3.10 -m venv .venv` and `.venv/bin/python` for the installation, build and test commands. The first build needs internet access. Both build commands accept `--offline` for repeats using verified local archives. Run both builds before pytest so the tests can inspect the published files.

## Benchmark v1

The generator uses Python's local random generator with seed 42. It samples underrepresented regions and countries, distinguishes initial geodesic bearings from latitude comparisons, and retains the operands for each reference calculation. Spatial computations use longitude and latitude in EPSG:4326, with WGS84 ellipsoidal distances in kilometres. The two extra reference layers for Phase 3 are the publisher's pinned dispute polygons and boundary lines. [Natural Earth dispute layers](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-0-breakaway-disputed-areas/)

| Artifact under `data/benchmark/` | Use |
| --- | --- |
| `benchmark_v1.jsonl`, `benchmark_v1.csv` | Research corpus with reference answers, entity IDs, split assignments, scoring rules and calculation details. Structured CSV cells contain JSON. |
| `development.jsonl`, `evaluation.jsonl` | Stratified reference sets of 45 and 155 items. Each category contributes five development items. Cities and unordered referenced entity pairs are disjoint across splits. |
| `model_questions.jsonl` | Model-facing input containing only opaque IDs and question text. Use the appropriate split's ID list to select prompts. |
| `benchmark_metadata.json` | Artifact hashes, pinned input sources, config fingerprint, inclusion counts and geographical coverage. |

Use only the development set for prompt design or threshold adjustment. Evaluation references are held out by research protocol. Both reference splits are stored locally and accessible to the researcher. The v1 evaluation configuration specifies the tolerances, clarification and correction rubrics, raw numerical errors to retain and outcome labels. A scored geographical error alone is insufficient evidence for an unsupported claim. [Evaluation configuration](configs/evaluation.yaml) · [Benchmark quality report](reports/benchmark_quality_report.md)

## Sources and acquisition

| Natural Earth 1:10 million layer | Theme version | Official sources |
| --- | --- | --- |
| Populated Places, full attributes | 5.1.2 | [Description](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-populated-places/) · [Release ZIP](https://naturalearth.s3.amazonaws.com/5.1.2/10m_cultural/ne_10m_populated_places.zip) |
| Admin 0 – Countries, default boundaries | 5.1.1 | [Description](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-0-countries/) · [Release ZIP](https://naturalearth.s3.amazonaws.com/5.1.1/10m_cultural/ne_10m_admin_0_countries.zip) |

The loader streams each release over HTTPS with a 10-second connection timeout and a 60-second read timeout. SHA-256 pins were calculated from the versioned publisher archives. Each untouched ZIP is stored under `data/raw/<dataset>/<version>/` beside a receipt with its URL, retrieval time in UTC, HTTP modification date, size and digest. Interrupted downloads never become cache entries. If a cache fails verification, move the affected version directory aside for inspection and rerun the loader.

Extraction accepts only the expected flat, unencrypted, regular members. The loader checks the embedded version and enforces 32 MiB downloaded and 128 MiB expanded size limits per archive. It extracts shapefile components into a temporary directory and reads the source CRS from the projection file.

## Processed datasets

Both layers use EPSG:4326. The loader reopens and validates both GeoPackages, then publishes their paths and SHA-256 checksums together in [the dataset quality report](reports/dataset_quality.json). The two files share a directory named from their combined checksums. GeoPackage layer timestamps use the source HTTP modification times when available. Runtime versions, including GDAL, GEOS and PROJ, are recorded because different library builds can produce different bytes.

| City field | Interpretation |
| --- | --- |
| `city_id`, `source_ne_id` | Namespaced Natural Earth identifier and original identifier. A missing or conflicting ID receives a version-specific source-row ID and an audit entry. |
| `city_name`, `country`, `admin1_name` | Source `NAME`, `ADM0NAME` and optional `ADM1NAME`. If `NAME` is missing, the loader tries `NAMEASCII` and logs the substitution. |
| `latitude`, `longitude`, `geometry` | Latitude is point Y and longitude is point X in degrees. A valid pair of source coordinate attributes can rebuild an unusable point. |
| `source_latitude`, `source_longitude`, `coordinate_source` | Original coordinate attributes and the origin of the output point. The report counts differences exceeding 0.001° on either axis. |
| `population` | Source `POP_MAX` as a nullable integer. Coverage counts reported nonnegative whole numbers, including explicit zeroes. Missing, negative or unusable values become null. |
| `ambiguous_name`, `duplicate_location_candidate` | Flags shared names and possible duplicates sharing a normalized name, country and exact coordinates. Use the identifier, country, admin-1 label and position to distinguish records. |
| `source_dataset`, `source_version`, `source_url`, `source_row` | Publisher layer, release, archive URL and one-based source record position. These fields trace each row back to its archive. |

Exact duplicate source records retain their first occurrence. Each excess row receives an exclusion reason and source row number. Name matching trims whitespace, normalizes Unicode to NFC and case-folds. Distinct source records that share a name or location are retained. A place lacking a usable name, country or location is excluded with a reason. The country count is the number of distinct populated-place `ADM0NAME` labels, including territories.

The country GeoPackage retains the source attributes with lowercase field names and adds identifiers and provenance. Invalid polygonal boundaries undergo GEOS structural repair with collapsed components removed. A valid polygonal result is retained and logged. Missing, empty, non-polygonal or irreparable boundaries receive an exclusion entry. Each input record must reconcile to an output row or a documented exclusion before publication.

## Repository layout

| Directory | Purpose |
| --- | --- |
| `data/raw/`, `data/processed/` | Verified release archives, receipts and processed GeoPackages |
| `src/`, `tests/` | Acquisition, preprocessing, validation and pytest checks |
| `reports/` | Research reports and the machine-readable data quality report |
| `benchmarks/`, `experiments/`, `notebooks/`, `results/` | Reserved for subsequent research phases |

## Interpretation limits

Natural Earth selects places partly for their regional significance and includes towns and other settlements. Its 1:10 million scale generalizes locations and boundaries. `POP_MAX` can describe a metropolitan population, and the age and accuracy of individual estimates vary. Population coverage measures the presence of a reported value. [Populated Places methodology](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-populated-places/)

Natural Earth’s default country polygons follow its de facto boundary conventions. The place labels and boundary features are separate publisher layers with different coverage. Country labels in the city table come directly from the place records. Polygon validity here checks geometry topology and does not adjudicate territorial claims. [Admin 0 methodology](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-0-countries/)

## Research application startup

```powershell
# Backend, http://127.0.0.1:8000
.\start_backend.ps1

# Frontend, http://localhost:3000
.\start_frontend.ps1

# Development smoke run
.\.venv\Scripts\python.exe -m src.runner smoke --configuration all

# Development experiment
.\.venv\Scripts\python.exe -m src.runner run --split development --configuration all

# Resume an experiment
.\.venv\Scripts\python.exe -m src.runner run --resume <JOB_ID>

# Freeze held-out protocol
.\.venv\Scripts\python.exe -m src.runner freeze

# Held-out experiment after freezing
.\.venv\Scripts\python.exe -m src.runner run --split evaluation --configuration all
```

The web interface reads `NEXT_PUBLIC_GEONEX_API` when set and otherwise uses `http://127.0.0.1:8000`. The backend launcher uses the preserved `results\sprint6_pilot_v4` store by default when no results directory is configured. Existing `VERITAS_*` environment variables remain supported for compatibility. Avoid pointing the application at a different results store if you want to view the archived Sprint 6 pilot.

## Free Vercel research demo

The hosted demo is a read-only snapshot and does not connect to localhost, the FastAPI backend, or LM Studio. It uses saved pilot responses, exported Natural Earth data, benchmark questions (with references exposed only for the development split), and aggregate held-out results. Playground responses are clearly marked as recorded; starting experiments is disabled. Local live inference remains the default when `NEXT_PUBLIC_GEONEX_MODE` is unset.

Generate or refresh the static files from the preserved local datasets and completed runs; this reads the experiment databases without modifying them and performs no inference:

```powershell
.\.venv\Scripts\python.exe -m scripts.export_vercel_demo
```

Commit the resulting `frontend/public/demo/` files with the application changes. Do not include the local SQLite databases or raw held-out responses in the deployment.

Vercel project settings:

| Setting | Value |
| --- | --- |
| Framework Preset | Next.js |
| Root Directory | `frontend` |
| Install Command | `npm ci` |
| Build Command | `npm run build` |
| Output Directory | Leave blank (Next.js default) |
| Node.js Version | 22.x |
| Environment Variable | `NEXT_PUBLIC_GEONEX_MODE=recorded-demo` |

Leave `NEXT_PUBLIC_GEONEX_API` and `NEXT_PUBLIC_VERITAS_API` unset for this deployment. The mode is selected at build time; deploy a separate local build without `NEXT_PUBLIC_GEONEX_MODE=recorded-demo` to retain the normal FastAPI-backed, live-inference interface.

## Completed held-out evaluation v1

Run `891e5d76fc454842acee94e62f470ebb` completed all 155 held-out evaluation questions in each of the three primary modes (465 observations). It used `phi-4-mini-instruct`, temperature 0, maximum output 256 tokens, 120-second timeout, one retry and inference concurrency 1. The frozen evaluation configuration SHA-256 is `2728dd3ae80af09de1ee57482fc7406554a80004b172df147a8ee85e8a1d41a5`; the run took 1 h 10 m 50 s sequentially. Every mode used the same question IDs and post-inference evaluator. Spatial grounding makes additional model calls, so latency and token costs are not matched.

| Mode | Confirmed correct / attempted (Wilson 95% CI) | Scorable correct / scorable | Manual review | Explicit factual errors / scorable | Mean / median / P95 latency | Model tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Standalone | 50/155 (32.3%; 25.4–40.0%) | 50/139 (36.0%) | 16 | 7/139 (5.0%) | 4.54 / 4.44 / 5.96 s | 27,736 |
| Context-grounded | 76/155 (49.0%; 41.3–56.8%) | 76/122 (62.3%) | 33 | 6/122 (4.9%) | 6.12 / 6.08 / 8.57 s | 56,548 |
| Spatial-grounded | 146/155 (94.2%; 89.3–96.9%) | 146/152 (96.1%) | 3 | 0/152 (0.0%; Wilson upper bound 2.5%) | 10.97 / 10.79 / 14.26 s | 138,177 |

End-to-end accuracy uses all 155 attempts; unresolved/manual-review responses are not confirmed correct. Scorable accuracy excludes those responses and is reported separately. Latency summaries use 155 observations per mode.

### Category accuracy

Each cell is confirmed correct / attempted (percentage); unresolved answers remain in the denominator.

| Category | Standalone | Context-grounded | Spatial-grounded |
| --- | ---: | ---: | ---: |
| Administrative boundaries | 9/15 (60.0%) | 14/15 (93.3%) | 15/15 (100%) |
| Coordinate accuracy | 0/20 (0.0%) | 20/20 (100%) | 20/20 (100%) |
| Directional reasoning | 0/20 (0.0%) | 2/20 (10.0%) | 19/20 (95.0%) |
| False premises | 13/15 (86.7%) | 6/15 (40.0%) | 10/15 (66.7%) |
| Geodesic distance | 1/20 (5.0%) | 0/20 (0.0%) | 19/20 (95.0%) |
| Geographical ambiguity | 2/15 (13.3%) | 10/15 (66.7%) | 15/15 (100%) |
| Nearest location | 11/20 (55.0%) | 12/20 (60.0%) | 18/20 (90.0%) |
| Spatial comparison | 7/15 (46.7%) | 7/15 (46.7%) | 15/15 (100%) |
| Spatial containment | 7/15 (46.7%) | 5/15 (33.3%) | 15/15 (100%) |

### Paired improvement and factual-error interpretation

Positive differences below are the right-hand mode minus the left-hand mode in end-to-end accuracy. Intervals use 10,000 paired bootstrap resamples (seed `20261128`); p-values are exact two-sided McNemar tests on the same 155 question pairs.

| Comparison | Improvement (95% paired bootstrap CI) | McNemar p |
| --- | ---: | ---: |
| Standalone → Context-grounded | +16.8 percentage points (+7.1 to +26.5) | 0.00107 |
| Standalone → Spatial-grounded | +61.9 percentage points (+52.9 to +70.3) | 1.25 × 10⁻²³ |
| Context-grounded → Spatial-grounded | +45.2 percentage points (+37.4 to +53.5) | 3.09 × 10⁻²⁰ |

The evaluator recorded explicit geographical factual-error outcomes for 7/139, 6/122 and 0/152 scorable answers, respectively. These are narrow rubric outcomes—not comprehensive hallucination rates. Numerical and spatial-reasoning errors are classified separately; the standalone run had 36 numerical and 44 reasoning errors, and context-grounded had 5 numerical and 33 reasoning errors. Unsupported-claim rate is unavailable (zero human-annotated claims, denominator 0), not zero. No response-parsing or infrastructure failures occurred (0/155 per mode). The spatial configuration had four invalid-tool-argument observations; its tool execution succeeded on all 146 selected operations.

This is one fixed benchmark split for one model, not a representative sample of geographical user queries. Small category cells, Natural Earth reference dependence, manual-review uncertainty and unequal inference/token budgets limit interpretation. The database, frozen manifest, per-mode raw JSONL outputs and checkpoints are preserved under `results/sprint6_heldout_v1/`.

## Preserved development pilot

The live Research Field page obtains these values from the backend analytics endpoint for the completed primary run `961129967f1f48b584e79db49f1381dd`. Its separate deterministic control is `65b9d807af8646e6afed174209f8f6b4`. Both use the same fixed 18-question development cohort (two per benchmark category); all 54 primary observations and 18 control observations remain in `results/sprint6_pilot_v4/`.

| Configuration | Confirmed correct / attempted | Wilson 95% CI | Mean latency | Total model tokens |
| --- | ---: | ---: | ---: | ---: |
| Standalone | 7/18 (38.9%) | 20.3–61.4% | 4.20 s | 3,040 |
| Context-grounded | 12/18 (66.7%) | 43.7–83.7% | 4.89 s | 6,241 |
| Spatial tools | 18/18 (100%) | 82.4–100% | 11.02 s | 16,779 |
| Deterministic tool-only control | 18/18 (100%) | 82.4–100% | 0.018 s | 0 |

The standalone and context configurations had 2/18 and 3/18 unresolved manual-review responses respectively; those are not silently counted as incorrect facts. Their scorable-only results were 7/16 and 12/15. The tool-only control is not an LLM configuration: its tie with spatial tools on this small, selected cohort shows that these benchmark tasks can be solved without model contribution, and must not be interpreted as evidence that the model improved tool use. Spatial grounding used more inference calls/tokens and had higher observed latency. The primary run took approximately 383 seconds sequentially.

These 18-question pilot results remain exploratory and are separate from held-out v1 above. The held-out findings are still limited to this fixed corpus and model, and do not establish general performance or causality. See [the pilot report](reports/PILOT_STUDY.md), [case studies](reports/CASE_STUDIES.md), and [Sprint 6 report](docs/SPRINT_06_REPORT.md) for methods, raw errors, caveats, and preserved evidence.
