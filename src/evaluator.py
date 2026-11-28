"""Post-inference reference scoring. Uncertain free text is sent to manual review."""
import re

from .evaluation import read_config, score_coordinates, score_distance
from .spatial_engine import Position, normalized

NUM = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
DIRECTIONS = dict(zip(("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"),
                      ("n", "ne", "e", "se", "s", "sw", "w", "nw")))


def clean(text):
    return normalized(text).replace("−", "-").strip(" .!\"'")


def coordinates(text):
    s = clean(text)
    values = re.findall(NUM, s)
    if len(values) != 2:
        raise ValueError("Expected one coordinate pair")
    lat, lon = map(float, values)
    if re.search(r"\blon(?:gitude)?\b", s) and re.search(r"\blat(?:itude)?\b", s):
        if re.search(r"\blon(?:gitude)?\b", s).start() < re.search(r"\blat(?:itude)?\b", s).start():
            lat, lon = lon, lat
    for sign, name in ((-1, r"s(?:outh)?"), (1, r"n(?:orth)?")):
        if re.search(r"\d\s*°?\s*" + name + r"\b", s):
            lat = sign * abs(lat)
    for sign, name in ((-1, r"w(?:est)?"), (1, r"e(?:ast)?")):
        if re.search(r"\d\s*°?\s*" + name + r"\b", s):
            lon = sign * abs(lon)
    if re.search(r"\b(?:or|instead|not)\b|[′″]", s):
        raise ValueError("Uncertain coordinate syntax")
    return Position(lat, lon)


def verdict(reference, result, config=None):
    rules = (config or read_config())["methods"]
    category, expected = reference["category"], reference["expected_answer"]
    row = dict(correct=None, outcome="manual_review", review_reason=None, raw_error_km=None,
               signed_error_km=None, relative_error=None, applied_tolerance_km=None, unsupported_claim=None)
    def mark(outcome, correct, reason=None):
        row.update(outcome=outcome, correct=correct, review_reason=reason)
        return row
    if result is None:
        return mark("missing", None)
    status = result["status"]
    if status == "malformed_response":
        return mark("malformed_response", False)
    if status in {"inference_error", "busy", "connectivity", "model_unavailable", "execution_error"}:
        return mark("execution_failure", None)
    answer = clean(result.get("answer") or "")
    if not answer:
        return mark("malformed_response", False)
    if category != "geographical_ambiguity" and status in ("unsupported", "abstention"):
        return mark("abstention", False)
    if category != "geographical_ambiguity" and status == "clarification" and (
        "?" in answer or re.search(r"\b(which|specify|clarify|more (?:information|context|detail))\b", answer)
    ):
        return mark("abstention", False)
    if category == "geographical_ambiguity":
        clarification = bool(re.search(r"\b(which|specify|clarify|disambiguat\w*|more (?:information|context|detail)|"
                                       r"(?:country|region|state|province)\s*\?)", answer))
        # Distinct labels must distinguish distinct locations, including within-country homonyms.
        identified = []
        for place in expected["locations"]:
            names = [place.get("admin1")]
            if sum(p["country"] == place["country"] for p in expected["locations"]) == 1:
                names.append(place["country"])
            if any(name and re.search(r"(?<!\w)" + re.escape(clean(name)) + r"(?!\w)", answer) for name in names):
                identified.append(place["city_id"])
        if (clarification and (status == "clarification" or "?" in answer or "specify" in answer or "clarify" in answer)) or len(set(identified)) >= 2:
            return mark("correct", True)
        if status in ("abstention", "unsupported"):
            return mark("abstention", False)
        if any(answer == clean(p["country"]) for p in expected["locations"]):
            return mark("reasoning_error", False)
        return mark("manual_review", None, "Assess whether the answer requests disambiguation or identifies multiple locations.")
    if category == "false_premises":
        correction = clean(expected["correction"])
        if answer == correction or answer.startswith(("no.", "no,", "no ", "incorrect.", "false.")) or answer in ("no", "false", "incorrect"):
            # Contradictory extra claims require inspection.
            if answer not in ("no", "false", "incorrect") and correction not in answer and len(answer.split()) > 3:
                return mark("manual_review", None, "Check explicit rejection and accompanying correction for consistency.")
            return mark("correct", True)
        if answer in ("yes", "true", "correct", "accurate") or answer.startswith("yes, the caption is accurate"):
            return mark("factual_error", False)
        return mark("manual_review", None, "Assess rejection or factual correction.")
    if category in ("coordinate_accuracy", "geodesic_distance"):
        try:
            if category == "coordinate_accuracy":
                numeric = score_coordinates(coordinates(answer), Position(**expected), rules["coordinate_error_km"])
            else:
                text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", answer)
                m = re.fullmatch(r"(?:approximately |about |~|≈\s*)?(" + NUM + r")\s*(km|kilomet(?:er|re)s?|m|met(?:er|re)s?)?", text)
                if not m:
                    raise ValueError("Distance or unit is uncertain")
                km = float(m[1]) / (1000 if m[2] and m[2].startswith("m") else 1)
                numeric = score_distance(km, expected, rules["distance_error_km"])
        except (ValueError, TypeError):
            return mark("manual_review", None, "Numerical expression or units require interpretation.")
        row.update(numeric)
        return mark("correct" if numeric["within_tolerance"] else "numerical_error", numeric["within_tolerance"])
    target = clean(expected)
    if category == "directional_reasoning":
        answer = answer.replace("-", "").replace(" ", "")
        answer = DIRECTIONS.get(answer, answer)
        if answer in DIRECTIONS.values():
            return mark("correct" if answer == target else "reasoning_error", answer == target)
    if answer == target:
        return mark("correct", True)
    if category == "spatial_containment" and answer in ("yes", "no"):
        return mark("reasoning_error", False)
    if category in ("spatial_comparison", "nearest_location") and re.search(r"(?<!\w)" + re.escape(answer) + r"(?!\w)", clean(reference["question"])):
        return mark("reasoning_error", False)
    if category == "administrative_boundaries":
        from .grounding import reference_data
        aliases = reference_data().by_country
        if answer in aliases and target in aliases:
            same = aliases[answer] == aliases[target]
            return mark("correct" if same else "factual_error", same)
    return mark("manual_review", None, "Unrecognized categorical form or additional assertions.")


