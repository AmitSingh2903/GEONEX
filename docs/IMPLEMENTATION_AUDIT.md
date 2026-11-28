# Sprint 6 implementation audit

## Scope and evidence

The audit reviewed the Python modules, benchmark and source manifests, persisted smoke outputs, SQLite experiment records, REST endpoints, frontend integration and expanded tests. The held-out benchmark has not been run or altered. This is an engineering and methods review, not a literature review; no scientific novelty claim is made.

## Architecture

The project separates pinned Natural Earth acquisition and processing (`src/acquisition.py`, `src/preprocessing.py`, `src/data_loader.py`), spatial calculations (`src/spatial_engine.py`), retrieval and operation execution (`src/grounding.py`), LM Studio transport (`src/llm_client.py`), inference (`src/inference.py`), experiment state (`src/experiments.py`), scoring (`src/evaluator.py`, `src/evaluation.py`), aggregate reporting (`src/analytics.py`), FastAPI (`src/api.py`) and the Next.js interface (`frontend/`).

SQLite is the experiment state authority; JSONL is the observation export. A cross-process file lock serializes model requests and experiment jobs. This is a lightweight local-research design, not a multi-user production service.

## Confirmed strengths

- Natural Earth ZIPs and processed GeoPackages have pinned SHA-256 digests, receipts, CRS checks, row accounting and geometry validation.
- The benchmark has 200 items in nine categories, 45 development and 155 held-out records, separate model-facing prompts and recorded source/calculation metadata.
- WGS84 computations use `pyproj.Geod`; spatial containment accounts for antimeridian representations and polygon holes.
- Spatial plans use strict Pydantic validation, geographic arguments are checked against the user text, and model answers cannot replace a verified canonical answer.
- Inference captures raw provider content, token usage, tool traces, source metadata, map features and per-call latency.
- Experiment observations are checkpointed in SQLite and exported atomically. Resume checks the stored protocol against current inputs and settings.

## Confirmed issues and changes in this sprint

1. **Shared normalization changed benchmark reconstruction.** Accent-folding in the global `normalized()` function caused the fixed-seed benchmark reconstruction test to fail. The function was restored to its original NFC/case-fold/whitespace behavior; the benchmark reconstruction test passes. Accent/spelling repair is now narrowly constrained to lexical city names found in the user's question.
2. **Spatial planner conflated a city qualifier with a second city and sometimes invented a country qualifier.** A country locator that appears in the question is retained as a qualifier; a guessed country/admin1 absent from the question is removed. This fixes the demonstrated “Lahti in Czechia” plan shape without exposing benchmark labels.
3. **Successful tool outputs did not preserve the exact request messages.** Each new inference call record now includes system and user messages, including context records, planner input and final formulation input. Failures retain the messages when an inference exception is returned.
4. **Context-grounded wording differed unnecessarily from baseline.** The extra instruction sentence was removed; both use the same answer prompt and response schema. Retrieved records remain the intentional treatment difference.
5. **No fixed pilot cohort was supported.** A seeded two-per-category development selector and an isolated pilot command were added. It does not read held-out rows to select prompts.
6. **No tool-only comparator existed.** A rule-based, no-LLM tool-only control was added. It is reported separately from the three primary model configurations.
7. **Experiment manifests lacked reproducibility fields and were mutable/implicit.** New runs receive a planned manifest, an execution manifest with resolved model and start time, and an append-only per-attempt completion record. Manifests include dataset/benchmark/config hashes, source-code fingerprint, Python/package/platform/CPU information, settings, prompt hash, selected IDs, seed and model metadata fields. Quantization, context length and GPU are explicitly unknown when the local endpoint does not expose them.
8. **A nonempty “no” answer with status `clarification` was incorrectly discarded as an abstention.** The evaluator now scores the content separately from status. It can count the answer correct and still report the inappropriate clarification status.
9. **Metric aggregates had implicit denominators and a nonstandard P95 index.** Analytics now emit numerator, denominator and Wilson interval for binary metrics; include paired bootstrap/McNemar comparisons, subgroup summaries, token totals, numerical errors and threshold sensitivity; and use nearest-rank P95.
10. **Geo endpoints could return Shapely geometry objects rather than JSON-compatible output.** City/country endpoints now return paginated GeoJSON features and properties. Pagination is validated.
11. **Held-out references were returned by the benchmark API and frontend.** References are now opt-in for development only; the held-out and combined views omit references.
12. **Frontend displayed hard-coded coverage figures and a blank map.** Overview counts now come from the API, the map renders clustered GeoJSON points from the city endpoint, benchmark search/category/difficulty/split filters and pagination are present, results distinguish model output/retrieved records/tool results/benchmark scoring, experiment jobs poll for progress, and offline/error/empty states are explicit.

## Remaining confirmed weaknesses

- The evaluation categories are still partly heuristic text scoring. Ambiguity and false-premise scoring need a blinded human audit of uncertain cases.
- Unsupported factual assertions are not reliably identifiable from free text automatically. The machine metric remains `null`/zero-denominator rather than mislabeling every error; manual annotation is required.
- `tool_argument_correct` currently uses resolved entity evidence and does not fully score every argument field independently. This is a limitation to report and tighten before held-out evaluation.
- Tool execution errors, unsupported operations, invalid plan schema, and argument mismatches are not yet a complete mutually exclusive failure taxonomy.
- The deterministic tool-only router is a conservative prototype for supported question forms, not a general natural-language parser. Its unanswered/unsupported cases must be counted.
- Context retrieval is lexical, unranked, and capped at 32 city records and 10 country records. A long prompt may be truncated by a model context window not reported by LM Studio.
- The API has no authentication or request quota. Startup binds to loopback and CORS is restricted to local development origins; do not expose it on an untrusted network.
- The map displays the first 1,000 city features, not all 7,342, and country geometry layers are not yet interactively rendered.
- Model quantization, effective context size, GPU details and deterministic seed behavior cannot be asserted from the LM Studio model-list response.
- In the v4 development pilot, context-grounded explanatory distance prose did not match the evaluator's numerical parser; its distance-error denominator is zero. This is unavailable numerical evidence, not zero error. Improve and validate parsing before comparing that metric.
- The v4 qualitative challenge suite had malformed planner outputs for a misspelled place and a false-country claim. V5 repairs the `verify_country` extra-country-as-place schema case and provides explicit spelling/clarification guidance while preserving `malformed_response` and the raw trace. The new behavior is kept in a distinct run and must not rewrite v4 observations.
- V4's deterministic tool-only control and spatial-grounded system both scored 18/18 on the selected 18-question development cohort. That coincidence limits claims about LLM contribution on this cohort; it is not evidence about broader natural-language coverage.

## Scientific-validity threats

The benchmark is synthetic/template-generated, based on a single Natural Earth reference family, inland-screened, and uses estimated difficulty. It represents a single model in the current pilot. Model pretraining may include these common places and facts. Reference answers and spatial operations share the same source data, so agreement is not independent validation. Three configurations have unequal inference-call counts and token costs. One local model and one deterministic temperature setting do not support broad claims.

See [research protocol](../reports/RESEARCH_PROTOCOL.md), [experimental design](../reports/EXPERIMENTAL_DESIGN.md) and [threats to validity](../reports/THREAT_TO_VALIDITY.md).
