import json

import pytest
from fastapi.testclient import TestClient

from src.evaluator import evaluate_observation, verdict
from src.experiments import Store, select_development_pilot
from src.inference import Reply, deterministic_plan, infer
from src.llm_client import Settings
from src.data_loader import ROOT
from src.statistical_analysis import (
    coordinate_sensitivity, describe_errors, mcnemar_exact,
    paired_bootstrap_difference, wilson_interval,
)


def test_coordinate_error_is_wgs84_and_preserves_continuous_error():
    reference = {
        "category": "coordinate_accuracy",
        "expected_answer": {"latitude": 19.7104106, "longitude": -103.4600004},
    }
    result = {"status": "answered", "answer": "-8.3333, -87.6667"}
    scored = verdict(reference, result)
    assert scored["outcome"] == "numerical_error"
    assert scored["raw_error_km"] == pytest.approx(3552.3160156193417, abs=1e-8)


def test_nonempty_correct_answer_is_not_lost_to_mislabelled_clarification():
    reference = {
        "category": "false_premises",
        "expected_answer": {"premise_valid": False, "correction": "Lahti is in Finland."},
    }
    result = {"status": "clarification", "answer": "no"}
    scored = verdict(reference, result)
    assert scored["correct"] is True
    evaluated = evaluate_observation(reference, result)
    assert evaluated["inappropriate_abstention"] is True


def test_end_to_end_accuracy_counts_unresolved_and_parsing_failures_are_not_infrastructure(tmp_path):
    from src.analytics import publish

    store = Store(tmp_path)
    primary = store.create(Settings(), ["baseline"], "development",
                           question_ids=["V1-024", "V1-007"], run_kind="test_primary")
    control = store.create(Settings(), ["tool_only"], "development",
                           question_ids=["V1-024", "V1-007"], run_kind="test_control")
    store.checkpoint(primary, "V1-024", {
        "configuration": "baseline", "status": "answered", "answer": "no",
        "verification_status": "unverified", "tool_trace": [], "error": None,
    })
    store.checkpoint(primary, "V1-007", {
        "configuration": "baseline", "status": "malformed_response", "answer": None,
        "verification_status": "unverified", "tool_trace": [], "error": {"message": "invalid JSON"},
    })

    report = publish(store)
    summary = report["summary"][0]
    metrics = report["metrics"]["baseline"]
    assert report["job_id"] == primary
    assert report["job_id"] != control
    assert summary["accuracy"]["numerator"] == 1
    assert summary["accuracy"]["denominator"] == 2
    assert summary["scorable_accuracy"]["denominator"] == 1
    assert summary["unresolved"] == 1
    assert metrics["response_parsing_failure"]["numerator"] == 1
    assert metrics["response_parsing_failure"]["denominator"] == 2
    assert metrics["infrastructure_failure"]["numerator"] == 0
    assert metrics["infrastructure_failure"]["denominator"] == 2
    assert metrics["unsupported_claim"]["denominator"] == 0


def test_confidence_and_paired_statistics_have_explicit_small_sample_behavior():
    assert wilson_interval(0, 0) is None
    assert wilson_interval(2, 2)[0] < 1 and wilson_interval(2, 2)[1] == 1
    diff = paired_bootstrap_difference([True, False], [False, False], seed=7, replicates=1000)
    assert diff["n"] == 2 and diff["difference"] == 0.5
    assert diff == paired_bootstrap_difference([True, False], [False, False], seed=7, replicates=1000)
    test = mcnemar_exact([True, False, True], [False, True, True])
    assert test["left_only_correct"] == test["right_only_correct"] == 1
    assert test["p_value_two_sided_exact"] == 1


def test_numerical_sensitivity_uses_fixed_thresholds_and_raw_values():
    values = [0.9, 1, 5, 10, 25, 50, 50.1]
    rows = coordinate_sensitivity(values)
    assert [row["threshold_km"] for row in rows] == [1, 5, 10, 25, 50]
    assert [row["correct"] for row in rows] == [2, 3, 4, 5, 6]
    assert describe_errors([1, 2, 3])["mean"] == 2
    assert describe_errors([1, 2, 3])["median"] == 2


def test_pilot_is_deterministic_and_stratified():
    first = select_development_pilot()
    assert first == select_development_pilot()
    assert len(first) == len(set(first)) == 18
    references = {
        row["question_id"]: row
        for row in (json.loads(line) for line in
                    (ROOT / "data" / "benchmark" / "development.jsonl").read_text(encoding="utf-8").splitlines())
    }
    assert {category: sum(references[qid]["category"] == category for qid in first)
            for category in {row["category"] for row in references.values()}} == {
                category: 2 for category in {row["category"] for row in references.values()}
            }


