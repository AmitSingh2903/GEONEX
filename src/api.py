"""Lightweight FastAPI backend for the GEONEX research interface."""

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Literal
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from shapely.geometry import mapping

from .experiments import Store, read_lines
from .grounding import reference_data
from .inference import infer
from .llm_client import LMClient, Settings
from .analytics import publish
from .data_loader import ROOT

@asynccontextmanager
async def lifespan(_app):
    store.recover()
    _app.state.recovered_jobs_on_startup = True
    yield


app = FastAPI(title="GEONEX GeoAI Research API", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware,
                   allow_origins=os.getenv("VERITAS_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(","),
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
store = Store()
heldout_root = Path(os.getenv("GEONEX_HELDOUT_RESULTS", str(ROOT / "results" / "sprint6_heldout_v1")))
heldout_store = Store(heldout_root)
job_lock = Lock()


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=4000)


class ExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    configurations: list[Literal["baseline", "context_grounded", "spatial_grounded", "tool_only"]] = Field(
        default_factory=lambda: ["baseline"], min_length=1, max_length=4)
    split: Literal["development", "evaluation"] = "development"
    limit: int | None = Field(default=None, ge=1, le=200)


@app.get("/api/health")
def health():
    try:
        LMClient().models()
        lm = {"status": "available"}
    except Exception as exc:
        lm = {"status": "unavailable", "detail": str(exc)}
    return {"status": "ok", "lm_studio": lm}


@app.get("/api/models")
def models():
    try:
        client = LMClient()
        return {"models": client.models(), "selected": client.discover()}
    except Exception as exc:
        raise HTTPException(503, str(exc))


@app.get("/api/datasets/summary")
def dataset_summary():
    quality = json.loads((ROOT / "reports/dataset_quality.json").read_text(encoding="utf-8"))
    return quality


@app.get("/api/benchmark/summary")
def benchmark_summary():
    meta = json.loads((ROOT / "data/benchmark/benchmark_metadata.json").read_text(encoding="utf-8"))
    return {"total": meta["total"], "split_counts": meta["split_counts"],
            "category_counts": meta["category_counts"], "difficulty_counts": meta["difficulty_counts"],
            "unique_cities": meta["unique_cities"], "countries": len(meta["countries"]),
            "continents": meta["continents"], "benchmark_sha256": meta["file_sha256"]["benchmark_v1.jsonl"]}


@app.get("/api/geo/cities")
def cities(limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0), country: str = ""):
    gaz = reference_data().gaz
    frame = gaz.cities
    if country:
        frame = frame[frame["country"].str.casefold() == country.casefold()]
    total = len(frame)
    page = frame.iloc[offset:offset + limit]
    features = []
    for row in page.itertuples():
        features.append({"type": "Feature", "id": row.city_id,
                         "geometry": mapping(row.geometry),
                         "properties": {"city_name": row.city_name, "country": row.country,
                                        "admin1_name": row.admin1_name, "latitude": row.latitude,
                                        "longitude": row.longitude,
                                        "population": int(row.population) if not pd.isna(row.population) else None}})
    return {"items": features, "geojson": {"type": "FeatureCollection", "features": features},
            "total": total, "offset": offset, "limit": limit}


