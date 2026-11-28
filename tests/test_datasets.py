"""Validate the actual published GeoPackages and reconcile them to the pinned inputs."""

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest

from src.acquisition import BOUNDARIES, PLACES, sha256_file

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def report():
    path = ROOT / "reports/dataset_quality.json"
    if not path.is_file():
        pytest.fail("Build the reference data first with python -m src.data_loader")
    return json.loads(path.read_text(encoding="utf-8"))["layers"]


@pytest.fixture(scope="module")
def layers(report):
    frames = {}
    for name, stats in report.items():
        path = ROOT / stats["file"]
        if not path.is_file():
            pytest.fail(f"Missing {path.name}. Run python -m src.data_loader before pytest.")
        frames[name] = gpd.read_file(path, layer=name)
    return frames


def test_required_city_fields(layers):
    cities = layers["cities"]
    required = {"city_id", "city_name", "country", "latitude", "longitude", "population",
                "geometry", "source_dataset", "source_url", "source_version", "source_row"}
    assert required <= set(cities)
    assert cities[list(required - {"population"})].notna().all().all()
    assert cities.city_name.str.strip().ne("").all()
    assert cities.country.str.strip().ne("").all()
    assert cities.source_version.eq(PLACES.version).all()
    assert cities.source_url.eq(PLACES.url).all()


def test_city_coordinates(layers):
    cities = layers["cities"]
    assert cities.longitude.between(-180, 180).all()
    assert cities.latitude.between(-90, 90).all()
    assert cities.longitude.eq(cities.geometry.x).all()
    assert cities.latitude.eq(cities.geometry.y).all()


@pytest.mark.parametrize("name,types,id_field", [
    ("cities", {"Point"}, "city_id"), ("countries", {"MultiPolygon", "Polygon"}, "country_id")
])
def test_layer_integrity(layers, name, types, id_field):
    layer = layers[name]
    assert not layer.empty
    assert layer.crs.to_epsg() == 4326
    assert layer.geometry.notna().all() and not layer.geometry.is_empty.any()
    assert layer.is_valid.all() and set(layer.geom_type) <= types
    assert layer[id_field].notna().all() and layer[id_field].is_unique
    assert layer.source_row.is_unique


@pytest.mark.parametrize("name,source", [("cities", PLACES), ("countries", BOUNDARIES)])
def test_provenance_and_row_accounting(layers, report, name, source):
    stats = report[name]
    receipt = stats["source"]
    archive = ROOT / receipt["archive"]
    assert sha256_file(archive) == receipt["sha256"] == source.sha256
    assert sha256_file(ROOT / stats["file"]) == stats["sha256"]
    assert receipt["url"] == source.url and receipt["version"] == source.version
    original = gpd.read_file(archive)
    original.index = pd.RangeIndex(1, len(original) + 1)
    excluded = [e["source_row"] for e in stats["audit"] if e["action"] == "excluded"]
    assert all(e["reason"] for e in stats["audit"])
    assert stats["input_records"] == len(original)
    assert stats["output_records"] == len(layers[name])
    assert stats["excluded_records"] == len(excluded)
    assert sorted([*layers[name].source_row, *excluded]) == list(original.index)
    assert stats["exact_duplicate_excess_rows"] == original.duplicated().sum()
    assert stats["invalid_geometries_input"] == (original.geometry.notna() & ~original.is_valid).sum()
    assert stats["invalid_geometries_output"] == 0
    if name == "cities":
        cities = layers[name].set_index("source_row")
        pop = original.loc[cities.index, "POP_MAX"]
        expected = pop.where(pop >= 0).astype("Int64")
        pd.testing.assert_series_equal(cities.population.astype("Int64"), expected, check_names=False)


def test_city_quality_metrics(layers, report):
    cities = layers["cities"]
    stats = report["cities"]
    assert stats["total_cities"] == len(cities)
    assert stats["total_countries_represented"] == cities.country.nunique()
    count = cities.population.notna().sum()
    assert stats["population_present"] == count
    assert stats["population_missing"] == len(cities) - count
    assert stats["population_coverage_percent"] == round(100 * count / len(cities), 4)
    names = cities.city_name.str.normalize("NFC").str.casefold()
    assert cities.ambiguous_name.eq(names.duplicated(keep=False)).all()
    assert stats["ambiguous_name_groups"] == names[names.duplicated()].nunique()
