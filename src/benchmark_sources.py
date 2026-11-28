"""Resolve Phase 2 provenance and select stable inland points for benchmark v1."""

import json
import math
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import box

from .acquisition import BOUNDARIES, PLACES, Source, acquire, extract_layer, sha256_file
from .data_loader import ROOT, validate_layer
from .spatial_engine import Gazetteer, Position, distance_km, normalized

DISPUTES_PAGE = "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-0-breakaway-disputed-areas/"
MASKS = (
    Source("ne_10m_admin_0_disputed_areas", "5.1.1",
           "a250c1cf8ab68898399928a1fa1d5c242eb4de6335cb51a7f7a7f12a9f3c8438", DISPUTES_PAGE),
    Source("ne_10m_admin_0_boundary_lines_disputed_areas", "5.1.0",
           "4787ce7502310eea136d63ab7ac9319eae9894cd41c2598e2c2dc920ed38efe2", DISPUTES_PAGE),
)
BUFFER_KM = 25


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    country: str
    country_id: str
    continent: str
    pos: Position
    admin1: str | None
    capital: bool
    population: float

    @property
    def label(self):
        return f"{self.name} ({self.country})"


def clearance_box(position):
    # On WGS84 a degree of latitude exceeds 110 km and a degree of longitude
    # exceeds 110*cos(latitude) km. Use the highest latitude in the box.
    dy = BUFFER_KM / 110
    extreme = abs(position.latitude) + dy
    if extreme >= 90:
        return None
    dx = dy / math.cos(math.radians(extreme))
    x, y = position.xy()
    if abs(x) + dx >= 180:
        return None
    return box(x - dx, y - dy, x + dx, y + dy)


def load_sources(root=ROOT, offline=False):
    root = Path(root)
    layers = json.loads((root / "reports/dataset_quality.json").read_text(encoding="utf-8"))["layers"]
    frames, provenance = {}, {}
    for key, source in (("cities", PLACES), ("countries", BOUNDARIES)):
        stats = layers[key]
        path = root / stats["file"]
        if sha256_file(path) != stats["sha256"] or stats["source"]["sha256"] != source.sha256:
            raise ValueError(f"Phase 2 provenance mismatch for {key}")
        frame = gpd.read_file(path, layer=key)
        validate_layer(frame, key)
        frames[key] = frame
        provenance[key] = dict(stats["source"], processed_sha256=stats["sha256"], file=stats["file"])
    archive, _ = acquire(PLACES, root / "data/raw", offline)
    fields = ["NE_ID", "ADM0_A3", "FEATURECLA", "ADM0CAP", "NOTE"]
    fields.extend(c.upper() for c in frames["countries"] if c.startswith("fclass_"))
    raw = gpd.read_file(archive, columns=fields, ignore_geometry=True)
    masks = []
    with tempfile.TemporaryDirectory() as tmp:
        for source in MASKS:
            path, receipt = acquire(source, root / "data/raw", offline)
            mask = gpd.read_file(extract_layer(path, source, Path(tmp) / source.stem))
            if mask.crs.to_epsg() != 4326 or not mask.is_valid.all() or mask.geometry.is_empty.any():
                raise ValueError(f"Invalid dispute mask: {source.stem}")
            provenance[source.stem] = dict(receipt, features=len(mask))
            masks.extend(mask.geometry)
    gazetteer = Gazetteer(frames["cities"], frames["countries"])
    sites, exclusions = eligible_sites(gazetteer, raw, shapely.STRtree(masks))
    return gazetteer, sites, provenance, exclusions


def eligible_sites(gazetteer, raw, disputes):
    countries = gazetteer.countries.reset_index(drop=True)
    geoms = countries.geometry.to_numpy()
    shapely.prepare(geoms)
    country_index = shapely.STRtree(geoms)
    pov_fields = [c for c in countries if c.startswith("fclass_")]
    agreed = countries[pov_fields].fillna("Admin-0 country").eq("Admin-0 country").all(axis=1)
    stable = (agreed & countries["type"].isin(["Sovereign country", "Country", "Sovereignty"])
              & countries.brk_diff.eq(0) & countries.note_brk.isna())
    allowed_classes = {"populated place", "admin-1 capital", "admin-1 region capital", "admin-0 capital"}
    place_overrides = raw.filter(like="FCLASS_")
    agreed_places = (place_overrides.isna() | place_overrides.eq(raw.FEATURECLA, axis=0)).all(axis=1)
    eligible, excluded = {}, Counter()
    for row in gazetteer.cities.sort_index().itertuples():
        attrs = raw.iloc[row.source_row - 1]
        if str(int(attrs.NE_ID)) != row.source_ne_id:
            raise ValueError(f"Source-row identity mismatch: {row.city_id}")
        cls = normalized(attrs.FEATURECLA)
        if cls not in allowed_classes or not agreed_places.iat[row.source_row - 1] or pd.notna(attrs.NOTE):
            excluded["uncertain place class or source note"] += 1
            continue
        pos = Position(row.latitude, row.longitude)
        if row.coordinate_source != "geometry" or row.duplicate_location_candidate:
            excluded["fallback geometry or duplicate location"] += 1
            continue
        try:
            attr_pos = Position(row.source_latitude, row.source_longitude)
        except ValueError:
            excluded["unusable source coordinates"] += 1
            continue
        if distance_km(pos, attr_pos) > 5:
            excluded["source coordinate disagreement above 5 km"] += 1
            continue
        extent = clearance_box(pos)
        if extent is None or len(disputes.query(extent, predicate="intersects")):
            excluded["near dispute geometry, pole or longitude seam"] += 1
            continue
        hits = country_index.query(extent, predicate="intersects")
        if len(hits) != 1 or not geoms[hits[0]].contains_properly(extent):
            excluded["insufficient country or coast clearance"] += 1
            continue
        i = hits[0]
        country = countries.iloc[i]
        if not stable.iat[i] or attrs.ADM0_A3 != country.adm0_a3 or normalized(row.country) != normalized(country.admin):
            excluded["uncertain country class or label/geometry disagreement"] += 1
            continue
        eligible[row.city_id] = Site(row.city_id, row.city_name, row.country, country.country_id,
                                     country.continent, pos, row.admin1_name, bool(attrs.ADM0CAP),
                                     row.population if pd.notna(row.population) else 0)
    return eligible, dict(sorted(excluded.items()))
