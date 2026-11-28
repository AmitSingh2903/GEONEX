"""Spatial tools and text retrieval. This module reads geographical layers only."""
import json
import re
from functools import lru_cache
from typing import Literal

import geopandas as gpd
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely.geometry import Point, mapping

from .acquisition import sha256_file
from .data_loader import ROOT
from .spatial_engine import (Gazetteer, Position, compare_latitude, compass_direction, containment,
                             distance_km, initial_bearing, nearest_location, normalized)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Place(Strict):
    name: str = Field(min_length=1, max_length=180)
    country: str = Field(default="", max_length=180)
    admin1: str = Field(default="", max_length=180)


class Coordinates(Strict):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Plan(Strict):
    operation: Literal["city_lookup", "coordinates", "distance", "bearing", "direction", "nearest",
                       "country", "containment", "latitude", "ambiguity", "verify_country", "verify_latitude", "unsupported"]
    places: list[Place] = Field(default_factory=list, max_length=10)
    country: str = Field(default="", max_length=180)
    point: Coordinates | None = None
    relation: Literal["north", "south", ""] = ""

    @model_validator(mode="before")
    @classmethod
    def lift_verify_country_claim(cls, value):
        if not isinstance(value, dict) or value.get("operation") != "verify_country":
            return value
        places = value.get("places")
        if not isinstance(places, list):
            return value
        if len(places) == 2 and not value.get("country") and all(isinstance(place, dict) for place in places):
            country = places[1].get("name")
            if country:
                repaired = dict(value)
                repaired["places"] = [dict(places[0])]
                repaired["country"] = country
                return repaired
        if value.get("country") or len(places) != 1 or not isinstance(places[0], dict):
            return value
        country = places[0].get("country")
        if not country:
            return value
        repaired = dict(value)
        place = dict(places[0])
        place.pop("country")
        repaired["places"] = [place]
        repaired["country"] = country
        return repaired

    @model_validator(mode="after")
    def operands(self):
        n = len(self.places)
        if self.operation == "nearest":
            valid = n >= 3
        elif self.operation in ("distance", "direction", "bearing", "latitude", "verify_latitude"):
            valid = n == 2
        elif self.operation == "containment":
            valid = bool(self.country) and ((n == 0 and self.point is not None) or (n == 1 and self.point is None))
        elif self.operation == "country":
            valid = (n == 0 and self.point is not None) or (n == 1 and self.point is None)
        elif self.operation == "unsupported":
            valid = n == 0
        else:
            valid = n == 1
        if not valid or (self.operation == "verify_country" and not self.country):
            raise ValueError("Invalid operands for selected operation")
        if self.operation in ("latitude", "verify_latitude") and not self.relation:
            raise ValueError("Specify north or south")
        if self.operation not in ("country", "containment") and self.point is not None:
            raise ValueError("Unexpected coordinate argument")
        return self


def mentioned(value, question):
    return bool(re.search(r"(?<!\w)" + re.escape(normalized(value)) + r"(?!\w)", normalized(question)))


def city_feature(row):
    properties = {k: row[k] for k in ("city_name", "country", "admin1_name", "latitude", "longitude",
                                       "source_url", "source_version")}
    properties["population"] = int(row.population) if pd.notna(row.population) else None
    return {"type": "Feature", "id": row.city_id, "geometry": mapping(row.geometry), "properties": properties}


def country_feature(row, tolerance=0.25):
    geom = row.geometry.simplify(tolerance, preserve_topology=True) if tolerance else row.geometry
    return {"type": "Feature", "id": row.country_id, "geometry": mapping(geom), "properties": {
        "country": row.admin, "continent": row.continent, "source_url": row.source_url,
        "source_version": row.source_version, "display_simplification_degrees": tolerance}}


