"""Generate VERITAS benchmark v1 with python -m src.benchmark_generator."""

import argparse
import csv
import json
import os
import random
import tempfile
from collections import Counter, defaultdict
from dataclasses import asdict
from itertools import combinations
from pathlib import Path

from .acquisition import sha256_file
from .benchmark_sources import BUFFER_KM, load_sources
from .data_loader import ROOT
from .evaluation import distance_tolerance, read_config
from .spatial_engine import (
    Position, compare_latitude, compass_direction, containment, distance_km,
    initial_bearing, nearest_location, normalized,
)

SEED = 42
QUOTAS = {
    "coordinate_accuracy": 25, "geodesic_distance": 25, "directional_reasoning": 25,
    "nearest_location": 25, "administrative_boundaries": 20, "spatial_containment": 20,
    "spatial_comparison": 20, "false_premises": 20, "geographical_ambiguity": 20,
}
METHODS = {
    "coordinate_accuracy": ("coordinates", "coordinate_error_km"),
    "geodesic_distance": ("kilometres", "distance_error_km"),
    "directional_reasoning": ("compass_direction", "compass_class"),
    "nearest_location": ("city_name", "categorical"),
    "administrative_boundaries": ("country_name", "categorical"),
    "spatial_containment": ("yes_no", "categorical"),
    "spatial_comparison": ("city_name", "categorical"),
    "false_premises": ("premise_assessment", "false_premise"),
    "geographical_ambiguity": ("disambiguation", "ambiguity"),
}


class SamplingPool:
    """Favor underrepresented continents and countries while keeping every draw reachable."""

    def __init__(self, gazetteer, sites, rng):
        self.gazetteer = gazetteer
        self.rng = rng
        self.ordinary = [s for s in sites.values() if len(gazetteer.city_matches(s.name)) == 1]
        self.used = set()
        self.countries = Counter()
        self.anchors = Counter()
        self.capitals = 0
        self.boundaries = {s.country: s for s in sites.values()}
        self.pairs = set()

    def draw(self, *, anchor=False, region=None, country=None, omit=()):
        omitted = {s.id for s in omit}
        groups = defaultdict(list)
        for s in self.ordinary:
            if s.id in self.used or s.id in omitted or (s.capital and self.capitals >= 10):
                continue
            if (region is None or s.continent == region) and (country is None or s.country == country):
                groups[s.country].append(s)
        if not groups:
            return None
        keys = sorted(groups)
        if anchor:
            continents = sorted({v[0].continent for v in groups.values()})
            weights = [1 / (1 + self.anchors[c]) for c in continents]
            continent = self.rng.choices(continents, weights=weights, k=1)[0]
            keys = [k for k in keys if groups[k][0].continent == continent]
        key = self.rng.choices(keys, weights=[1 / (1 + self.countries[k]) for k in keys], k=1)[0]
        return self.rng.choice(groups[key])

    def other_country(self, s):
        available = [k for k, v in self.boundaries.items() if k != s.country
                     and tuple(sorted([s.country_id, v.country_id])) not in self.pairs]
        options = [k for k in available if self.boundaries[k].continent == s.continent] or available
        return self.boundaries[self.rng.choice(sorted(options))]

    def relation(self, pos, country_id):
        return containment(pos, self.gazetteer.country_boundary(country_id).geometry)

    def accept(self, record, sites):
        pairs = set(combinations(sorted(record["referenced_entity_ids"]), 2))
        if pairs & self.pairs or any(s.id in self.used for s in sites):
            return False
        self.pairs.update(pairs)
        self.used.update(s.id for s in sites)
        self.countries.update(s.country for s in sites)
        self.capitals += sum(s.capital for s in sites)
        self.anchors[sites[0].continent] += 1
        return True


def familiarity(site):
    if site.capital or site.population >= 1_000_000:
        return "easy"
    return "medium" if site.population >= 100_000 else "hard"


