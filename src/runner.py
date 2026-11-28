"""Command-line entry point for reproducible local research runs."""
import argparse
import json
import sys
from pathlib import Path

from .experiments import DEFAULT_OUTPUT, Store, freeze, select_development_pilot
from .inference import ALL_MODES, MODES
from .llm_client import InferenceError, LMClient, Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "smoke", "pilot", "challenge", "run", "freeze", "aggregate", "list"])
    parser.add_argument("--model")
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--retries", type=int)
    parser.add_argument("--configuration", choices=[*ALL_MODES, "A", "B", "C", "all"], default="all")
    parser.add_argument("--split", choices=["development", "evaluation"], default="development")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--resume", metavar="JOB_ID")
    parser.add_argument("--job", help="Job for aggregation; defaults to the most recent one")
    args = parser.parse_args()
    settings = Settings(**{k: getattr(args, k) for k in Settings.model_fields if getattr(args, k, None) is not None})
    try:
        if args.command == "check":
            client = LMClient(settings)
            print(json.dumps({"endpoint": client.base_url, "models": client.models(), "selected": client.discover()}))
            return 0
        store = Store(args.output)
        if args.command == "list":
            print(json.dumps(store.jobs(), indent=2))
            return 0
        if args.command == "freeze":
            print(json.dumps(freeze(settings, store.root), indent=2))
            return 0
        if args.command == "aggregate":
            from .analytics import publish
            summary = publish(store, args.job)
            print(json.dumps(summary, ensure_ascii=True))
            return 0
        if args.command == "challenge":
            from .challenge_runner import run_challenges
            print(json.dumps(run_challenges(args.output, settings), ensure_ascii=True))
            return 0
        if args.resume:
            identifier = args.resume
        elif args.command == "pilot":
            selected = select_development_pilot()
            identifier = store.create(settings, list(MODES), "development", question_ids=selected,
                                      run_kind="stratified_development_pilot", seed=20261128)
        else:
            mode = dict(zip("ABC", MODES)).get(args.configuration, args.configuration)
            modes = list(MODES) if mode == "all" else [mode]
            identifier = store.create(settings, modes, "development" if args.command == "smoke" else args.split,
                                      1 if args.command == "smoke" else args.limit)
        print("Experiment", identifier, flush=True)
        def progress(key, result):
            print(key[0], key[1], result["status"], f"{result['latency_s']:.2f}s",
                  json.dumps(result["answer"], ensure_ascii=True), flush=True)
        job = store.execute(identifier, progress)
        print(json.dumps({k: job[k] for k in ("id", "status", "total", "completed", "failed", "error")}), flush=True)
        if args.command == "pilot" and job["status"] == "completed":
            control_id = store.create(settings, ["tool_only"], "development", question_ids=selected,
                                      run_kind="deterministic_tool_only_control", seed=20261128)
            control = store.execute(control_id, progress)
            print("Tool-only control", json.dumps({k: control[k] for k in
                  ("id", "status", "total", "completed", "failed", "error")}), flush=True)
            return int(control["status"] != "completed")
        return int(job["status"] != "completed" or (args.command == "smoke" and job["failed"] > 0))
    except (InferenceError, ValueError, KeyError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
