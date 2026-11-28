"""Deterministic WGS84 calculations. Positions are always latitude, longitude."""

import math
import unicodedata
from dataclasses import dataclass
from numbers import Real

from pyproj import Geod
from shapely.affinity import translate
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

WGS84 = Geod(ellps="WGS84")
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def normalized(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def validate_coordinates(latitude, longitude):
    for value, limit in ((latitude, 90), (longitude, 180)):
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or abs(value) > limit:
            raise ValueError(f"Expected finite latitude/longitude in degrees, got {(latitude, longitude)}")


@dataclass(frozen=True)
class Position:
    latitude: float
    longitude: float

    def __post_init__(self):
        validate_coordinates(self.latitude, self.longitude)

    def xy(self):
        return self.longitude, self.latitude


def distance_km(start, end):
    return WGS84.inv(*start.xy(), *end.xy())[2] / 1000


def initial_bearing(start, end):
    azimuth, back_azimuth, metres = WGS84.inv(*start.xy(), *end.xy())
    if metres < 1e-6 or abs(start.latitude) == 90:
        raise ValueError("Bearing undefined at coincident points or a polar origin")
    # On an oblate ellipsoid, mirrored latitudes near opposite meridians can
    # admit two shortest paths when their endpoint forward azimuths differ.
    final_azimuth = (back_azimuth + 180) % 360
    azimuth_gap = abs((azimuth - final_azimuth + 180) % 360 - 180)
    if abs(start.latitude + end.latitude) < 1e-12 and azimuth_gap > 1e-9:
        raise ValueError("Multiple shortest geodesics have different bearings")
    return azimuth % 360


def compass_direction(bearing):
    if not math.isfinite(bearing):
        raise ValueError("Bearing must be finite")
    return COMPASS[int(((bearing % 360 + 22.5) % 360) // 45)]


def nearest_location(origin, candidates, *, tie_km=1e-8):
    """Return a candidate key and all distances; ties require clarification."""
    if not candidates or not math.isfinite(tie_km) or tie_km < 0:
        raise ValueError("Supply candidates and a nonnegative finite tie tolerance")
    distances = {key: distance_km(origin, pos) for key, pos in candidates.items()}
    ranked = sorted(distances, key=distances.get)
    if len(ranked) > 1 and distances[ranked[1]] - distances[ranked[0]] <= tie_km:
        raise ValueError("Nearest candidates are tied")
    return ranked[0], distances


def compare_latitude(first, second):
    if first.latitude == second.latitude:
        return "equal"
    return "north" if first.latitude > second.latitude else "south"


def _unwrap_ring(ring):
    points = []
    for lon, lat, *_ in ring.coords:
        if points:
            lon += 360 * round((points[-1][0] - lon) / 360)
        points.append((lon, lat))
    if points[0] != points[-1]:
        raise ValueError("A ring winding around a pole requires a polar projection")
    return points


def _centered_polygon(poly, longitude):
    """Place every ring on the longitude branch nearest the query."""
    west, _, east, _ = poly.bounds
    if east - west > 180:
        shell = _unwrap_ring(poly.exterior)
        anchor = (min(x for x, _ in shell) + max(x for x, _ in shell)) / 2
        holes = []
        for ring in poly.interiors:
            coords = _unwrap_ring(ring)
            offset = 360 * round((anchor - coords[0][0]) / 360)
            holes.append([(x + offset, y) for x, y in coords])
        poly = Polygon(shell, holes)
        west, _, east, _ = poly.bounds
    turns = round((longitude - (west + east) / 2) / 360)
    return translate(poly, xoff=360 * turns) if turns else poly


def containment(position, geometry):
    """Classify against EPSG:4326 polygons, including holes and dateline seams."""
    if geometry is None or geometry.is_empty or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Containment requires nonempty polygonal geometry")
    point = Point(*position.xy())
    parts = geometry.geoms if geometry.geom_type == "MultiPolygon" else [geometry]
    touches = []
    for part in parts:
        poly = _centered_polygon(part, point.x)
        if not poly.is_valid:
            raise ValueError("Invalid polygon")
        if poly.contains(point):
            return "inside"
        if poly.touches(point):
            touches.append(poly)
    if len(touches) > 1 and unary_union(touches).contains(point):
        return "inside"
    return "boundary" if touches else "outside"


class AmbiguousName(ValueError):
    def __init__(self, name, identifiers):
        self.identifiers = tuple(identifiers)
        super().__init__(f"Ambiguous name {name!r}: {', '.join(identifiers)}")


class Gazetteer:
    def __init__(self, cities, countries):
        self.cities = cities.set_index("city_id", drop=False, verify_integrity=True)
        self.countries = countries.set_index("country_id", drop=False, verify_integrity=True)
        self.names = self.cities.groupby(self.cities.city_name.map(normalized)).groups
        self.country_names = self.countries.admin.map(normalized)

    def city_by_id(self, identifier):
        return self.cities.loc[identifier]

    def city_matches(self, name, country=None):
        keys = sorted(self.names.get(normalized(name), ()))
        if country is not None:
            keys = [k for k in keys if normalized(self.cities.at[k, "country"]) == normalized(country)]
        return keys

    def city_by_name(self, name, country=None):
        matches = self.city_matches(name, country)
        if not matches:
            raise KeyError((name, country))
        if len(matches) > 1:
            raise AmbiguousName(name, matches)
        return self.city_by_id(matches[0])

    def country_boundary(self, identifier_or_name):
        if identifier_or_name in self.countries.index:
            return self.countries.loc[identifier_or_name]
        matches = self.country_names.index[self.country_names == normalized(identifier_or_name)].tolist()
        if not matches:
            raise KeyError(identifier_or_name)
        if len(matches) > 1:
            raise AmbiguousName(identifier_or_name, matches)
        return self.countries.loc[matches[0]]
