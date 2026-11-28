# Frontend API contract

The frontend uses the backend at `NEXT_PUBLIC_VERITAS_API`, defaulting to `http://127.0.0.1:8000`.

- `GET /api/health`
- `GET /api/models`
- `GET /api/datasets/summary`
- `GET /api/geo/cities`
- `GET /api/geo/countries`
- `GET /api/geo/search?q=...`
- `GET /api/benchmark`
- `GET /api/benchmark/categories`
- `POST /api/playground/compare`
- `POST /api/playground/baseline`
- `POST /api/playground/context`
- `POST /api/playground/grounded`
- `GET /api/experiments`
- `POST /api/experiments/run`
- `GET /api/experiments/{id}`
- `GET /api/experiments/{id}/results`
- `GET /api/analytics/summary`
- `GET /api/analytics/categories`
- `GET /api/analytics/errors`
- `GET /api/analytics/latency`