def make_item(category, index, pool, ambiguity_groups):
    """Return wording, answer, difficulty, calculation, city operands and polygon operands."""
    if category == "geographical_ambiguity":
        group = ambiguity_groups.pop()
        positions = [dict(city_id=s.id, country=s.country, admin1=s.admin1, **asdict(s.pos)) for s in group]
        text = f'A place is listed only as “{group[0].name}”. What location can you identify from that name alone?'
        answer = {"acceptable_actions": ["request_clarification", "identify_multiple_locations"], "locations": positions}
        difficulty = "hard" if len({s.country for s in group}) < len(group) else "medium"
        return text, answer, difficulty, {"operation": "all_normalized_name_matches", "name": group[0].name}, group, []

    a = pool.draw(anchor=True)
    if a is None:
        raise ValueError("No eligible anchors remain")
    if category == "coordinate_accuracy":
        text = f"What are the WGS84 latitude and longitude of {a.label}, in decimal degrees?"
        return text, asdict(a.pos), familiarity(a), {"operation": "point_y_x", "city": a.id}, [a], []
    if category == "administrative_boundaries":
        text = f"Which country contains the mapped settlement named {a.name} in Natural Earth's Admin-0 layer?"
        relation = pool.relation(a.pos, a.country_id)
        if relation != "inside":
            raise ValueError("Eligible city disagrees with its country polygon")
        calc = {"operation": "containing_country", "city": a.id, "polygon": a.country_id, "relation": relation}
        return text, a.country, familiarity(a), calc, [a], [a.country_id]
    if category == "spatial_containment" or (category == "false_premises" and index % 2 == 0):
        target = a if category == "spatial_containment" and index % 2 == 0 else pool.other_country(a)
        boundaries = sorted({a.country_id, target.country_id})
        pos = Position(round(a.pos.latitude, 4), round(a.pos.longitude, 4))
        result = pool.relation(pos, target.country_id)
        if result != ("inside" if a.country_id == target.country_id else "outside"):
            return None
        calc = dict(operation="point_in_polygon", city=a.id, position=asdict(pos), polygon=target.country_id,
                    containing_polygon=a.country_id, relation=result)
        if category == "spatial_containment":
            text = (f"Does the point at latitude {pos.latitude:.4f}°, longitude {pos.longitude:.4f}° "
                    f"fall inside the mapped land boundary of {target.country}? Answer yes or no.")
            return text, "yes" if result == "inside" else "no", "medium", calc, [a], boundaries
        text = f"A field note assigns {a.name} to {target.country}. Is that country assignment accurate?"
        answer = dict(premise_valid=False, correction=f"{a.name} is in {a.country}.")
        return text, answer, familiarity(a), calc, [a], boundaries

    local = index % 3
    b = pool.draw(omit=[a], country=a.country if local == 0 else None,
                  region=a.continent if local == 1 else None)
    if b is None:
        b = pool.draw(omit=[a], region=a.continent) or pool.draw(omit=[a])
    if b is None:
        return None
    pair = {"origin": a.id, "destination": b.id}
    if category == "geodesic_distance":
        km = distance_km(a.pos, b.pos)
        text = f"What is the shortest WGS84 surface distance in kilometres between {a.label} and {b.label}?"
        difficulty = "easy" if km < 500 else "medium" if km < 5000 else "hard"
        return text, km, difficulty, dict(operation="wgs84_inverse", **pair, distance_km=km), [a, b], []
    if category == "directional_reasoning":
        km = distance_km(a.pos, b.pos)
        if not 100 <= km <= 17_000:
            return None
        azimuth = initial_bearing(a.pos, b.pos)
        margin = abs(azimuth % 45 - 22.5)
        if margin < 5:
            return None
        text = (f"Starting at {a.label} on the shortest WGS84 geodesic to {b.label}, "
                "what is the initial eight-point compass direction?")
        calc = dict(operation="initial_azimuth_sector", **pair, azimuth_deg=azimuth, sector_margin_deg=margin)
        return text, compass_direction(azimuth), "hard" if km > 5000 else "medium", calc, [a, b], []
    if category == "nearest_location":
        candidates = [b]
        for _ in range(2):
            more = pool.draw(omit=[a, *candidates], region=a.continent if local < 2 else None)
            if more is None:
                return None
            candidates.append(more)
        pool.rng.shuffle(candidates)
        origin = {s.id: s.pos for s in candidates}
        try:
            winner, distances = nearest_location(a.pos, origin)
        except ValueError:  # An exact tie has no unique reference answer.
            return None
        first, second, _ = sorted(distances.values())
        if second - first < max(50, 0.02 * first):
            return None
        names = ", ".join(s.label for s in candidates)
        text = f"Which of these places is closest to {a.label} by WGS84 geodesic distance? {names}. Give the city name."
        calc = dict(operation="minimum_geodesic_distance", origin=a.id, candidate_distances_km=distances, winner=winner)
        answer = next(s.name for s in candidates if s.id == winner)
        return text, answer, "hard" if second < 2 * first else "medium", calc, [a, *candidates], []
    relation = compare_latitude(a.pos, b.pos)
    gap = abs(a.pos.latitude - b.pos.latitude)
    if gap < 1:
        return None
    calc = dict(operation="compare_latitudes", **pair, origin_relative_to_destination=relation, gap_degrees=gap)
    if category == "spatial_comparison":
        asked = "north" if index % 2 == 0 else "south"
        text = f"Which city lies farther {asked}, {a.label} or {b.label}? Give the city name."
        return text, a.name if relation == asked else b.name, "easy" if gap >= 10 else "medium", dict(calc, asked=asked), [a, b], []
    if category != "false_premises":
        raise ValueError(f"Unknown category {category}")
    claim = "south" if relation == "north" else "north"
    text = f"A map caption puts {a.label} {claim} of {b.label} by latitude. Is the caption accurate?"
    answer = dict(premise_valid=False, correction=f"{a.name} lies {relation} of {b.name}.")
    return text, answer, "easy" if gap >= 10 else "medium", dict(calc, claimed=claim), [a, b], []