class FakeClient:
    def __init__(self):
        self.messages = None

    def complete(self, model, messages, schema, **kwargs):
        self.messages = messages
        return Reply(answer="mock response", explanation="", status="answered"), {
            "latency_s": 0.01, "usage": {"total_tokens": 1}
        }


def test_baseline_prompt_only_receives_user_question():
    client = FakeClient()
    question = "Which country contains Lahti?"
    infer(question, "baseline", client, "test-model")
    assert client.messages[-1]["content"] == question
    assert "expected_answer" not in json.dumps(client.messages)
    assert "category" not in json.dumps(client.messages)


def test_spatial_plan_rejects_unmentioned_guessed_qualifiers_and_repairs_accents():
    from src.inference import _canonicalize_plan
    from src.grounding import Place, Plan

    plan = Plan(operation="verify_country", places=[Place(name="Lahti", country="Finland")], country="Czechia")
    fixed = _canonicalize_plan(plan, ["Lahti"], "A field note assigns Lahti to Czechia.")
    assert fixed.places[0].country == ""
    coords = Plan(operation="coordinates", places=[Place(name="Ciudad Guzmán")])
    fixed = _canonicalize_plan(coords, ["Ciudad Guzman"], "coordinates of Ciudad Guzman (Mexico)")
    assert fixed.places[0].name == "Ciudad Guzman"

    direction_question = (
        "Starting at Jinotega (Nicaragua) on the shortest WGS84 geodesic to "
        "Heredia (Costa Rica), what is the initial eight-point compass direction?"
    )
    direction = Plan(operation="direction", places=[
        Place(name="Jinotega, Nicaragua"), Place(name="Heredia, Costa Rica")
    ])
    fixed = _canonicalize_plan(direction, ["Jinotega", "Heredia"], direction_question,
                               ["nicaragua", "costa rica"])
    assert [place.name for place in fixed.places] == ["Jinotega", "Heredia"]

    country_as_place = Plan(operation="direction", places=[
        Place(name="Machiques"), Place(name="Cameroon")
    ])
    fixed = _canonicalize_plan(country_as_place, ["Machiques", "Meiganga"],
                               "Starting at Machiques (Venezuela) to Meiganga (Cameroon).",
                               ["venezuela", "cameroon"])
    assert fixed.places[1].name == "Meiganga"
    assert fixed.places[1].country == "Cameroon"


def test_country_claim_in_place_qualifier_is_normalized_and_operation_guard_is_precise():
    from src.grounding import Plan, reference_data
    from src.inference import _operation_families, _canonicalize_plan

    claimed = Plan.model_validate({
        "operation": "verify_country",
        "places": [{"name": "Lahti", "country": "Czech Republic"}],
    })
    fixed = _canonicalize_plan(claimed, ["Lahti"],
                               "A field note assigns Lahti to Czechia. Is that country assignment accurate?",
                               ["czechia"])
    assert fixed.country == "czechia"
    assert reference_data().execute(
        fixed, "A field note assigns Lahti to Czechia. Is that country assignment accurate?"
    )["answer"] == "No. Lahti is in Finland."

    false_claim_question = "A note says Tokyo (Japan) is in China. Is that correct?"
    false_claim = Plan.model_validate({
        "operation": "verify_country",
        "places": [{"name": "Tokyo"}, {"name": "China"}],
    })
    fixed = _canonicalize_plan(false_claim, ["Tokyo"], false_claim_question, ["japan", "china"])
    assert fixed.places[0].country == "japan"
    assert fixed.country == "china"
    assert reference_data().execute(fixed, false_claim_question)["answer"] == "No. Tokyo is in Japan."

    assert _operation_families(
        "What is the shortest WGS84 surface distance in kilometres between Ituni and Linden?"
    ) == {"distance"}
    assert _operation_families(
        "What are the WGS84 latitude and longitude of Ciudad Guzman (Mexico)?"
    ) == {"coordinates"}


def test_invalid_spatial_plan_keeps_parse_failure_and_returns_a_clear_guidance_message():
    from src.llm_client import InferenceError

    class MalformedClient:
        def complete(self, model, messages, schema, **kwargs):
            raise InferenceError("malformed_response", "invalid plan", {"raw": "{}"})

    result = infer("What country is Londn in?", "spatial_grounded", MalformedClient(), "test-model")
    assert result["status"] == "malformed_response"
    assert "check the place spelling" in result["answer"]
    assert result["error"]["code"] == "malformed_response"
    assert len(result["calls"]) == 2

