"""Reproducible, denominator-explicit views over stored experiment observations."""

import math
from collections import defaultdict
from statistics import mean, median

from .data_loader import ROOT
from .evaluator import evaluate_observation
from .experiments import read_lines
from .grounding import reference_data
from .statistical_analysis import (
    coordinate_sensitivity, describe_errors, mcnemar_exact,
    paired_bootstrap_difference, wilson_interval,
)


def _rate(values):
    observed = [value for value in values if isinstance(value, bool)]
    numerator = sum(observed)
    return {"numerator": numerator, "denominator": len(observed),
            "rate": numerator / len(observed) if observed else None,
            "95_ci_wilson": wilson_interval(numerator, len(observed))}


def _summary(items, key):
    return _rate([item.get(key) for item in items])


def _attempt_rate(items, key):
    values = [item.get(key) is True for item in items]
    return _rate(values)


def publish(store, job_id=None):
    jobs = store.jobs()
    if job_id:
        job = store.job(job_id)
    else:
        primary = next((item for item in jobs
                        if set(item["spec"]["modes"]) & {"baseline", "context_grounded", "spatial_grounded"}), None)
        job = primary or (jobs[0] if jobs else None)
    if not job:
        return {"status": "no_experiments", "summary": [], "metrics": {}, "categories": [],
                "difficulties": [], "comparisons": {}, "errors": [], "latency": {},
                "numerical": {}, "tokens": {}}
    references = {r["question_id"]: r for r in read_lines(ROOT / "data/benchmark/benchmark_v1.jsonl")}
    results = store.observations(job["id"])
    scored = []
    for result in results:
        ref = references.get(result["question_id"])
        if ref is not None:
            scored.append((ref, result, evaluate_observation(ref, result)))

    by_mode = defaultdict(list)
    by_category = defaultdict(list)
    by_difficulty = defaultdict(list)
    by_region = defaultdict(list)
    errors = []
    for ref, result, score in scored:
        mode = result["configuration"]
        row = dict(reference=ref, result=result, **score)
        by_mode[mode].append(row)
        by_category[(mode, ref["category"])].append(row)
        by_difficulty[(mode, ref["difficulty"])].append(row)
        regions = _regions(ref, reference_data())
        by_region[(mode, regions)].append(row)
        if score["answer_correct"] is False:
            errors.append({"question_id": result["question_id"], "configuration": mode,
                           "category": ref["category"], "outcome": score["answer_outcome"],
                           "answer": result.get("answer"), "review_reason": score["answer"].get("review_reason")})

    metric_fields = (
        "answer_correct", "model_response_accuracy", "tool_selection_correct", "tool_argument_correct",
        "tool_execution_success", "final_answer_faithful", "appropriate_abstention",
        "inappropriate_abstention", "geographical_factual_error", "invalid_tool_arguments",
        "tool_execution_failure", "response_parsing_failure", "infrastructure_failure", "unsupported_claim",
    )
    metrics = {}
    summary = []
    for mode, items in by_mode.items():
        metrics[mode] = {field: _summary(items, field) for field in metric_fields}
        metrics[mode]["end_to_end_answer_accuracy"] = _attempt_rate(items, "answer_correct")
        known = [row["answer_correct"] for row in items if isinstance(row["answer_correct"], bool)]
        summary.append({"configuration": mode, "accuracy": _attempt_rate(items, "answer_correct"),
                        "scorable_accuracy": _rate(known),
                        "observations": len(items),
                        "manual_review": sum(row["answer_outcome"] == "manual_review" for row in items),
                        "unresolved": len(items) - len(known)})

    categories = [{"configuration": mode, "category": category, "accuracy": _attempt_rate(items, "answer_correct")}
                  for (mode, category), items in sorted(by_category.items())]
    difficulties = [{"configuration": mode, "difficulty": difficulty,
                     "accuracy": _attempt_rate(items, "answer_correct")}
                    for (mode, difficulty), items in sorted(by_difficulty.items())]
    regions = [{"configuration": mode, "region": region, "accuracy": _attempt_rate(items, "answer_correct")}
               for (mode, region), items in sorted(by_region.items())]

    comparisons = {}
    subgroup_comparisons = {"category": {}, "difficulty": {}, "region": {}}
    modes = sorted(by_mode)
    for i, left_mode in enumerate(modes):
        for right_mode in modes[i + 1:]:
            left = {row["result"]["question_id"]: row["answer_correct"] for row in by_mode[left_mode]}
            right = {row["result"]["question_id"]: row["answer_correct"] for row in by_mode[right_mode]}
            common = sorted(left.keys() & right.keys())
            if common:
                lvalues = [left[qid] is True for qid in common]
                rvalues = [right[qid] is True for qid in common]
                comparisons[f"{left_mode}_vs_{right_mode}"] = {
                    "paired_n": len(common),
                    "accuracy_difference": paired_bootstrap_difference(lvalues, rvalues),
                    "mcnemar_exact": mcnemar_exact(lvalues, rvalues),
                }
    for dimension, grouped in (("category", by_category), ("difficulty", by_difficulty), ("region", by_region)):
        labels = sorted({key[1] for key in grouped})
        for label in labels:
            subgroup = {}
            for i, left_mode in enumerate(modes):
                for right_mode in modes[i + 1:]:
                    left = {row["result"]["question_id"]: row["answer_correct"]
                            for row in grouped.get((left_mode, label), [])}
                    right = {row["result"]["question_id"]: row["answer_correct"]
                             for row in grouped.get((right_mode, label), [])}
                    common = sorted(left.keys() & right.keys())
                    if common:
                        lvalues = [left[qid] is True for qid in common]
                        rvalues = [right[qid] is True for qid in common]
                        key = f"{left_mode}_vs_{right_mode}"
                        subgroup[key] = {"paired_n": len(common),
                                         "descriptive_only": len(common) < 20,
                                         "accuracy_difference": paired_bootstrap_difference(lvalues, rvalues),
                                         "mcnemar_exact": mcnemar_exact(lvalues, rvalues)}
            if subgroup:
                subgroup_comparisons[dimension][label] = subgroup

    latencies = defaultdict(list)
    tokens = defaultdict(lambda: defaultdict(list))
    for _, result, _ in scored:
        mode = result["configuration"]
        if isinstance(result.get("latency_s"), (int, float)):
            latencies[mode].append(result["latency_s"])
        usage = result.get("token_usage") or {}
        for token_type in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if isinstance(usage.get(token_type), int):
                tokens[mode][token_type].append(usage[token_type])
    latency = {}
    for mode, values in latencies.items():
        sorted_values = sorted(values)
        latency[mode] = {"n": len(values), "mean_s": mean(values), "median_s": median(values),
                         "p95_s": sorted_values[max(0, math.ceil(.95 * len(values)) - 1)]}
    token_summary = {}
    for mode, types in tokens.items():
        token_summary[mode] = {}
        for token_type, values in types.items():
            token_summary[mode][token_type] = {
                "n": len(values), "mean": mean(values), "median": median(values), "sum": sum(values)
            }

    coordinate_errors = defaultdict(list)
    distance_errors = defaultdict(list)
    relative_distance_errors = defaultdict(list)
    for ref, result, score in scored:
        mode = result["configuration"]
        if ref["category"] == "coordinate_accuracy":
            coordinate_errors[mode].append(score["raw_error_km"])
        elif ref["category"] == "geodesic_distance":
            distance_errors[mode].append(score["raw_error_km"])
            relative_distance_errors[mode].append(score["relative_error"])
    numerical = {}
    for mode in set(coordinate_errors) | set(distance_errors):
        cerrors = coordinate_errors[mode]
        derrors = distance_errors[mode]
        numerical[mode] = {
            "coordinate_error_km": describe_errors(cerrors),
            "coordinate_sensitivity": coordinate_sensitivity(cerrors),
            "distance_absolute_error_km": describe_errors(derrors),
            "distance_relative_error": describe_errors(relative_distance_errors[mode]),
        }

    return {"status": job["status"], "job_id": job["id"], "summary": summary, "metrics": metrics,
            "categories": categories, "difficulties": difficulties, "regions": regions,
            "comparisons": comparisons, "subgroup_comparisons": subgroup_comparisons,
            "errors": errors, "latency": latency, "tokens": token_summary, "numerical": numerical,
            "progress": job["progress"], "completed": job["completed"], "total": job["total"]}


def _regions(reference, catalog):
    country_continents = {}
    for row in catalog.gaz.countries.itertuples():
        country_continents[row.country_id] = row.continent
    names = {name: identifier for name, identifier in catalog.by_country.items()}
    continents = set()
    for identifier in reference.get("referenced_entity_ids", []):
        if not identifier.startswith("ne:city:") or identifier not in catalog.gaz.cities.index:
            continue
        country = catalog.gaz.cities.at[identifier, "country"]
        country_id = names.get(country.casefold())
        if country_id:
            continent = country_continents.get(country_id)
            if continent:
                continents.add(continent)
    if not continents:
        return "unknown"
    return next(iter(continents)) if len(continents) == 1 else "cross-region"