class ReferenceData:
    def __init__(self):
        self.summary = json.loads((ROOT / "reports/dataset_quality.json").read_text(encoding="utf-8"))
        frames = []
        for name in ("cities", "countries"):
            meta = self.summary["layers"][name]
            path = ROOT / meta["file"]
            if sha256_file(path) != meta["sha256"]:
                raise ValueError(f"Unexpected {name} snapshot checksum")
            frames.append(gpd.read_file(path, layer=name))
        self.gaz = Gazetteer(*frames)
        self.by_country = {}
        for row in frames[1].itertuples():
            for name in (row.admin, row.name, row.name_long, row.name_en):
                if isinstance(name, str):
                    self.by_country.setdefault(normalized(name), row.country_id)
        names = set(self.gaz.names) | self.by_country.keys()
        self.pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(n) for n in sorted(names, key=lambda n: (-len(n), n))) + r")(?!\w)")

    def context(self, question):
        terms = list(dict.fromkeys(self.pattern.findall(normalized(question))))
        ids = list(dict.fromkeys(i for t in terms for i in self.gaz.city_matches(t)))
        countries = list(dict.fromkeys(self.by_country[t] for t in terms if t in self.by_country))
        features = [city_feature(self.gaz.city_by_id(i)) for i in ids[:32]]
        features.extend(country_feature(self.gaz.country_boundary(i)) for i in countries[:10])
        rows = []
        for f in features:
            p = f["properties"]
            fields = ("city_name", "admin1_name", "country", "latitude", "longitude", "population", "continent")
            item = {k: p[k] for k in fields if k in p}
            if "continent" in item:
                item["bounding_box_wsen"] = list(self.gaz.country_boundary(f["id"]).geometry.bounds)
            rows.append(item)
        return rows, features

    def execute(self, plan, question):
        op = plan.operation
        features, matches = {}, []
        def result(status, answer, value):
            return dict(status=status, answer=answer, value=value, entities=list(features.values()))
        if op == "unsupported":
            return result("unsupported", "This question is outside the supported spatial operations.", None)
        for spec in plan.places:
            if not all(mentioned(v, question) for v in (spec.name, spec.country, spec.admin1) if v):
                return result("unsupported", "The proposed place arguments are absent from the question.", None)
            ids = self.gaz.city_matches(spec.name)
            if spec.country:
                code = self.by_country.get(normalized(spec.country))
                label = self.gaz.country_boundary(code).admin if code else spec.country
                ids = [i for i in ids if normalized(self.gaz.cities.at[i, "country"]) == normalized(label)]
            if spec.admin1:
                ids = [i for i in ids if normalized(self.gaz.cities.at[i, "admin1_name"] or "") == normalized(spec.admin1)]
            rows = [self.gaz.city_by_id(i) for i in ids]
            for row in rows:
                features[row.city_id] = city_feature(row)
            if not rows:
                return result("unsupported", f"No matching record for {spec.name}.", None)
            if len(rows) > 1:
                labels = [", ".join(filter(None, [r.admin1_name, r.country])) for r in rows]
                return result("clarification", f"Which {spec.name} do you mean? " + " / ".join(labels), labels)
            matches.append(rows[0])
        if len({r.city_id for r in matches}) != len(matches) and op == "nearest":
            return result("unsupported", "Nearest candidates and the origin must be distinct.", None)
        pos = [Position(r.latitude, r.longitude) for r in matches]
        if plan.point is not None:
            numbers = [float(n) for n in re.findall(r"[-+]?\d+(?:\.\d+)?", question.replace("−", "-"))]
            lat, lon = plan.point.latitude, plan.point.longitude
            if not any((lat, lon) == pair for pair in zip(numbers, numbers[1:])):
                return result("unsupported", "The proposed coordinate pair is absent or reordered.", None)
            pos = [Position(lat, lon)]
        if plan.country:
            if not mentioned(plan.country, question) or normalized(plan.country) not in self.by_country:
                return result("unsupported", "Unresolved country argument.", None)
            target = self.gaz.country_boundary(self.by_country[normalized(plan.country)])
            features[target.country_id] = country_feature(target)
        if op in ("city_lookup", "coordinates", "ambiguity"):
            r = matches[0]
            value = dict(name=r.city_name, country=r.country, latitude=r.latitude, longitude=r.longitude)
            answer = f"{r.latitude}, {r.longitude}" if op == "coordinates" else f"{r.city_name}, {r.country}"
        elif op in ("distance", "bearing", "direction"):
            if op == "distance":
                value = distance_km(*pos)
                answer = f"{value:.6f} km"
            else:
                value = initial_bearing(*pos)
                answer = compass_direction(value) if op == "direction" else f"{value:.6f} degrees"
        elif op == "nearest":
            key, distances = nearest_location(pos[0], {r.city_id: p for r, p in zip(matches[1:], pos[1:])})
            answer, value = self.gaz.cities.at[key, "city_name"], dict(winner=key, distances_km=distances)
        elif op in ("latitude", "verify_latitude"):
            rel = compare_latitude(*pos)
            if rel == "equal":
                return result("verified", "Equal latitude", rel)
            value = dict(first_relative_to_second=rel, requested=plan.relation)
            if op == "latitude":
                answer = matches[0 if rel == plan.relation else 1].city_name
            else:
                answer = ("Yes. " if rel == plan.relation else "No. ") + f"{matches[0].city_name} lies {rel} of {matches[1].city_name}."
        elif op in ("country", "containment", "verify_country"):
            if op == "containment":
                value = containment(pos[0], target.geometry)
                answer = {"inside": "yes", "outside": "no", "boundary": "On the boundary"}[value]
            else:
                point = Point(*pos[0].xy())
                # Natural Earth's polygons are split at the antimeridian.
                points = [point, Point(-point.x, point.y)] if abs(point.x) == 180 else [point]
                candidates = sorted({int(i) for p in points for i in self.gaz.countries.sindex.query(p, predicate="intersects")})
                inside = [self.gaz.countries.iloc[i] for i in candidates
                          if containment(pos[0], self.gaz.countries.iloc[i].geometry) == "inside"]
                if len(inside) != 1:
                    return result("unsupported", "No unique interior country polygon for this point.", None)
                actual = inside[0]
                features[actual.country_id] = country_feature(actual)
                value = actual.admin
                if op == "country":
                    answer = actual.admin
                else:
                    answer = ("Yes. " if actual.country_id == target.country_id else "No. ") + f"{matches[0].city_name} is in {actual.admin}."
        return result("verified", answer, value)


@lru_cache(maxsize=1)
def reference_data():
    return ReferenceData()
