"""Transform publisher records while keeping source-row-level decisions auditable."""

import math
from collections import Counter

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import Point

from .acquisition import BOUNDARIES, PLACES


def cleaned(value):
    if pd.isna(value) or str(value).strip() in {"", "-99"}:
        return None
    return str(value).strip()


def source_id(value):
    if pd.isna(value) or value <= 0 or not float(value).is_integer():
        return None
    return str(int(value))


def prepare(frame, source, kind):
    if frame.crs is None:
        raise ValueError(f"Missing CRS in {source.stem}")
    frame = frame.copy()
    frame.columns = frame.columns.str.lower()
    frame.index = pd.RangeIndex(1, len(frame) + 1, name="record")
    exact = frame.duplicated()
    ids = frame.ne_id.map(source_id)
    stats = {
        "input_records": len(frame),
        "source_crs": frame.crs.to_string(),
        "missing_geometries_input": int(frame.geometry.isna().sum()),
        "empty_geometries_input": int(frame.geometry.is_empty.sum()),
        "invalid_geometries_input": int((frame.geometry.notna() & ~frame.is_valid).sum()),
        "exact_duplicate_excess_rows": int(exact.sum()),
        "repeated_source_id_excess_rows": int(ids.dropna().duplicated().sum()),
        "missing_source_ids": int(ids.isna().sum()),
        "audit": [],
    }
    for n in frame.index[exact]:
        stats["audit"].append({"source_row": n, "action": "excluded", "reason": "exact duplicate of earlier source record"})
    frame = frame.loc[~exact].to_crs(4326)
    ids = ids.loc[frame.index]
    ambiguous_id = ids.isna() | ids.duplicated(keep=False)
    frame[kind + "_id"] = "ne:" + kind + ":" + ids
    for n in frame.index[ambiguous_id]:
        frame.at[n, kind + "_id"] = f"ne:{kind}:{source.version}:row:{n}"
        stats["audit"].append({"source_row": n, "action": "assigned row-based ID", "reason": "missing or conflicting NE_ID"})
    frame["source_row"] = frame.index
    frame["source_dataset"] = source.stem
    frame["source_version"] = source.version
    frame["source_url"] = source.url
    return frame, stats


def valid_pair(lon, lat):
    return pd.notna(lon) and pd.notna(lat) and -180 <= lon <= 180 and -90 <= lat <= 90


def process_cities(raw):
    places, stats = prepare(raw, PLACES, "city")
    source_attrs = raw.rename(columns=str.lower)
    stats["missing_coordinate_attributes_input"] = {
        "latitude": int(source_attrs.latitude.isna().sum()),
        "longitude": int(source_attrs.longitude.isna().sum()),
        "either": int(source_attrs[["latitude", "longitude"]].isna().any(axis=1).sum()),
    }
    records = []
    for row in places.itertuples():
        n = row.source_row
        name, country = cleaned(row.name), cleaned(row.adm0name)
        if name is None and cleaned(row.nameascii):
            name = cleaned(row.nameascii)
            stats["audit"].append({"source_row": n, "action": "used NAMEASCII", "reason": "missing NAME"})
        if not name or not country:
            stats["audit"].append({"source_row": n, "action": "excluded", "reason": "missing place name or ADM0NAME"})
            continue
        geom = row.geometry
        origin = "geometry"
        if not (geom is not None and geom.geom_type == "Point" and not geom.is_empty
                and geom.is_valid and valid_pair(geom.x, geom.y)):
            if not valid_pair(row.longitude, row.latitude):
                stats["audit"].append({"source_row": n, "action": "excluded", "reason": "no usable point or coordinate pair"})
                continue
            geom = Point(row.longitude, row.latitude)
            origin = "source_attributes"
            stats["audit"].append({"source_row": n, "action": "rebuilt point", "reason": "unusable source geometry, valid LONGITUDE/LATITUDE"})
        pop = row.pop_max
        if pd.isna(pop) or not math.isfinite(pop) or pop < 0 or not float(pop).is_integer():
            pop = None
        records.append({
            "city_id": row.city_id, "city_name": name, "country": country,
            "latitude": geom.y, "longitude": geom.x, "population": pop, "geometry": geom,
            "source_dataset": row.source_dataset, "source_version": row.source_version,
            "source_url": row.source_url, "source_row": n, "source_ne_id": source_id(row.ne_id),
            "admin1_name": cleaned(row.adm1name), "coordinate_source": origin,
            "source_latitude": row.latitude, "source_longitude": row.longitude,
        })
    if not records:
        raise ValueError("No usable places; refusing to publish an empty dataset")
    cities = gpd.GeoDataFrame(records, crs=4326)
    cities["population"] = cities.population.astype("Int64")
    names = cities.city_name.str.normalize("NFC").str.casefold()
    frequencies = Counter(names)
    cities["ambiguous_name"] = names.map(frequencies) > 1
    repeated_locations = cities.assign(name_key=names, country_key=cities.country.str.casefold()).duplicated(
        ["name_key", "country_key", "latitude", "longitude"], keep=False
    )
    cities["duplicate_location_candidate"] = repeated_locations
    covered = int(cities.population.notna().sum())
    stats.update({
        "total_cities": len(cities), "total_countries_represented": int(cities.country.nunique()),
        "missing_coordinates_output": int(cities[["latitude", "longitude"]].isna().any(axis=1).sum()),
        "source_attributes_differ_over_0_001_degree": int((
            (cities.source_latitude - cities.latitude).abs().gt(0.001)
            | (cities.source_longitude - cities.longitude).abs().gt(0.001)
        ).sum()),
        "ambiguous_name_groups": sum(count > 1 for count in frequencies.values()),
        "rows_with_ambiguous_names": int(cities.ambiguous_name.sum()),
        "rows_with_duplicate_location_key": int(repeated_locations.sum()),
        "population_present": covered, "population_missing": len(cities) - covered,
        "population_zero": int(cities.population.eq(0).sum()),
        "population_coverage_percent": round(100 * covered / len(cities), 4),
    })
    return cities, stats


def process_countries(raw):
    countries, stats = prepare(raw, BOUNDARIES, "country")
    rejected = []
    polygon_types = {"Polygon", "MultiPolygon"}
    for n, geom in countries.geometry.items():
        if geom is None or geom.is_empty or geom.geom_type not in polygon_types:
            rejected.append(n)
            stats["audit"].append({"source_row": n, "action": "excluded", "reason": "missing, empty or non-polygon boundary"})
        elif not geom.is_valid:
            reason = shapely.is_valid_reason(geom)
            try:
                fixed = shapely.make_valid(geom, method="structure", keep_collapsed=False)
            except shapely.errors.GEOSException as exc:
                fixed = None
                reason = f"{reason} ({exc})"
            if fixed is None or fixed.is_empty or fixed.geom_type not in polygon_types or not fixed.is_valid:
                rejected.append(n)
                stats["audit"].append({"source_row": n, "action": "excluded", "reason": f"polygon repair failed: {reason}"})
                continue
            countries.at[n, "geometry"] = fixed
            stats["audit"].append({
                "source_row": n, "country_id": countries.at[n, "country_id"], "country": countries.at[n, "admin"],
                "action": "repaired polygon", "reason": reason,
            })
    countries = countries.drop(index=rejected)
    if countries.empty:
        raise ValueError("No usable boundaries; refusing to publish an empty dataset")
    stats["total_boundary_features"] = len(countries)
    return countries, stats