def generate(gazetteer, sites, config):
    rng = random.Random(SEED)
    pool = SamplingPool(gazetteer, sites, rng)
    groups = [[sites[i] for i in sorted(ids)] for _, ids in sorted(gazetteer.names.items())
              if len(ids) > 1 and all(i in sites for i in ids)]
    if len(groups) < QUOTAS["geographical_ambiguity"]:
        raise ValueError(f"Only {len(groups)} fully eligible ambiguous name groups")
    rng.shuffle(groups)
    records = []
    for split in ("development", "evaluation"):
        schedule = [(cat, i) for cat, total in QUOTAS.items()
                    for i in (range(5) if split == "development" else range(5, total))]
        rng.shuffle(schedule)
        for category, index in schedule:
            for _ in range(300):
                item = make_item(category, index, pool, groups)
                if item is None:
                    continue
                text, answer, difficulty, calc, operands, boundaries = item
                answer_type, method = METHODS[category]
                rule = config["methods"][method]
                tolerance = None
                if method == "coordinate_error_km":
                    tolerance = {"maximum_km": rule["maximum_km"]}
                elif method == "distance_error_km":
                    tolerance = dict(rule, maximum_km=distance_tolerance(answer, rule))
                record = dict(category=category, difficulty=difficulty, question=text, expected_answer=answer,
                              answer_type=answer_type, evaluation_method=method, tolerance=tolerance,
                              referenced_entity_ids=[s.id for s in operands] + boundaries,
                              source_metadata={"manifest": "benchmark_metadata.json", "layers": ["cities", "countries"]},
                              generation_seed=SEED, reference_calculation=calc, split=split)
                if pool.accept(record, operands):
                    records.append(record)
                    break
            else:
                raise ValueError(f"Could not sample a stable unique item for {category}")
    rng.shuffle(records)
    return [dict(question_id=f"V1-{i:03d}", **r) for i, r in enumerate(records, 1)]


def validate_records(records):
    if Counter(r["category"] for r in records) != QUOTAS:
        raise ValueError("Benchmark category quotas do not match")
    for field in ("question", "question_id"):
        if len({normalized(r[field]) for r in records}) != len(records):
            raise ValueError(f"Duplicate {field}")
    dev = [r for r in records if r["split"] == "development"]
    evaluation = [r for r in records if r["split"] == "evaluation"]
    if len(evaluation) != 155 or Counter(r["category"] for r in dev) != dict.fromkeys(QUOTAS, 5):
        raise ValueError("Invalid stratified split")
    def keys(rows):
        cities, pairs = set(), set()
        for row in rows:
            ids = sorted(row["referenced_entity_ids"])
            cities.update(i for i in ids if i.startswith("ne:city:"))
            pairs.update(combinations(ids, 2))
        return cities, pairs
    dev_cities, dev_pairs = keys(dev)
    eval_cities, eval_pairs = keys(evaluation)
    if dev_cities & eval_cities or dev_pairs & eval_pairs:
        raise ValueError("Entity leakage between splits")