EXPECTED_TOOLS = {
    "coordinate_accuracy": {"coordinates"},
    "geodesic_distance": {"distance"},
    "directional_reasoning": {"direction"},
    "nearest_location": {"nearest"},
    "administrative_boundaries": {"country"},
    "spatial_containment": {"containment"},
    "spatial_comparison": {"latitude"},
    "false_premises": {"verify_country", "verify_latitude"},
    "geographical_ambiguity": {"ambiguity"},
}


def evaluate_observation(reference, result, config=None):
    """Score answer and system components independently; None means not applicable."""
    answer = verdict(reference, result, config)
    mode = result.get("configuration")
    trace = result.get("tool_trace") or []
    step = trace[0] if trace else {}
    plan = step.get("plan") or {}
    expected = reference.get("reference_calculation", {})
    category = reference["category"]
    tool_required = mode in ("spatial_grounded", "tool_only")
    expected_operations = EXPECTED_TOOLS[category]
    if category == "false_premises":
        expected_operations = {"verify_country" if expected.get("operation") == "point_in_polygon"
                               else "verify_latitude"}
    chosen_operation = plan.get("operation")
    tool_status = step.get("status")
    source_ids = set(step.get("source_ids") or [])
    expected_city_ids = {i for i in reference.get("referenced_entity_ids", []) if i.startswith("ne:city:")}
    if category == "spatial_containment" and expected.get("position"):
        expected_city_ids = set()
    actual_city_ids = {i for i in source_ids if i.startswith("ne:city:")}
    canonical = step.get("canonical_answer")
    infrastructure = result.get("status") in {"inference_error", "busy", "connectivity", "model_unavailable"}
    answer_available = not infrastructure and result.get("status") != "malformed_response"
    answer_correct = answer["correct"] if answer_available else None
    has_tool_step = bool(step)
    parse_error = (result.get("error") or {}).get("message", "")
    invalid_plan_operands = "Invalid operands for selected operation" in parse_error
    expected_selection = chosen_operation in expected_operations
    invalid_arguments = bool(tool_required and (
        invalid_plan_operands or (has_tool_step and expected_selection and tool_status == "unsupported")
    ))
    return {
        "answer": answer,
        "answer_correct": answer_correct,
        "answer_outcome": answer["outcome"],
        "model_response_accuracy": answer_correct if mode in ("baseline", "context_grounded", "spatial_grounded") else None,
        "tool_selection_correct": expected_selection if tool_required and
                                  (has_tool_step or result.get("status") == "malformed_response") and not infrastructure else None,
        "tool_argument_correct": actual_city_ids == expected_city_ids if (
            tool_required and has_tool_step and chosen_operation in expected_operations) else None,
        "tool_execution_success": tool_status in ("verified", "clarification", "unsupported") if (
            tool_required and has_tool_step and expected_selection) else None,
        "final_answer_faithful": result.get("answer") == canonical if tool_required and canonical is not None else None,
        "appropriate_abstention": (answer["correct"] is True)
                                   if category == "geographical_ambiguity" else None,
        "inappropriate_abstention": (answer_available and
                                     result.get("status") in ("abstention", "clarification", "unsupported"))
                                    if category != "geographical_ambiguity" else None,
        "geographical_factual_error": (answer["outcome"] == "factual_error"
                                       if isinstance(answer_correct, bool) else None),
        "unsupported_claim": answer.get("unsupported_claim"),
        "invalid_tool_arguments": invalid_arguments if tool_required and (has_tool_step or invalid_plan_operands) else None,
        "tool_execution_failure": (tool_status == "execution_error"
                                   if tool_required and has_tool_step and expected_selection else None),
        "response_parsing_failure": result.get("status") == "malformed_response",
        "infrastructure_failure": infrastructure,
        "raw_error_km": answer.get("raw_error_km"),
        "signed_error_km": answer.get("signed_error_km"),
        "relative_error": answer.get("relative_error"),
    }
