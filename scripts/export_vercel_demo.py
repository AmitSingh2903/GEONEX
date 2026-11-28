"""Export an offline, read-only snapshot for the Vercel research demo."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from shapely.geometry import mapping

from src.analytics import publish
from src.data_loader import ROOT
from src.grounding import reference_data
from src.experiments import FAILURES

PILOT_ROOT = ROOT / "results" / "sprint6_pilot_v4"
HELDOUT_ROOT = ROOT / "results" / "sprint6_heldout_v1"
OUTPUT = ROOT / "frontend" / "public" / "demo"
PRIMARY_MODES = ("baseline", "context_grounded", "spatial_grounded")
RECORDED_QUESTION_IDS = ("V1-007", "V1-065", "V1-151")


class ReadOnlyStore:
    """Small Store-compatible reader that never initializes or writes a database."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.path = self.root / "experiments.sqlite3"
        if not self.path.is_file():
            raise FileNotFoundError(f"Experiment database not found: {self.path}")

    def _connect(self):
        db = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def job(self, identifier: str) -> dict:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id,spec,status,total,started,finished,created,actual_model,error "
                "FROM jobs WHERE id=?",
                (identifier,),
            ).fetchone()
            if row is None:
                raise KeyError(identifier)
            counts = dict(
                db.execute(
                    "SELECT status,count(*) FROM observations WHERE job=? GROUP BY status",
                    (identifier,),
                )
            )
        job = dict(row)
        job["spec"] = json.loads(job["spec"])
        job["completed"] = sum(counts.values())
        job["failed"] = sum(counts.get(status, 0) for status in FAILURES)
        job["progress"] = job["completed"] / job["total"] if job["total"] else 0
        job["outputs"] = {
            mode: str(self.root / mode / f"{identifier}.jsonl")
            for mode in job["spec"]["modes"]
        }
        return job

    def jobs(self) -> list[dict]:
        with closing(self._connect()) as db:
            identifiers = [
                row[0] for row in db.execute("SELECT id FROM jobs ORDER BY created DESC")
            ]
        return [self.job(identifier) for identifier in identifiers]

    def observations(self, identifier: str) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT result FROM observations WHERE job=? ORDER BY qid,mode",
                (identifier,),
            )
            return [json.loads(row[0]) for row in rows]


def _required_job(jobs: list[dict], predicate, description: str) -> dict:
    job = next((item for item in jobs if predicate(item)), None)
    if job is None:
        raise RuntimeError(f"No completed {description} run is present.")
    if job["status"] != "completed" or job["completed"] != job["total"]:
        raise RuntimeError(f"The {description} run is not complete.")
    return job


def _public_report(report: dict, *, heldout: bool = False) -> dict:
    fields = (
        "status", "job_id", "summary", "metrics", "categories", "latency",
        "tokens", "comparisons", "progress", "completed", "total",
    )
    if not heldout:
        fields += ("errors",)
    return {key: report[key] for key in fields if key in report}


def _recorded_cases(store: ReadOnlyStore, job: dict) -> list[dict]:
    grouped: dict[str, dict[str, dict]] = {}
    for result in store.observations(job["id"]):
        grouped.setdefault(result["question_id"], {})[result["configuration"]] = result

    cases = []
    for question_id in RECORDED_QUESTION_IDS:
        records = grouped.get(question_id, {})
        if not all(mode in records for mode in PRIMARY_MODES):
            raise RuntimeError(f"Recorded pilot responses are incomplete for {question_id}.")
        exemplar = records[PRIMARY_MODES[0]]
        responses = []
        for mode in PRIMARY_MODES:
            result = records[mode]
            trace = [
                {
                    key: step[key]
                    for key in ("plan", "status", "result", "canonical_answer")
                    if key in step
                }
                for step in (result.get("tool_trace") or [])
            ]
            responses.append(
                {
                    "configuration": mode,
                    "status": result.get("status"),
                    "answer": result.get("answer"),
                    "explanation": result.get("explanation"),
                    "verification_status": result.get("verification_status"),
                    "verified_result": result.get("verified_result"),
                    "retrieved_context": result.get("retrieved_context") or [],
                    "tool_trace": trace,
                    "latency_s": result.get("latency_s"),
                    "model": result.get("model"),
                }
            )
        cases.append(
            {
                "question_id": question_id,
                "question": exemplar["question"],
                "run_id": job["id"],
                "responses": responses,
            }
        )
    return cases


