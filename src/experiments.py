"""Durable experiment jobs. SQLite is authoritative; JSONL exports are replayable."""
import hashlib
import importlib.metadata
import json
import os
import platform
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .acquisition import sha256_file
from .data_loader import ROOT
from .inference import ALL_MODES, infer
from .llm_client import InferenceError, LMClient, Settings, exclusive

DEFAULT_OUTPUT = Path(os.getenv("VERITAS_RESULTS", str(ROOT / "results"))).resolve()
BENCH = ROOT / "data/benchmark"
JOB_LOCK = ROOT / "results/.locks/job"
FAILURES = {"inference_error", "busy", "malformed_response", "execution_error"}
RETRYABLE = {"inference_error", "busy", "execution_error"}


def now():
    return datetime.now(timezone.utc).isoformat()


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def questions(split, limit=None, question_ids=None):
    if split not in ("development", "evaluation") or limit is not None and limit < 1:
        raise ValueError("Invalid split or limit")
    ids = {r["question_id"] for r in read_lines(BENCH / f"{split}.jsonl")}
    if question_ids is not None:
        if not question_ids or len(set(question_ids)) != len(question_ids) or not set(question_ids) <= ids:
            raise ValueError("Question IDs must be unique members of the selected split")
    rows = read_lines(BENCH / "model_questions.jsonl")
    if any(set(r) != {"question_id", "question"} for r in rows):
        raise ValueError("Model-facing input contains unexpected fields")
    wanted = set(question_ids) if question_ids is not None else ids
    result = [r for r in rows if r["question_id"] in wanted]
    if question_ids is not None:
        by_id = {r["question_id"]: r for r in result}
        result = [by_id[qid] for qid in question_ids]
    return result[:limit]


def select_development_pilot(seed=20261128, per_category=2):
    """Choose a fixed, category-stratified development cohort without evaluation data."""
    references = read_lines(BENCH / "development.jsonl")
    rng = __import__("random").Random(seed)
    categories = sorted({row["category"] for row in references})
    selected = []
    for category in categories:
        group = sorted((row for row in references if row["category"] == category),
                       key=lambda row: row["question_id"])
        if len(group) < per_category:
            raise ValueError(f"Development category {category} has fewer than {per_category} questions")
        selected.extend(row["question_id"] for row in rng.sample(group, per_category))
    rng.shuffle(selected)
    return selected


