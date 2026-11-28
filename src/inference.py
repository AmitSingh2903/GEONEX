"""Question-only inference interface shared by experiments and independent playground queries."""
import json
import re
import time
import unicodedata
from typing import Literal

from pydantic import Field

from .grounding import Plan, Strict, reference_data
from .llm_client import InferenceError

MODES = ("baseline", "context_grounded", "spatial_grounded")
ALL_MODES = (*MODES, "tool_only")
Mode = Literal["baseline", "context_grounded", "spatial_grounded", "tool_only"]


class Reply(Strict):
    answer: str = Field(min_length=1)
    explanation: str
    status: Literal["answered", "abstention", "clarification", "unsupported"]


ANSWER_PROMPT = """Answer the user's geography question. Give just the requested value or a concise correction in answer.
For coordinates use signed latitude, longitude in decimal degrees. Use km for distances, compass abbreviations for directions.
If the question is ambiguous ask for the distinguishing detail. If unsure, abstain. Give a brief factual explanation.
Return JSON with answer, explanation and status (answered, clarification, unsupported or abstention)."""
PLAN_PROMPT = """Translate the question into ONE spatial operation in JSON. Copy place names in question order.
If the user requests multiple independent operations, choose unsupported; do not silently omit one.
Use country on a place only for an explicit locator such as Paris (France). A country qualifier is never a second place.
Use country for “Which country contains [city or point]?”; use containment only for a yes/no inside-boundary question.
Use verify_country only to check an explicit claim that a named city is in a named country.
For nearest, list the origin first and then every candidate; never add a point operand.
For north/south comparisons, use exactly two cities and set relation to north or south.
For coordinate lookup, use exactly one named city. For a point-only country query, use country with a point and no places.
Reject coordinate pairs outside latitude [-90, 90] and longitude [-180, 180] as unsupported.
Operations: coordinates for lat/lon; city_lookup for a record; ambiguity for name-only disambiguation; distance for kilometres;
bearing for initial degrees; direction for eight-point compass; nearest for origin followed by every candidate;
latitude for which city is farther north/south, with relation; country for which country contains a place or point;
containment for a yes/no membership query with target country and a place or point; verify_country for a claimed country
assignment (place with no country qualifier, claimed country in top-level country); verify_latitude for a claimed north/south
relation between two cities; unsupported otherwise. Point is an object with signed latitude and longitude. Never invent names
or coordinates. Each place is an object with name and optional country/admin1. Use empty places for point-only queries.
Examples:
- Coordinates of Town X (Country Y): {"operation":"coordinates","places":[{"name":"Town X","country":"Country Y"}]}.
- Which country contains latitude 10, longitude 20: {"operation":"country","point":{"latitude":10,"longitude":20}}.
- Does latitude 10, longitude 20 fall inside Country Y: {"operation":"containment","country":"Country Y","point":{"latitude":10,"longitude":20}}.
- Which country contains Town X: {"operation":"country","places":[{"name":"Town X"}]}.
- A note says Town X is in Country Y. Is that correct: {"operation":"verify_country","places":[{"name":"Town X"}],"country":"Country Y"}.
- Which city lies farther south, Town X or Town Z: {"operation":"latitude","places":[{"name":"Town X"},{"name":"Town Z"}],"relation":"south"}.
- Nearest to Town X among Town Y and Town Z: {"operation":"nearest","places":[{"name":"Town X"},{"name":"Town Y"},{"name":"Town Z"}]}.
Preserve spelling and accents from the question. Never use a country, coordinate label or coordinate value as a place name."""


