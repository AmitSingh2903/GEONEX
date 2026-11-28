# VERITAS architecture

The system separates deterministic geography, inference, experiment persistence, API delivery and presentation.

- `src/data_loader.py` and `src/preprocessing.py`: acquire, validate and publish pinned Natural Earth GeoPackages.
- `src/spatial_engine.py`: WGS84 geodesic calculations and polygon containment.
- `src/grounding.py`: gazetteer lookup, text retrieval and deterministic tool execution.
- `src/llm_client.py`: bounded OpenAI-compatible LM Studio transport.
- `src/inference.py`: baseline, context-grounded and spatial-grounded inference.
- `src/experiments.py`: SQLite jobs, checkpoints, resume and JSONL export.
- `src/evaluator.py` and `src/evaluation.py`: reference scoring and continuous numerical errors.
- `src/api.py`: FastAPI REST API.
- `frontend/`: Next.js, TypeScript and Tailwind research interface.

SQLite is authoritative for jobs and observations. JSONL files are replayable exports. No benchmark category, reference answer or hidden entity identifier is used to route spatial tool selection.
