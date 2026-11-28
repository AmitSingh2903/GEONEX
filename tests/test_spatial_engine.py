"""External WGS84 reference values and analytic geometry fixtures."""

import math

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, Point, Polygon, box

from src.evaluation import read_config, score_coordinates, score_distance
from src.spatial_engine import (
    AmbiguousName, Gazetteer, Position, compare_latitude, compass_direction,
    containment, distance_km, initial_bearing, nearest_location,
)


def test_published_geographiclib_inverse_and_direct():
    # GeographicLib Python examples, independently published test vectors.
    # https://geographiclib.sourceforge.io/html/python/examples.html
    wellington, salamanca = Position(-41.32, 174.81), Position(40.96, -5.50)
    assert distance_km(wellington, salamanca) == pytest.approx(19959.679267, abs=1e-6)
    beijing, destination = Position(40.1, 116.6), Position(37.6, -122.4)
    assert distance_km(beijing, destination) == pytest.approx(9513.998, abs=0.001)
    assert initial_bearing(beijing, destination) == pytest.approx(42.91642, abs=0.00001)


def test_equator_antimeridian_and_degenerate_bearings():
    west, east = Position(0, 179), Position(0, -179)
    assert distance_km(west, east) == pytest.approx(6378.137 * math.radians(2), abs=1e-9)
    assert initial_bearing(west, east) == 90 and initial_bearing(east, west) == 270
    assert distance_km(Position(10, 180), Position(10, -180)) == 0
    for a, b in [(west, west), (Position(10, 0), Position(-10, 180)),
                 (Position(0, 0), Position(0, 179.9)), (Position(90, 0), east)]:
        with pytest.raises(ValueError):
            initial_bearing(a, b)


@pytest.mark.parametrize("lat,lon", [(91, 0), (-91, 0), (0, -181), (0, 181), (float("nan"), 0),
                                     (0, float("inf")), (True, 0), ("0", 1)])
def test_invalid_positions(lat, lon):
    with pytest.raises(ValueError):
        Position(lat, lon)


def test_all_compass_sectors_and_half_open_edges():
    for index, direction in enumerate(["N", "NE", "E", "SE", "S", "SW", "W", "NW"]):
        assert compass_direction(index * 45) == direction
        assert compass_direction(index * 45 - 22.5) == direction
        assert compass_direction(index * 45 + 22.499) == direction
    assert compass_direction(360) == compass_direction(-1) == "N"
    with pytest.raises(ValueError):
        compass_direction(float("nan"))


def test_nearest_ties_missing_and_latitudes():
    start = Position(-5, 0)
    winner, d = nearest_location(start, {"far": Position(30, 0), "near": Position(-4, 0)})
    assert winner == "near" and d["near"] < d["far"]
    for choices in ({}, {"a": Position(-5, -1), "b": Position(-5, 1)}):
        with pytest.raises(ValueError):
            nearest_location(start, choices)
    assert compare_latitude(start, Position(-40, 0)) == "north"
    assert compare_latitude(start, Position(5, 0)) == "south"
    assert compare_latitude(start, Position(-5, 123)) == "equal"


def test_holes_edges_and_dateline_representations():
    polygon = Polygon(box(0, 0, 10, 10).exterior.coords, [box(3, 3, 7, 7).exterior.coords])
    for pos, answer in [(Position(2, 2), "inside"), (Position(0, 1), "boundary"),
                        (Position(5, 3), "boundary"), (Position(5, 5), "outside")]:
        assert containment(pos, polygon) == answer
    cut = MultiPolygon([box(170, -5, 180, 5), box(-180, -5, -170, 5)])
    uncut = Polygon([(170, -5), (-170, -5), (-170, 5), (170, 5)])
    for geometry in (cut, uncut):
        for lon in [175, -175, 180, -180]:
            assert containment(Position(0, lon), geometry) == "inside"
        assert containment(Position(0, 0), geometry) == "outside"
        assert containment(Position(0, 170), geometry) == "boundary"
    with pytest.raises(ValueError):
        containment(Position(0, 0), Point(0, 0))


def test_lookup_requires_disambiguation_and_handles_absence():
    cities = gpd.GeoDataFrame({"city_id": ["a", "b", "c"], "city_name": ["Tést", "Tést", "Tést"],
                               "country": ["One", "Two", "Two"]}, geometry=[Point(0, i) for i in range(3)], crs=4326)
    countries = gpd.GeoDataFrame({"country_id": ["p"], "admin": ["One"]}, geometry=[box(-1, -1, 1, 1)], crs=4326)
    gaz = Gazetteer(cities, countries)
    assert gaz.city_by_id("a").city_name == "Tést"
    assert gaz.city_by_name("  Te\u0301st  ", "ONE").city_id == "a"
    assert gaz.city_matches("tést") == ["a", "b", "c"]
    with pytest.raises(AmbiguousName) as error:
        gaz.city_by_name("tést", "Two")
    assert error.value.identifiers == ("b", "c")
    assert gaz.country_boundary("p").equals(gaz.country_boundary("one"))
    for lookup, value in [(gaz.city_by_id, "unknown"), (gaz.city_by_name, "missing"), (gaz.country_boundary, "missing")]:
        with pytest.raises(KeyError):
            lookup(value)


def test_unrounded_numerical_errors_and_thresholds():
    rules = read_config()["methods"]
    distance = rules["distance_error_km"]
    assert score_distance(90, 100, distance)["within_tolerance"]
    assert score_distance(950, 1000, distance)["within_tolerance"]
    miss = score_distance(949.99999, 1000, distance)
    assert not miss["within_tolerance"] and miss["signed_error_km"] < -50
    assert miss["raw_error_km"] == abs(miss["signed_error_km"])
    actual = score_coordinates(Position(0, 179.9), Position(0, -179.9), rules["coordinate_error_km"])
    assert actual["within_tolerance"] and 22 < actual["raw_error_km"] < 23