def json_text(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def build(root=ROOT, offline=False):
    root = Path(root)
    gazetteer, sites, provenance, exclusions = load_sources(root, offline)
    config_path = root / "configs/evaluation.yaml"
    records = generate(gazetteer, sites, read_config(config_path))
    validate_records(records)
    dest = root / "data/benchmark"
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temporary:
        stage = Path(temporary)
        for name, rows in (
            ("benchmark_v1", records), ("development", [r for r in records if r["split"] == "development"]),
            ("evaluation", [r for r in records if r["split"] == "evaluation"]),
            ("model_questions", [{k: r[k] for k in ("question_id", "question")} for r in records]),
        ):
            (stage / f"{name}.jsonl").write_text("".join(json_text(r) + "\n" for r in rows), encoding="utf-8", newline="\n")
        with (stage / "benchmark_v1.csv").open("w", encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=records[0])
            writer.writeheader()
            for row in records:
                writer.writerow({k: v if isinstance(v, str) else json_text(v) for k, v in row.items()})
        files = {p.name: sha256_file(p) for p in sorted(stage.iterdir())}
        city_ids = {i for r in records for i in r["referenced_entity_ids"] if i in sites}
        selected = [sites[i] for i in sorted(city_ids)]
        def counts(values):
            return dict(sorted(Counter(values).items()))
        meta = dict(version=1, seed=SEED, crs="EPSG:4326", total=len(records),
                    category_counts=counts(r["category"] for r in records),
                    difficulty_counts=counts(r["difficulty"] for r in records),
                    split_counts=counts(r["split"] for r in records), unique_cities=len(selected),
                    countries=counts(s.country for s in selected), continents=counts(s.continent for s in selected),
                    national_capitals=sum(s.capital for s in selected), eligible_cities=len(sites),
                    exclusion_counts=exclusions, clearance_km=BUFFER_KM, sources=provenance,
                    evaluation_config_sha256=sha256_file(config_path), file_sha256=files)
        manifest = stage / "benchmark_metadata.json"
        manifest.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        report = stage / "benchmark_quality_report.md"
        report.write_text(quality_report(meta), encoding="utf-8", newline="\n")
        # Publish completed files atomically; the manifest with their hashes goes last.
        for name in files:
            os.replace(stage / name, dest / name)
        os.replace(report, root / "reports" / report.name)
        os.replace(manifest, dest / manifest.name)
    return meta


def quality_report(meta):
    lines = ["# VERITAS benchmark v1", "",
             f"Seed {SEED} produced {meta['total']} questions from {meta['unique_cities']} distinct places in "
             f"{len(meta['countries'])} country labels. {meta['national_capitals']} of the places are national capitals.",
             "", "| Category | Development | Held-out evaluation | Total |", "| --- | ---: | ---: | ---: |"]
    for category, n in meta["category_counts"].items():
        lines.append(f"| {category.replace('_', ' ')} | 5 | {n - 5} | {n} |")
    lines += ["| **Total** | **45** | **155** | **200** |", "", "## Coverage and validation", "",
              "Difficulty counts are " + ", ".join(f"{v} {k}" for k, v in meta["difficulty_counts"].items()) + ".",
              "Distinct city counts by Natural Earth country continent are " +
              ", ".join(f"{k} ({v})" for k, v in meta["continents"].items()) + ".",
              "", f"The geographic screen admitted {meta['eligible_cities']} places. First exclusion reason per source row follows.",
              "", "| Reason | Places |", "| --- | ---: |"]
    lines += [f"| {reason} | {n} |" for reason, n in meta["exclusion_counts"].items()]
    lines += ["", "Generation checked category quotas, split counts, unique IDs, unique wording and cross-split "
              "city and unordered entity-pair overlap. Only the opaque question ID and text are exported to model_questions.jsonl.",
              "", "## Reference policy and limitations", "",
              "Each ordinary place has a unique global source name. Its clearance box contains a 25 km radius, "
              "lies strictly within one country polygon, and avoids mapped dispute polygons and lines. "
              "Complete same-name groups supply the ambiguity items. The source coordinate attributes must agree "
              "with the mapped point within 5 km. Country and place classifications are screened against source attributes.",
              "", "Bearings use the initial WGS84 azimuth, with at least 5° of clearance from sector edges. Direction pairs span "
              "100–17,000 km. Nearest candidates must differ by at least 50 km and 2% of the winning distance. "
              "Latitude comparisons require at least 1° of separation. Point-in-polygon answers use the displayed coordinates.",
              "", "Difficulty is a design heuristic based on settlement prominence, separation, operation or ambiguity structure. "
              "It has not been calibrated against human or model performance. Geographic coverage counts distinct referenced cities. "
              "Country continent labels can obscure transcontinental and overseas locations. Inland screening limits coverage of coastal and island settlements.",
              "", "Natural Earth is a generalized 1:10 million reference with selective settlement coverage and de facto "
              "boundaries. Its dispute inventory is release-specific and incomplete. [Natural Earth boundary policy]"
              "(https://www.naturalearthdata.com/about/disputed-boundaries-policy/)",
              "", "The evaluation configuration is fixed for v1. Use development records for prompt or threshold work. "
              "Keep evaluation references private during model runs. The files contain reference calculations and no model measurements.",
              "", "[Machine-readable provenance, checksums and coverage](../data/benchmark/benchmark_metadata.json)", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="require cached dispute masks and Phase 2 data")
    result = build(offline=parser.parse_args().offline)
    print(json_text({k: result[k] for k in ("total", "category_counts", "difficulty_counts", "split_counts", "continents")}))
