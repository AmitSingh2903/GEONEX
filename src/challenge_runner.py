"""Run the independent qualitative challenge suite outside benchmark scoring."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .data_loader import ROOT
from .experiments import atomic_text, protocol, read_lines
from .inference import infer
from .llm_client import LMClient, Settings


def run_challenges(output_root, settings=None):
    settings = settings or Settings()
    client = LMClient(settings)
    model = client.discover()
    rows = read_lines(ROOT / "data/challenges/challenge_v1.jsonl")
    run_id = uuid.uuid4().hex
    directory = Path(output_root) / "challenges"
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"{run_id}.jsonl"
    manifest = directory / f"{run_id}.manifest.json"
    spec = protocol(settings)
    atomic_text(manifest, json.dumps({
        "run_id": run_id, "started_at": datetime.now(timezone.utc).isoformat(),
        "model_id": model, "model_parameters": settings.model_dump(),
        "prompt_template_version": spec["prompt_template_version"],
        "prompt_template_sha256": spec["prompt_template_sha256"],
        "challenge_dataset_sha256": __import__("hashlib").sha256(
            (ROOT / "data/challenges/challenge_v1.jsonl").read_bytes()).hexdigest(),
        "challenge_count": len(rows), "split": "independent_qualitative_challenge",
        "protocol": spec,
    }, ensure_ascii=False, indent=2) + "\n")
    completed = 0
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            result = infer(row["question"], "spatial_grounded", client, model)
            stream.write(json.dumps({"run_id": run_id, **row, "result": result},
                                    ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            completed += 1
            print(row["case_id"], result["status"], f"{result['latency_s']:.2f}s", flush=True)
    atomic_text(directory / f"{run_id}.completion.json", json.dumps({
        "run_id": run_id, "completed_at": datetime.now(timezone.utc).isoformat(),
        "completed": completed, "total": len(rows), "output": str(output),
    }, indent=2) + "\n")
    return {"run_id": run_id, "completed": completed, "total": len(rows), "output": str(output)}