def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", newline="\n", delete=False) as f:
        pending = Path(f.name)
        try:
            f.write(text)
        except BaseException:
            f.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def protocol(settings):
    paths = ["src/inference.py", "src/llm_client.py", "src/grounding.py", "src/spatial_engine.py",
             "src/evaluator.py", "src/evaluation.py", "src/statistical_analysis.py", "src/experiments.py",
             "src/analytics.py", "configs/evaluation.yaml", "requirements.txt",
             "data/benchmark/benchmark_metadata.json", "data/benchmark/benchmark_v1.jsonl",
             "reports/dataset_quality.json"]
    paths += [f"data/benchmark/{name}.jsonl" for name in ("model_questions", "development", "evaluation")]
    hashes = {p: sha256_file(ROOT / p) for p in paths}
    packages = {}
    for package in ("geopandas", "numpy", "pandas", "pydantic", "pyproj", "requests", "shapely", "fastapi", "uvicorn"):
        try:
            packages[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            packages[package] = None
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    code_fingerprint = hashlib.sha256("".join(
        f"{path}:{hashes[path]}\n" for path in sorted(hashes) if path.startswith("src/")
    ).encode("utf-8")).hexdigest()
    return {"settings": settings.model_dump(), "endpoint": LMClient(settings).base_url, "files": hashes,
            "python": sys.version, "packages": packages, "platform": platform.platform(),
            "processor": platform.processor(), "cpu_count": os.cpu_count(), "git_commit": commit,
            "prompt_template_version": "sprint6-v1",
            "prompt_template_sha256": hashlib.sha256(
                (ROOT / "src/inference.py").read_bytes()).hexdigest(),
            "code_fingerprint": code_fingerprint,
            "git_state": "committed" if commit else "no commit; source fingerprint recorded"}


def freeze(settings, output):
    model = LMClient(settings).discover()
    data = dict(protocol(settings), actual_model=model, frozen_at=now(),
                scorer_sha256=sha256_file(ROOT / "src/evaluator.py"), numeric_sha256=sha256_file(ROOT / "src/evaluation.py"))
    atomic_text(output / "frozen_evaluation.json", json.dumps(data, indent=2))
    return data


class Store:
    def __init__(self, root=DEFAULT_OUTPUT):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for folder in (*ALL_MODES, "figures", "manifests"):
            (self.root / folder).mkdir(exist_ok=True)
        self.path = self.root / "experiments.sqlite3"
        with self.db() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, spec TEXT NOT NULL, status TEXT NOT NULL, total INTEGER NOT NULL,
                    started TEXT, finished TEXT, created TEXT NOT NULL, actual_model TEXT, error TEXT);
                CREATE TABLE IF NOT EXISTS observations (
                    job TEXT NOT NULL REFERENCES jobs(id), mode TEXT NOT NULL, qid TEXT NOT NULL,
                    status TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(job,mode,qid));
                CREATE TABLE IF NOT EXISTS attempts (
                    job TEXT, mode TEXT, qid TEXT, timestamp TEXT, result TEXT);
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def create(self, settings, modes, split, limit=None, question_ids=None, *, run_kind="experiment", seed=None):
        if not modes or any(m not in ALL_MODES for m in modes) or len(set(modes)) != len(modes):
            raise ValueError("Invalid configuration selection")
        inputs = questions(split, limit, question_ids)
        if not inputs:
            raise ValueError("Experiment cohort is empty")
        spec = dict(protocol=protocol(settings), modes=list(modes), split=split, limit=limit,
                    question_ids=[row["question_id"] for row in inputs], run_kind=run_kind, seed=seed)
        if split == "evaluation":
            path = self.root / "frozen_evaluation.json"
            if not path.is_file():
                raise ValueError("Freeze the development protocol before held-out inference")
            frozen = json.loads(path.read_text(encoding="utf-8"))
            self.check_freeze(frozen, spec["protocol"])
            spec["freeze"] = frozen
        identifier = uuid.uuid4().hex
        with self.db() as db:
            db.execute("INSERT INTO jobs(id,spec,status,total,created) VALUES(?,?,?,?,?)",
                       (identifier, json.dumps(spec), "queued", len(inputs) * len(modes), now()))
        self.write_manifest(identifier, spec)
        return identifier

    def write_manifest(self, identifier, spec, *, model=None, started=None):
        suffix = ".json" if model is not None else ".plan.json"
        path = self.root / "manifests" / f"{identifier}{suffix}"
        if path.exists():
            return
        layers = json.loads((ROOT / "reports/dataset_quality.json").read_text(encoding="utf-8"))["layers"]
        manifest = {
            "run_id": identifier, "created_at": now(), "started_at": started,
            "model": {"requested_id": spec["protocol"]["settings"]["model"],
                      "resolved_id": model, "quantization": None, "context_length": None},
            "model_parameters": spec["protocol"]["settings"],
            "configurations": spec["modes"], "run_kind": spec.get("run_kind", "experiment"),
            "split": spec["split"], "question_ids": spec.get("question_ids", []), "seed": spec.get("seed"),
            "prompt_template_version": spec["protocol"]["prompt_template_version"],
            "prompt_template_sha256": spec["protocol"]["prompt_template_sha256"],
            "benchmark_sha256": spec["protocol"]["files"]["data/benchmark/benchmark_v1.jsonl"],
            "evaluation_config_sha256": spec["protocol"]["files"]["configs/evaluation.yaml"],
            "datasets": {name: {"version": meta["source"]["version"], "sha256": meta["sha256"]}
                         for name, meta in layers.items()},
            "working_tree": {"git_commit": spec["protocol"]["git_commit"],
                             "git_state": spec["protocol"]["git_state"],
                             "code_fingerprint": spec["protocol"]["code_fingerprint"]},
            "runtime": {"python": spec["protocol"]["python"], "packages": spec["protocol"]["packages"],
                        "platform": spec["protocol"]["platform"], "processor": spec["protocol"]["processor"],
                        "cpu_count": spec["protocol"]["cpu_count"], "gpu": "not detected"},
            "protocol": spec["protocol"],
        }
        self.write_once(path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    @staticmethod
    def write_once(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
        except FileExistsError:
            return

    @staticmethod
    def check_freeze(frozen, current):
        if any(frozen.get(k) != v for k, v in current.items()) or (
            frozen["scorer_sha256"] != sha256_file(ROOT / "src/evaluator.py") or
            frozen["numeric_sha256"] != sha256_file(ROOT / "src/evaluation.py")
        ):
            raise ValueError("Frozen protocol differs from the requested model, code, inputs or settings")

    def job(self, identifier):
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise KeyError(identifier)
            counts = dict(db.execute("SELECT status,count(*) FROM observations WHERE job=? GROUP BY status", (identifier,)))
        job = dict(row)
        job["spec"] = json.loads(job["spec"])
        job["completed"] = sum(counts.values())
        job["failed"] = sum(counts.get(k, 0) for k in FAILURES)
        job["progress"] = job["completed"] / job["total"] if job["total"] else 0
        job["outputs"] = {m: str(self.root / m / (identifier + ".jsonl")) for m in job["spec"]["modes"]}
        return job

    def jobs(self):
        with self.db() as db:
            keys = [r[0] for r in db.execute("SELECT id FROM jobs ORDER BY created DESC")]
        return [self.job(k) for k in keys]

    def observations(self, identifier):
        with self.db() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT result FROM observations WHERE job=? ORDER BY qid,mode", (identifier,))]

    def checkpoint(self, identifier, qid, result):
        data = json.dumps(dict(result, question_id=qid, experiment_id=identifier), ensure_ascii=False, allow_nan=False)
        mode = result["configuration"]
        with self.db() as db:
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?)", (identifier, mode, qid, now(), data))
            db.execute("INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?)", (identifier, mode, qid, result["status"], data))

    def export(self, identifier):
        job = self.job(identifier)
        with self.db() as db:
            for mode, path in job["outputs"].items():
                rows = db.execute("SELECT result FROM observations WHERE job=? AND mode=? ORDER BY qid", (identifier, mode))
                atomic_text(Path(path), "".join(r[0] + "\n" for r in rows))

    def recover(self):
        try:
            with exclusive(JOB_LOCK), self.db() as db:
                db.execute("UPDATE jobs SET status='interrupted',error='Worker stopped before completion' WHERE status IN ('running','queued')")
        except InferenceError:
            pass

    def execute(self, identifier, progress=None, *, lock_held=False):
        if not lock_held:
            with exclusive(JOB_LOCK):
                return self.execute(identifier, progress, lock_held=True)
        job = self.job(identifier)
        spec = job["spec"]
        settings = Settings(**spec["protocol"]["settings"])
        status, error = "interrupted", None
        try:
            if protocol(settings) != spec["protocol"]:
                raise ValueError("Inputs or inference settings changed since this job was created")
            if spec["split"] == "evaluation":
                self.check_freeze(spec["freeze"], spec["protocol"])
            client = LMClient(settings)
            model = client.discover() if any(m != "tool_only" for m in spec["modes"]) else "deterministic-tool-only"
            if (job["actual_model"] and model != job["actual_model"]) or (
                    spec.get("freeze") and model != spec["freeze"]["actual_model"]):
                raise ValueError("Resolved model changed")
            with self.db() as db:
                db.execute("UPDATE jobs SET status='running',started=COALESCE(started,?),finished=NULL,actual_model=?,error=NULL WHERE id=?",
                           (now(), model, identifier))
                started = db.execute("SELECT started FROM jobs WHERE id=?", (identifier,)).fetchone()[0]
            self.write_manifest(identifier, spec, model=model, started=started)
            with self.db() as db:
                done = {(r[0], r[1]) for r in db.execute("SELECT qid,mode,status FROM observations WHERE job=?", (identifier,))
                        if r[2] not in RETRYABLE}
            for item in questions(spec["split"], spec.get("limit"), spec.get("question_ids")):
                for mode in spec["modes"]:
                    key = (item["question_id"], mode)
                    if key in done:
                        continue
                    result = infer(item["question"], mode, client, model)
                    self.checkpoint(identifier, key[0], result)
                    if progress:
                        progress(key, result)
                    if result["status"] in RETRYABLE:
                        raise InferenceError(result["status"], result["error"]["message"])
            status = "completed"
        except (InferenceError, ValueError, OSError, RuntimeError) as exc:
            status, error = "failed", str(exc)
        finally:
            self.export(identifier)
            with self.db() as db:
                db.execute("UPDATE jobs SET status=?,finished=?,error=? WHERE id=?", (status, now(), error, identifier))
            completion_path = self.root / "manifests" / f"{identifier}.{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')}.completion.json"
            self.write_once(completion_path, json.dumps({"run_id": identifier, "status": status,
                            "completed_at": now(), "error": error}, indent=2) + "\n")
        return self.job(identifier)