def _benchmark_items() -> list[dict]:
    questions_path = ROOT / "data" / "benchmark" / "model_questions.jsonl"
    references_path = ROOT / "data" / "benchmark" / "benchmark_v1.jsonl"
    model_questions = [
        json.loads(line)
        for line in questions_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    references = {
        row["question_id"]: row
        for row in (
            json.loads(line)
            for line in references_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }

    items = []
    for row in model_questions:
        reference = references[row["question_id"]]
        item = {
            "question_id": row["question_id"],
            "question": row["question"],
            "category": reference["category"],
            "difficulty": reference["difficulty"],
            "split": reference["split"],
        }
        if reference["split"] == "development":
            item["reference"] = reference["expected_answer"]
        items.append(item)
    if any("reference" in item for item in items if item["split"] == "evaluation"):
        raise RuntimeError("Held-out reference answers must not be included in the demo assets.")
    return items


def _places_geojson(catalog) -> dict:
    features = []
    for row in catalog.gaz.cities.itertuples():
        population = int(row.population) if not math.isnan(row.population) else None
        features.append(
            {
                "type": "Feature",
                "id": row.city_id,
                "geometry": mapping(row.geometry),
                "properties": {
                    "city_name": row.city_name,
                    "country": row.country,
                    "admin1_name": row.admin1_name,
                    "latitude": float(row.latitude),
                    "longitude": float(row.longitude),
                    "population": population,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def _countries_geojson(catalog) -> dict:
    features = []
    for row in catalog.gaz.countries.itertuples():
        geometry = row.geometry.simplify(0.02, preserve_topology=True)
        if not geometry.is_empty:
            features.append(
                {
                    "type": "Feature",
                    "id": row.country_id,
                    "geometry": mapping(geometry),
                    "properties": {"country": row.admin, "continent": row.continent},
                }
            )
    return {"type": "FeatureCollection", "features": features}


def _write_json(path: Path, value: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent,
        prefix=f".{path.name}.", suffix=".tmp", delete=False,
    ) as stream:
        pending = Path(stream.name)
        stream.write(text)
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def export() -> dict:
    pilot_store = ReadOnlyStore(PILOT_ROOT)
    heldout_store = ReadOnlyStore(HELDOUT_ROOT)
    pilot_jobs = pilot_store.jobs()
    primary = _required_job(
        pilot_jobs,
        lambda job: (
            job["spec"].get("run_kind") == "stratified_development_pilot"
            and job["status"] == "completed"
            and job["completed"] == job["total"]
        ),
        "development pilot",
    )
    question_ids = sorted(primary["spec"].get("question_ids", []))
    control = _required_job(
        pilot_jobs,
        lambda job: (
            job["spec"].get("run_kind") == "deterministic_tool_only_control"
            and sorted(job["spec"].get("question_ids", [])) == question_ids
            and job["spec"].get("protocol", {}).get("settings")
            == primary["spec"].get("protocol", {}).get("settings")
            and job["status"] == "completed"
            and job["completed"] == job["total"]
        ),
        "matched tool-only control",
    )
    heldout = _required_job(
        heldout_store.jobs(),
        lambda job: (
            job["spec"].get("split") == "evaluation"
            and set(job["spec"].get("modes", [])) == set(PRIMARY_MODES)
            and job["status"] == "completed"
            and job["completed"] == job["total"]
        ),
        "held-out evaluation",
    )

    dataset_summary = json.loads(
        (ROOT / "reports" / "dataset_quality.json").read_text(encoding="utf-8")
    )
    metadata = json.loads(
        (ROOT / "data" / "benchmark" / "benchmark_metadata.json").read_text(encoding="utf-8")
    )
    frozen = json.loads((HELDOUT_ROOT / "frozen_evaluation.json").read_text(encoding="utf-8"))
    benchmark_summary = {
        "total": metadata["total"],
        "split_counts": metadata["split_counts"],
        "category_counts": metadata["category_counts"],
        "difficulty_counts": metadata["difficulty_counts"],
        "unique_cities": metadata["unique_cities"],
        "countries": len(metadata["countries"]),
        "continents": metadata["continents"],
        "benchmark_sha256": metadata["file_sha256"]["benchmark_v1.jsonl"],
    }

    catalog = reference_data()
    places = _places_geojson(catalog)
    countries = _countries_geojson(catalog)
    benchmark_items = _benchmark_items()
    files = {
        "benchmark.json": benchmark_items,
        "places.geojson": places,
        "countries.geojson": countries,
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, value in files.items():
        _write_json(OUTPUT / name, value)

    checksums = {}
    for name in files:
        digest = hashlib.sha256((OUTPUT / name).read_bytes()).hexdigest()
        checksums[name] = digest

    summary = {
        "demo": {
            "label": "Recorded research demo",
            "live_inference": False,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "pilot_run_id": primary["id"],
            "control_run_id": control["id"],
            "heldout_run_id": heldout["id"],
            "benchmark_sha256": metadata["file_sha256"]["benchmark_v1.jsonl"],
            "evaluation_config_sha256": frozen.get("files", {}).get("configs/evaluation.yaml"),
            "asset_sha256": checksums,
        },
        "dataset": dataset_summary,
        "benchmarkMeta": benchmark_summary,
        "analytics": _public_report(publish(pilot_store, primary["id"])),
        "controlAnalytics": _public_report(publish(pilot_store, control["id"])),
        "heldoutAnalytics": _public_report(publish(heldout_store, heldout["id"]), heldout=True),
        "jobs": [
            {
                "id": job["id"],
                "status": job["status"],
                "completed": job["completed"],
                "total": job["total"],
                "progress": job["progress"],
                "run_kind": job["spec"].get("run_kind"),
                "split": job["spec"].get("split"),
                "modes": job["spec"].get("modes", []),
                "created": job.get("created"),
                "finished": job.get("finished"),
                "actual_model": job.get("actual_model"),
            }
            for job in (primary, control)
        ],
        "recordedCases": _recorded_cases(pilot_store, primary),
    }
    _write_json(OUTPUT / "summary.json", summary)

    counts = {
        "benchmark_questions": len(benchmark_items),
        "city_features": len(places["features"]),
        "country_features": len(countries["features"]),
        "recorded_cases": len(summary["recordedCases"]),
    }
    print(f"Exported offline demo assets to {OUTPUT.relative_to(ROOT)}")
    print(json.dumps(counts, indent=2))
    for name, digest in checksums.items():
        print(f"{name}: {digest}")
    return counts


if __name__ == "__main__":
    export()
