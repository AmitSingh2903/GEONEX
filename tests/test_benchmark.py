"""Audit the published benchmark independently of its question constructors."""

import csv
import json
import math
from collections import Counter
from itertools import combinations

import geopandas as gpd
import pytest
import shapely
from pyproj import Geod
from shapely.geometry import Point, Polygon

from src.acquisition import sha256_file
from src.benchmark_generator import generate
from src.benchmark_sources import load_sources
from src.data_loader import ROOT
from src.evaluation import read_config

DIR = ROOT / "data/benchmark"
EXPECTED = {
    "coordinate_accuracy": 25, "geodesic_distance": 25, "directional_reasoning": 25, "nearest_location": 25,
    "administrative_boundaries": 20, "spatial_containment": 20, "spatial_comparison": 20,
    "false_premises": 20, "geographical_ambiguity": 20,
}


def lines(name):
    return [json.loads(line) for line in (DIR / name).read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def records():
    return lines("benchmark_v1.jsonl")


@pytest.fixture(scope="module")
def frames():
    layers = json.loads((ROOT / "reports/dataset_quality.json").read_text(encoding="utf-8"))["layers"]
    return (gpd.read_file(ROOT / layers["cities"]["file"]).set_index("city_id"),
            gpd.read_file(ROOT / layers["countries"]["file"]).set_index("country_id"))


def test_size_schema_and_category_distribution(records):
    assert len(records) == 200
    assert Counter(r["category"] for r in records) == EXPECTED
    fields = set(("question_id category difficulty question expected_answer answer_type evaluation_method tolerance "
                  "referenced_entity_ids source_metadata generation_seed reference_calculation split").split())
    assert all(fields <= r.keys() and r["generation_seed"] == 42 for r in records)
    assert len({r["question_id"] for r in records}) == len({r["question"].casefold() for r in records}) == 200
    assert {r["difficulty"] for r in records} == {"easy", "medium", "hard"}


def test_prompt_only_records_and_csv_roundtrip(records):
    public = lines("model_questions.jsonl")
    assert public == [{"question_id": r["question_id"], "question": r["question"]} for r in records]
    with (DIR / "benchmark_v1.csv").open(encoding="utf-8", newline="") as file:
        csv_records = list(csv.DictReader(file))
    assert len(csv_records) == len(records)
    for csv_row, original in zip(csv_records, records):
        assert csv_row.keys() == original.keys()
        for k, v in original.items():
            assert (csv_row[k] if isinstance(v, str) else json.loads(csv_row[k])) == v


def test_stratification_and_equivalent_combinations(records, frames):
    dev, evaluation = lines("development.jsonl"), lines("evaluation.jsonl")
    assert len(dev) == 45 and len(evaluation) == 155
    assert Counter(r["category"] for r in dev) == dict.fromkeys(EXPECTED, 5)
    assert dev == [r for r in records if r["split"] == "development"]
    assert evaluation == [r for r in records if r["split"] == "evaluation"]
    cities, _ = frames
    def operands(rows):
        pairs, identifiers = set(), set()
        for r in rows:
            ids = sorted(r["referenced_entity_ids"])
            pairs.update(combinations(ids, 2))
            identifiers.update(i for i in ids if i in cities.index)
        places = cities.loc[sorted(identifiers)]
        return (identifiers, pairs, set(places.city_name.str.normalize("NFC").str.casefold()),
                set(zip(places.latitude.round(4), places.longitude.round(4))))
    for first, second in zip(operands(dev), operands(evaluation)):
        assert first.isdisjoint(second)


def test_deterministic_seed_42_rebuild(records):
    gazetteer, sites, _, _ = load_sources(offline=True)
    assert generate(gazetteer, sites, read_config()) == records


def inverse(a, b):
    azimuth, _, metres = Geod(ellps="WGS84").inv(a.longitude, a.latitude, b.longitude, b.latitude)
    # Independent spherical sanity bound catches axis, unit and long-way-around errors.
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    half_chord = (math.sin((lat2 - lat1) / 2) ** 2
                  + math.cos(lat1) * math.cos(lat2) * math.sin(math.radians(b.longitude - a.longitude) / 2) ** 2)
    spherical = 2 * 6371.0088 * math.asin(math.sqrt(min(1, half_chord)))
    assert metres / 1000 == pytest.approx(spherical, rel=0.006)
    return azimuth % 360, metres / 1000


@pytest.mark.parametrize("category", EXPECTED)
def test_reference_answers_against_source_records(category, records, frames):
    cities, countries = frames
    for r in (row for row in records if row["category"] == category):
        ids = r["referenced_entity_ids"]
        assert all(i in cities.index or i in countries.index for i in ids)
        a = cities.loc[ids[0]]
        calc, answer, text = r["reference_calculation"], r["expected_answer"], r["question"]
        if category == "coordinate_accuracy":
            assert answer == {"latitude": a.geometry.y, "longitude": a.geometry.x}
            assert -90 <= answer["latitude"] <= 90 and -180 <= answer["longitude"] <= 180
            assert r["tolerance"] == {"maximum_km": 25}
        elif category == "administrative_boundaries":
            polygon = countries.loc[calc["polygon"]]
            assert polygon.geometry.contains(a.geometry) and answer == a.country == polygon.admin
            assert a.city_name in text
        elif category == "spatial_containment" or calc["operation"] == "point_in_polygon":
            p = calc["position"]
            point = Point(p["longitude"], p["latitude"])
            polygon = countries.loc[calc["polygon"]]
            assert polygon.admin in text and not polygon.geometry.touches(point)
            inside = polygon.geometry.contains(point)
            assert calc["relation"] == ("inside" if inside else "outside")
            if category == "spatial_containment":
                assert f"{point.y:.4f}°" in text and f"{point.x:.4f}°" in text
                assert answer == ("yes" if inside else "no")
            else:
                assert not inside and countries.loc[calc["containing_polygon"]].geometry.contains(point)
                assert answer == {"premise_valid": False, "correction": f"{a.city_name} is in {a.country}."}
        elif category == "geographical_ambiguity":
            names = cities.city_name.str.normalize("NFC").str.casefold()
            matches = cities[names == names.loc[a.name]]
            assert len(matches) >= 2 and set(matches.index) == set(ids)
            assert set(answer["acceptable_actions"]) == {"request_clarification", "identify_multiple_locations"}
            locations = {x["city_id"]: x for x in answer["locations"]}
            assert set(locations) == set(ids)
            for key, m in matches.iterrows():
                assert (locations[key]["country"], locations[key]["latitude"], locations[key]["longitude"]) == (
                    m.country, m.latitude, m.longitude)
        elif category == "nearest_location":
            km = {key: inverse(a, cities.loc[key])[1] for key in ids[1:]}
            assert len(km) == 3 and km == pytest.approx(calc["candidate_distances_km"])
            first, second, _ = sorted(km.values())
            assert second - first >= max(50, 0.02 * first)
            assert answer == cities.at[min(km, key=km.get), "city_name"]
            assert all(cities.at[key, "city_name"] in text for key in ids)
        else:
            b = cities.loc[ids[1]]
            if category == "geodesic_distance":
                _, km = inverse(a, b)
                assert answer == pytest.approx(km, abs=1e-8)
                assert r["tolerance"]["maximum_km"] == max(10, 0.05 * km)
            elif category == "directional_reasoning":
                azimuth, km = inverse(a, b)
                cardinal = min(range(8), key=lambda i: abs((azimuth - 45 * i + 180) % 360 - 180))
                assert answer == ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[cardinal]
                assert abs(azimuth % 45 - 22.5) >= 5 and 100 <= km <= 17_000
            else:
                north = a.latitude > b.latitude
                assert abs(a.latitude - b.latitude) >= 1
                if category == "spatial_comparison":
                    assert calc["asked"] in text
                    assert answer == (a.city_name if north == (calc["asked"] == "north") else b.city_name)
                else:
                    assert category == "false_premises" and calc["claimed"] in text
                    actual = "north" if north else "south"
                    assert calc["claimed"] != actual
                    assert answer == {"premise_valid": False, "correction": f"{a.city_name} lies {actual} of {b.city_name}."}


def test_coverage_and_manifest_hashes(records, frames):
    meta = json.loads((DIR / "benchmark_metadata.json").read_text(encoding="utf-8"))
    cities, countries = frames
    selected_ids = {i for r in records for i in r["referenced_entity_ids"] if i in cities.index}
    selected = cities.loc[sorted(selected_ids)]
    assert meta["unique_cities"] == len(selected)
    assert meta["countries"] == Counter(selected.country)
    assert len(meta["continents"]) >= 6 and len(meta["countries"]) >= 50
    assert meta["national_capitals"] < 0.10 * len(selected)
    assert meta["eligible_cities"] + sum(meta["exclusion_counts"].values()) == len(cities)
    assert meta["evaluation_config_sha256"] == sha256_file(ROOT / "configs/evaluation.yaml")
    for name, digest in meta["file_sha256"].items():
        assert sha256_file(DIR / name) == digest
    for name in ("cities", "countries"):
        assert sha256_file(ROOT / meta["sources"][name]["file"]) == meta["sources"][name]["processed_sha256"]
    assert countries.crs.to_epsg() == cities.crs.to_epsg() == 4326


def test_selected_locations_clear_dispute_masks_and_borders(records, frames):
    """Check a 25 km geodesic ring independently of the generator's rectangular screen."""
    cities, countries = frames
    meta = json.loads((DIR / "benchmark_metadata.json").read_text(encoding="utf-8"))
    mask_geometries = []
    for stem, source in meta["sources"].items():
        if stem.startswith("ne_10m_admin_0_"):
            archive = ROOT / "data/raw" / stem / source["version"] / (stem + ".zip")
            assert sha256_file(archive) == source["sha256"]
            mask_geometries.extend(gpd.read_file(archive).geometry)
    assert len(mask_geometries) == 174
    masks = shapely.STRtree(mask_geometries)
    selected = cities.loc[sorted({i for r in records for i in r["referenced_entity_ids"] if i in cities.index})]
    index = countries.sindex
    geod = Geod(ellps="WGS84")
    capitals = gpd.read_file(ROOT / meta["sources"]["cities"]["archive"], columns=["ADM0CAP"], ignore_geometry=True)
    assert int(capitals.iloc[selected.source_row - 1].ADM0CAP.sum()) == meta["national_capitals"]
    continents = Counter()
    for city in selected.itertuples():
        coords = [geod.fwd(city.longitude, city.latitude, bearing, 25000)[:2] for bearing in range(0, 360, 10)]
        ring = Polygon(coords)
        assert len(masks.query(ring, predicate="intersects")) == 0
        hits = index.query(ring, predicate="intersects")
        assert len(hits) == 1
        country = countries.iloc[hits[0]]
        assert country.geometry.contains_properly(ring) and country.admin == city.country
        assert country.brk_diff == 0 and country.fclass_iso == country.fclass_tlc == "Admin-0 country"
        continents[country.continent] += 1
    assert continents == meta["continents"]