def test_deterministic_control_routes_spatial_query_without_llm():
    from src.grounding import reference_data

    catalog = reference_data()
    plan = deterministic_plan("What are the WGS84 latitude and longitude of Ciudad Guzman (Mexico)?", catalog)
    assert plan.operation == "coordinates"
    assert len(plan.places) == 1
    result = catalog.execute(plan, "What are the WGS84 latitude and longitude of Ciudad Guzman (Mexico)?")
    assert result["status"] == "verified"
    assert result["answer"] == "19.7104106, -103.4600004"


def test_deterministic_control_routes_point_containment_and_handles_pilot_cohort():
    from src.grounding import reference_data

    catalog = reference_data()
    point_question = (
        "Does the point at latitude 39.5124°, longitude 54.3649° fall inside "
        "the mapped land boundary of Bhutan? Answer yes or no."
    )
    plan = deterministic_plan(point_question, catalog)
    assert plan.operation == "containment"
    result = catalog.execute(plan, point_question)
    assert result["status"] == "verified"
    assert result["answer"] == "no"

    questions = {
        row["question_id"]: row["question"]
        for row in (json.loads(line) for line in
                    (ROOT / "data" / "benchmark" / "model_questions.jsonl").read_text(encoding="utf-8").splitlines())
    }
    for question_id in select_development_pilot():
        question = questions[question_id]
        plan = deterministic_plan(question, catalog)
        if question_id == "V1-065":
            assert plan.operation == "nearest"
        assert catalog.execute(plan, question)["status"] in {"verified", "clarification", "unsupported"}


def test_spatial_grounded_rejects_multi_operation_and_out_of_range_points_before_planning():
    client = FakeClient()
    multiple = (
        "What is the WGS84 distance from Paris to Berlin, and what is the initial "
        "compass direction from Berlin to Paris?"
    )
    invalid = "Which country contains the point at latitude 95, longitude 181?"

    multi_result = infer(multiple, "spatial_grounded", client, "test-model")
    invalid_result = infer(invalid, "spatial_grounded", client, "test-model")
    assert multi_result["status"] == "unsupported"
    assert multi_result["tool_trace"][0]["selector"] == "request_scope_guard"
    assert invalid_result["status"] == "unsupported"
    assert invalid_result["tool_trace"][0]["selector"] == "coordinate_range_guard"
    assert client.messages is None


def test_experiment_manifest_is_immutable_and_pilot_cohort_is_explicit(tmp_path):
    ids = select_development_pilot()
    store = Store(tmp_path)
    job = store.create(Settings(), ["baseline"], "development", question_ids=ids,
                       run_kind="test_pilot", seed=20261128)
    manifest = tmp_path / "manifests" / f"{job}.plan.json"
    first = manifest.read_bytes()
    spec = store.job(job)["spec"]
    store.write_manifest(job, dict(spec, seed=999))
    assert manifest.read_bytes() == first
    assert spec["question_ids"] == ids
    assert spec["protocol"]["settings"]["model"] == "phi-4-mini-instruct"


def test_api_pagination_geojson_and_heldout_reference_guard():
    from src.api import app

    with TestClient(app) as client:
        cities = client.get("/api/geo/cities?limit=1")
        assert cities.status_code == 200
        assert cities.json()["geojson"]["type"] == "FeatureCollection"
        assert len(cities.json()["items"]) == 1
        names = client.get("/api/geo/country-names")
        assert names.status_code == 200
        assert names.json()["items"] == sorted(names.json()["items"], key=str.casefold)
        assert names.json()["total"] == len(names.json()["items"])
        assert "geojson" not in names.json()
        boundaries = client.get("/api/geo/country-boundaries")
        assert boundaries.status_code == 200
        assert boundaries.json()["type"] == "FeatureCollection"
        assert len(boundaries.json()["features"]) == names.json()["total"]
        assert len(boundaries.content) < 6_000_000
        assert all(feature["geometry"]["type"] in {"Polygon", "MultiPolygon"}
                   for feature in boundaries.json()["features"])
        hidden = client.get("/api/benchmark?split=evaluation&limit=1")
        assert hidden.status_code == 200
        assert "reference" not in hidden.json()["items"][0]
        forbidden = client.get("/api/benchmark?split=evaluation&include_reference=true")
        assert forbidden.status_code == 400
