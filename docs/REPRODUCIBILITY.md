# Reproducibility

## Environment

The current environment is Windows, Python 3.10.11, with the pinned dependencies in `requirements.txt`. LM Studio must expose an OpenAI-compatible endpoint at `http://localhost:1234/v1` and serve `phi-4-mini-instruct`. Use a single inference process; the file lock serializes requests across local CLI/API processes.

```powershell
.\.venv\Scripts\python.exe -m src.runner check
.\.venv\Scripts\python.exe -m pytest -q
```

## Controlled development pilot

The pilot cohort is selected only from `development.jsonl`: a fixed seed (`20261128`) samples two items from each category, then shuffles the selected IDs. `pilot` runs all three primary configurations on those same 18 questions (54 model observations) and then runs an 18-item deterministic tool-only control in a separate job.

```powershell
.\.venv\Scripts\python.exe -m src.runner pilot --model phi-4-mini-instruct --temperature 0 --max-tokens 256 --timeout 120 --output results/sprint6_pilot_v5
```

V4 completed at `results/sprint6_pilot_v4`. The v5 parser-recovery rerun uses `results/sprint6_pilot_v5`. The output directory contains SQLite job state, per-configuration JSONL exports, manifests and completion records. Preserve each version as evidence. Never reuse a path for changed inference code, evaluator or settings; use a new versioned output directory.

## Qualitative challenges

The separate 15-query challenge suite is qualitative and excluded from benchmark accuracy:

```powershell
.\.venv\Scripts\python.exe -m src.runner challenge --model phi-4-mini-instruct --temperature 0 --max-tokens 256 --output results/sprint6_pilot_v5
```

The v4 qualitative run is under `results/sprint6_pilot_v4/challenges/`; v5 challenge results, when run, are written separately under `results/sprint6_pilot_v5/challenges/`. Challenge outputs are not part of benchmark metrics.

## Full experiment lifecycle (not executed in Sprint 6)

Do not run held-out evaluation until the protocol is reviewed and frozen.

```powershell
# Development only
.\.venv\Scripts\python.exe -m src.runner run --split development --configuration all

# After protocol review, freeze the selected configuration
.\.venv\Scripts\python.exe -m src.runner freeze --output results

# Resume an interrupted job using its ID
.\.venv\Scripts\python.exe -m src.runner run --resume <JOB_ID>

# Held-out command intentionally deferred
.\.venv\Scripts\python.exe -m src.runner run --split evaluation --configuration all
```

## Recorded fields and limits

New experiment manifests record unique run ID, requested/resolved model ID, settings, prompt template version/hash, question IDs, benchmark and evaluation hashes, Natural Earth dataset versions/checksums, code fingerprint, Python/package versions, OS/CPU metadata, seed, start timestamp and requested modes. Raw request messages, model text, parsed answers, tool traces, retrieval context, per-call and end-to-end latency, available token counts, error details and retries are stored per observation.

The API does not expose quantization, model context limit, GPU or provider seed behavior in the available model metadata; these fields are recorded as unknown, not inferred. A completion record is separate so the run manifest remains immutable. SQLite `started`/`finished` fields are authoritative for job state.