@app.get("/api/geo/countries")
def countries(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    gaz = reference_data().gaz
    total = len(gaz.countries)
    frame = gaz.countries.iloc[offset:offset + limit]
    features = [{"type": "Feature", "id": row.country_id, "geometry": mapping(row.geometry),
                 "properties": {"country": row.admin, "continent": row.continent}}
                for row in frame.itertuples()]
    return {"items": features, "geojson": {"type": "FeatureCollection", "features": features},
            "total": total, "offset": offset, "limit": limit}


@app.get("/api/geo/country-boundaries")
def country_boundaries():
    gaz = reference_data().gaz
    features = []
    for row in gaz.countries.itertuples():
        geometry = row.geometry.simplify(0.02, preserve_topology=True)
        if not geometry.is_empty:
            features.append({"type": "Feature", "id": row.country_id, "geometry": mapping(geometry),
                             "properties": {"country": row.admin}})
    return {"type": "FeatureCollection", "features": features}


@app.get("/api/geo/country-names")
def country_names():
    gaz = reference_data().gaz
    names = sorted({str(name) for name in gaz.countries["admin"].dropna()}, key=str.casefold)
    return {"items": names, "total": len(names)}


@app.get("/api/geo/search")
def geo_search(q: str = "", limit: int = Query(20, ge=1, le=100)):
    if not q:
        return {"items": []}
    ref = reference_data()
    ids = ref.gaz.city_matches(q)[:limit]
    items = []
    for identifier in ids:
        row = ref.gaz.city_by_id(identifier)
        items.append(row[["city_id", "city_name", "country", "admin1_name", "latitude", "longitude", "population"]].to_dict())
    return {"items": items}


@app.get("/api/benchmark")
def benchmark(split: Literal["development", "evaluation", "all"] = "development",
              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
              include_reference: bool = False):
    if split not in ("development", "evaluation", "all"):
        raise HTTPException(400, "Invalid benchmark split")
    model_rows = read_lines(ROOT / "data/benchmark/model_questions.jsonl")
    full = {r["question_id"]: r for r in read_lines(ROOT / "data/benchmark/benchmark_v1.jsonl")}
    rows = model_rows if split == "all" else [r for r in model_rows if full[r["question_id"]]["split"] == split]
    paged = rows[offset:offset + limit]
    if include_reference and split != "development":
        raise HTTPException(400, "Reference answers are available only for development questions")
    items = []
    for row in paged:
        item = {"question_id": row["question_id"], "question": row["question"],
                "category": full[row["question_id"]]["category"],
                "difficulty": full[row["question_id"]]["difficulty"], "split": full[row["question_id"]]["split"]}
        if include_reference:
            item["reference"] = full[row["question_id"]]["expected_answer"]
        items.append(item)
    return {"items": items, "total": len(rows), "offset": offset, "limit": limit}


@app.get("/api/benchmark/categories")
def benchmark_categories():
    rows = read_lines(ROOT / "data/benchmark/benchmark_v1.jsonl")
    categories = sorted(set(r["category"] for r in rows))
    return {"categories": categories}


@app.post("/api/playground/compare")
def playground_compare(payload: QuestionRequest):
    question = payload.question.strip()
    if not question:
        raise HTTPException(400, "Question is required")
    settings = Settings()
    client = LMClient(settings)
    model = client.discover()
    from .inference import MODES
    return {"question": question, "results": [infer(question, mode, client, model) for mode in MODES]}


@app.post("/api/playground/{configuration}")
def playground(configuration: str, payload: QuestionRequest):
    question = payload.question.strip()
    if not question:
        raise HTTPException(400, "Question is required")
    mode = {"baseline": "baseline", "context": "context_grounded", "grounded": "spatial_grounded"}.get(configuration)
    if not mode:
        raise HTTPException(404, "Unknown configuration")
    settings = Settings()
    client = LMClient(settings)
    model = client.discover()
    return infer(question, mode, client, model)


@app.get("/api/experiments")
def experiments():
    return {"items": store.jobs()}


@app.post("/api/experiments/run")
def run_experiment(payload: ExperimentRequest, background_tasks: BackgroundTasks):
    modes = payload.configurations
    split = payload.split
    limit = payload.limit
    with job_lock:
        try:
            identifier = store.create(Settings(), modes, split, limit)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    if store.job(identifier)["status"] == "queued":
        background_tasks.add_task(store.execute, identifier)
    return store.job(identifier)


@app.get("/api/experiments/{identifier}")
def experiment_detail(identifier: str):
    try:
        return store.job(identifier)
    except KeyError:
        raise HTTPException(404, "Experiment not found")


@app.get("/api/experiments/{identifier}/results")
def experiment_results(identifier: str):
    try:
        return {"items": store.observations(identifier)}
    except KeyError:
        raise HTTPException(404, "Experiment not found")


@app.get("/api/analytics/summary")
def analytics_summary(job: str = ""):
    return publish(store, job or None)


@app.get("/api/analytics/heldout")
def heldout_analytics():
    job = next((item for item in heldout_store.jobs()
                if item["spec"].get("split") == "evaluation"
                and set(item["spec"].get("modes", [])) == {"baseline", "context_grounded", "spatial_grounded"}), None)
    if job is None:
        return {"status": "not_started", "summary": [], "completed": 0, "total": 0, "progress": 0}
    report = publish(heldout_store, job["id"])
    return {**report, "completed": job["completed"], "total": job["total"], "progress": job["progress"],
            "started": job["started"], "finished": job["finished"], "error": job["error"]}


@app.get("/api/analytics/categories")
def analytics_categories(job: str = ""):
    return {"items": publish(store, job or None)["categories"]}


@app.get("/api/analytics/errors")
def analytics_errors(job: str = ""):
    return {"items": publish(store, job or None)["errors"]}


@app.get("/api/analytics/latency")
def analytics_latency(job: str = ""):
    return publish(store, job or None)["latency"]