def _accent_key(value):
    decomposed = unicodedata.normalize("NFD", value.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _canonicalize_plan(plan, lexical_city_names, question, country_mentions=()):
    canonical = {_accent_key(name): name for name in lexical_city_names}
    country_keys = {_accent_key(name) for name in country_mentions}
    used = set()
    places = []
    for spec in plan.places:
        proposed = _accent_key(spec.name)
        name = canonical.get(proposed)
        if name is None:
            matches = [candidate for key, candidate in canonical.items()
                       if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", proposed)]
            name = matches[0] if len(matches) == 1 else None
        country = ""
        if name is None and proposed in country_keys:
            remaining = [candidate for candidate in lexical_city_names if candidate not in used]
            if len(remaining) == 1:
                name = remaining[0]
                country = spec.name if _mentioned(spec.name, question) else ""
        name = name or spec.name
        if name in canonical.values():
            used.add(name)
        if not country:
            country = spec.country if spec.country and _mentioned(spec.country, question) else ""
        if not country and name in canonical.values():
            country = _explicit_city_country(question, name, country_mentions)
        admin1 = spec.admin1 if spec.admin1 and _mentioned(spec.admin1, question) else ""
        places.append(spec.model_copy(update={"name": name, "country": country, "admin1": admin1}))
    top_level_country = plan.country
    if plan.operation == "verify_country":
        claimed = _claimed_country(question, country_mentions)
        if claimed:
            top_level_country = claimed
        elif top_level_country and not _mentioned(top_level_country, question) and len(country_mentions) == 1:
            top_level_country = country_mentions[0]
    if places != plan.places or top_level_country != plan.country:
        plan = Plan.model_validate(dict(plan.model_dump(), places=[place.model_dump() for place in places],
                                        country=top_level_country))
    return plan


def _mentioned(value, question):
    from .spatial_engine import normalized
    import re
    return bool(re.search(r"(?<!\w)" + re.escape(normalized(value)) + r"(?!\w)", normalized(question)))


def _claimed_country(question, country_mentions):
    from .spatial_engine import normalized

    text = normalized(question)
    candidates = []
    for country in country_mentions:
        pattern = r"(?<!\w)(?:in|to)\s+" + re.escape(normalized(country)) + r"(?!\w)"
        candidates.extend((match.end(), country) for match in re.finditer(pattern, text))
    return max(candidates)[1] if candidates else None


def _explicit_city_country(question, city, country_mentions):
    from .spatial_engine import normalized

    text = normalized(question)
    city_key = normalized(city)
    matches = [
        country for country in country_mentions
        if re.search(r"(?<!\w)" + re.escape(city_key) + r"\s*(?:\(\s*"
                     + re.escape(normalized(country)) + r"\s*\)|,\s*"
                     + re.escape(normalized(country)) + r")(?!\w)", text)
    ]
    return matches[0] if len(matches) == 1 else ""


def _operation_families(question):
    import re
    from .spatial_engine import normalized

    text = normalized(question)
    families = set()
    is_nearest = bool(re.search(r"\b(?:closest|nearest)\b", text))
    if is_nearest:
        families.add("nearest")
    elif re.search(r"\b(?:distance|kilomet(?:er|re)s?)\b", text):
        families.add("distance")
    if re.search(r"\b(?:bearing|direction|compass direction)\b", text):
        families.add("direction")
    if re.search(r"\bcoordinates?\s+(?:of|for)\b|\blatitude\s+and\s+longitude\s+of\b", text):
        families.add("coordinates")
    if re.search(r"\b(?:which|what) country\b|\bcountry contains\b", text):
        families.add("country")
    elif re.search(r"\b(?:inside|fall inside)\b", text):
        families.add("containment")
    elif re.search(r"^(?:is|are)\b.+\b(?:in|located in)\b", text):
        families.add("verify_country")
    if re.search(r"\b(?:farther|lies)\s+(?:north|south)\b", text):
        families.add("latitude")
    return families


def _invalid_explicit_coordinates(question):
    import re

    text = question.replace("\u2212", "-")
    latitude = re.search(r"\blatitude\s*[:=]?\s*([-+]?\d+(?:\.\d+)?)", text, re.IGNORECASE)
    longitude = re.search(r"\blongitude\s*[:=]?\s*([-+]?\d+(?:\.\d+)?)", text, re.IGNORECASE)
    if not latitude or not longitude:
        return False
    lat, lon = float(latitude[1]), float(longitude[1])
    return not (-90 <= lat <= 90 and -180 <= lon <= 180)


def infer(question: str, mode: Mode, client, model):
    if mode not in ALL_MODES:
        raise ValueError(f"Unknown configuration {mode}")
    started = time.perf_counter()
    out = dict(question=question, model=model, configuration=mode, answer=None, explanation=None,
               status="pending", verification_status="unverified", verified_result=None,
               entities=[], coordinates=[], map_geometries={"type": "FeatureCollection", "features": []},
               source_metadata=[], tool_trace=[], calls=[], retrieved_context=[], error=None)
    features = []
    def call(system, content, schema, allowed=None):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
        try:
            value, trace = client.complete(model, messages, schema, allowed_answer=allowed)
        except InferenceError as exc:
            exc.trace.setdefault("messages", messages)
            raise
        trace["messages"] = messages
        out["calls"].append(trace)
        return value

    try:
        if mode == "spatial_grounded" and len(_operation_families(question)) > 1:
            answer = "This request contains multiple spatial operations; ask one operation at a time."
            out["tool_trace"].append({"plan": {"operation": "unsupported"}, "status": "unsupported",
                                      "canonical_answer": answer, "selector": "request_scope_guard"})
            out.update(answer=answer, explanation="Only one spatial operation is supported per request.",
                       status="unsupported", verification_status="unsupported")
        elif mode == "spatial_grounded" and _invalid_explicit_coordinates(question):
            answer = "Coordinates are outside the valid WGS84 latitude/longitude ranges."
            out["tool_trace"].append({"plan": {"operation": "unsupported"}, "status": "unsupported",
                                      "canonical_answer": answer, "selector": "coordinate_range_guard"})
            out.update(answer=answer, explanation="Latitude must be within [-90, 90] and longitude within [-180, 180].",
                       status="unsupported", verification_status="unsupported")
        elif mode == "tool_only":
            catalog = reference_data()
            plan = deterministic_plan(question, catalog)
            step = {"plan": plan.model_dump(exclude_defaults=True), "status": "proposed", "selector": "deterministic_rules"}
            out["tool_trace"].append(step)
            tool = catalog.execute(plan, question)
            features = tool["entities"]
            step.update(status=tool["status"], result=tool["value"], canonical_answer=tool["answer"],
                        source_ids=[f["id"] for f in features])
            out.update(answer=tool["answer"], explanation="Deterministic tool-only result.",
                       status="clarification" if tool["status"] == "clarification" else
                       "unsupported" if tool["status"] == "unsupported" else "answered",
                       verification_status=tool["status"], verified_result=tool["value"])
        elif mode == "spatial_grounded":
            catalog = reference_data()
            from .spatial_engine import normalized
            terms = list(dict.fromkeys(catalog.pattern.findall(normalized(question))))
            lexical_city_names = list(dict.fromkeys(catalog.gaz.city_by_id(catalog.gaz.city_matches(t)[0]).city_name
                                                    for t in terms if catalog.gaz.city_matches(t)))
            labels = {"city_spellings": lexical_city_names,
                      "country_mentions": [t for t in terms if t in catalog.by_country]}
            content = json.dumps({"question": question, "lexical_matches": labels}, ensure_ascii=False)
            try:
                plan = call(PLAN_PROMPT, content, Plan)
            except InferenceError as first:
                if first.kind != "malformed_response":
                    raise
                out["calls"].append(first.trace)
                plan = call(PLAN_PROMPT, content + "\nCorrect your previous invalid plan: " +
                            str(first.trace.get("raw", ""))[:1300] + "\nValidation: " + str(first)[:400], Plan)
            plan = _canonicalize_plan(plan, lexical_city_names, question, labels["country_mentions"])
            step = {"plan": plan.model_dump(exclude_defaults=True), "status": "proposed"}
            out["tool_trace"].append(step)
            try:
                tool = reference_data().execute(plan, question)
            except (KeyError, ValueError) as exc:
                tool = dict(status="unsupported", answer=str(exc), value=None, entities=[])
            features = tool["entities"]
            step.update(status=tool["status"], result=tool["value"], canonical_answer=tool["answer"],
                        source_ids=[f["id"] for f in features])
            out.update(verification_status=tool["status"], verified_result=tool["value"])
            if tool["status"] == "unsupported":
                out.update(answer=tool["answer"], status="unsupported", explanation="Spatial operation could not resolve the query.")
            else:
                reply = call("Formulate the response. Copy the verified answer verbatim into answer. "
                             "Give a short explanation of the computed result. Return JSON.",
                             json.dumps({"question": question, "verified_answer": tool["answer"],
                                         "operation": plan.operation}, ensure_ascii=False), Reply, tool["answer"])
                out.update(answer=reply.answer, explanation=reply.explanation,
                           status="clarification" if tool["status"] == "clarification" else "answered")
        else:
            content = question
            if mode == "context_grounded":
                rows, features = reference_data().context(question)
                out["retrieved_context"] = rows
                content = json.dumps({"question": question, "retrieved_records": rows}, ensure_ascii=False)
            reply = call(ANSWER_PROMPT, content, Reply)
            out.update(answer=reply.answer, explanation=reply.explanation, status=reply.status)
    except InferenceError as exc:
        if exc.trace:
            out["calls"].append(exc.trace)
        out.update(status=exc.kind, error={"code": exc.kind, "message": str(exc)})
        if mode == "spatial_grounded" and exc.kind == "malformed_response" and not out["tool_trace"]:
            out.update(answer="I couldn't form a validated spatial plan. Please check the place spelling or clarify the request.",
                       explanation="The planner response failed schema validation.")
    out["map_geometries"]["features"] = features
    out["entities"] = [dict(id=f["id"], **f["properties"]) for f in features]
    out["coordinates"] = [dict(entity_id=f["id"], latitude=f["properties"]["latitude"], longitude=f["properties"]["longitude"])
                          for f in features if "latitude" in f["properties"]]
    out["source_metadata"] = [dict(source_url=url, version=v) for url, v in sorted({
        (f["properties"]["source_url"], f["properties"]["source_version"]) for f in features})]
    out["latency_s"] = time.perf_counter() - started
    usage = [c["usage"] for c in out["calls"] if isinstance(c.get("usage"), dict)]
    out["token_usage"] = {k: sum(u[k] for u in usage if isinstance(u.get(k), int)) for k in
                          ("prompt_tokens", "completion_tokens", "total_tokens") if any(isinstance(u.get(k), int) for u in usage)} or None
    return out


def deterministic_plan(question, catalog):
    """Conservative natural-language routing for the independent tool-only control."""
    import re
    from .grounding import Coordinates, Place, Plan
    from .spatial_engine import normalized

    if len(_operation_families(question)) > 1 or _invalid_explicit_coordinates(question):
        return Plan(operation="unsupported")

    terms = list(dict.fromkeys(catalog.pattern.findall(normalized(question))))
    city_names = []
    country_names = []
    for term in terms:
        if term in catalog.by_country:
            country_names.append(term)
        ids = catalog.gaz.city_matches(term)
        if ids:
            row = catalog.gaz.city_by_id(ids[0])
            if normalized(row.city_name) not in [normalized(n) for n in city_names]:
                city_names.append(row.city_name)

    lower = normalized(question)
    if re.search(r"\b(?:inside|fall inside|contain)\b", lower) and country_names:
        numeric = [float(v) for v in re.findall(r"[-+]?\d+(?:\.\d+)?", question)]
        if len(numeric) == 2:
            return Plan(operation="containment", point=Coordinates(latitude=numeric[0], longitude=numeric[1]),
                        country=country_names[-1])
        operation = "containment"
    elif (re.search(r"\bcoordinates?\b", lower) or
          (len(city_names) == 1 and "latitude" in lower and "longitude" in lower)):
        operation = "coordinates" if len(city_names) == 1 else "unsupported"
    elif re.search(r"\b(?:closest|nearest)\b", lower):
        operation = "nearest"
    elif re.search(r"\b(?:distance|kilomet(?:er|re)s?)\b", lower) and len(city_names) >= 2:
        operation = "distance"
    elif "initial" in lower and "direction" in lower and len(city_names) >= 2:
        operation = "direction"
    elif "bearing" in lower and len(city_names) >= 2:
        operation = "bearing"
    elif re.search(r"\b(?:ambiguous|listed only as|name alone)\b", lower):
        operation = "ambiguity"
    elif re.search(r"\b(?:caption|assignment|accurate)\b", lower) and len(city_names) >= 2:
        operation = "verify_latitude"
    elif re.search(r"\b(?:farther|lies|north|south)\b", lower) and len(city_names) >= 2:
        operation = "latitude"
    elif re.search(r"\bassigns?\b", lower) and country_names and city_names:
        operation = "verify_country"
    elif re.search(r"\bwhich country\b|\bcountry contains\b", lower):
        operation = "country"
    else:
        return Plan(operation="unsupported")

    if operation == "coordinates":
        places = [Place(name=city_names[0], country=country_names[-1] if country_names else "")]
    elif operation == "verify_country":
        places = [Place(name=city_names[0])]
    elif operation in ("distance", "bearing", "direction", "latitude", "verify_latitude"):
        places = [Place(name=name) for name in city_names[:2]]
    elif operation == "nearest":
        places = [Place(name=name) for name in city_names]
    elif operation == "ambiguity":
        name = next((name for name in city_names if len(catalog.gaz.city_matches(name)) > 1), "")
        places = [Place(name=name)] if name else []
        operation = "ambiguity" if places else "unsupported"
    elif operation == "containment":
        places = []
        numeric = [float(v) for v in re.findall(r"[-+]?\d+(?:\.\d+)?", question)]
        if len(numeric) == 2:
            return Plan(operation=operation, point=Coordinates(latitude=numeric[0], longitude=numeric[1]),
                        country=country_names[-1])
        places = [Place(name=city_names[0])] if city_names else []
    elif operation == "country":
        places = [Place(name=city_names[0])] if city_names else []
    else:
        places = []
    if operation == "verify_country":
        return Plan(operation=operation, places=places, country=country_names[-1])
    relation = "north" if re.search(r"\bnorth\b", lower) else "south" if re.search(r"\bsouth\b", lower) else ""
    return Plan(operation=operation, places=places, country=country_names[-1] if operation == "containment" and country_names else "",
                relation=relation)
