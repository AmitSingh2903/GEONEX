"""Build audited Natural Earth GeoPackages. Run with python -m src.data_loader."""

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from importlib.metadata import version
from pathlib import Path

import geopandas as gpd
import pyogrio
import pyproj
import shapely

from .acquisition import BOUNDARIES, PLACES, acquire, extract_layer, sha256_file
from .preprocessing import process_cities, process_countries

ROOT = Path(__file__).resolve().parents[1]
CITY_FIELDS = {
    "city_id", "city_name", "country", "latitude", "longitude", "population", "geometry",
    "source_dataset", "source_version", "source_url", "source_row", "source_ne_id",
}


def validate_layer(frame, layer):
    if frame.empty or frame.crs is None or frame.crs.to_epsg() != 4326:
        raise ValueError(f"{layer}: empty dataset or unexpected CRS")
    is_city = layer == "cities"
    fields = CITY_FIELDS if is_city else {"country_id", "admin", "geometry", "source_row", "source_url"}
    if missing := fields.difference(frame.columns):
        raise ValueError(f"{layer}: missing fields {sorted(missing)}")
    ids = frame["city_id" if is_city else "country_id"]
    types = ["Point"] if is_city else ["Polygon", "MultiPolygon"]
    if ids.isna().any() or not ids.is_unique:
        raise ValueError(f"{layer}: missing or repeated identifier")
    if not (frame.is_valid & ~frame.geometry.is_empty & frame.geom_type.isin(types)).all():
        raise ValueError(f"{layer}: missing, empty, invalid or wrong-type geometry")
    if is_city:
        if not (frame.latitude.between(-90, 90) & frame.longitude.between(-180, 180)
                & frame.latitude.eq(frame.geometry.y) & frame.longitude.eq(frame.geometry.x)).all():
            raise ValueError("cities: invalid coordinates or point/attribute disagreement")
        required = ["city_name", "country", "source_url", "source_version", "source_dataset", "source_row"]
        if frame[required].isna().any().any() or (frame.population.dropna() < 0).any():
            raise ValueError("cities: missing required values or negative population")


def write_layer(frame, path, layer, stats, receipt):
    validate_layer(frame, layer)
    excluded = sum(event["action"] == "excluded" for event in stats["audit"])
    if len(frame) + excluded != stats["input_records"]:
        raise ValueError(f"{layer}: incomplete row accounting")
    frame.to_file(path, layer=layer, driver="GPKG", engine="pyogrio", index=False)
    # Use the upstream modification time so rebuilding identical data has a stable digest.
    modified = receipt.get("http_last_modified")
    stamp = parsedate_to_datetime(modified) if modified else datetime.fromisoformat(receipt["retrieved_at_utc"])
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE gpkg_contents SET last_change = ? WHERE table_name = ?",
                   (stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"), layer))
    saved = gpd.read_file(path, layer=layer, engine="pyogrio")
    validate_layer(saved, layer)
    if len(saved) != len(frame):
        raise ValueError(f"{layer}: GeoPackage row count changed during write")
    stats.update({
        "output_records": len(saved), "excluded_records": excluded,
        "invalid_geometries_output": int((~saved.is_valid).sum()),
        "crs": saved.crs.to_string(), "sha256": sha256_file(path), "bytes": path.stat().st_size,
    })


def build(root=ROOT, offline=False):
    root = Path(root).resolve()
    raw, processed, reports = root / "data/raw", root / "data/processed", root / "reports"
    processed.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    layers = {}
    with tempfile.TemporaryDirectory(dir=processed) as stage:
        work = Path(stage)
        bundle = work / "layers"
        bundle.mkdir()
        for layer, source, transform in (
            ("cities", PLACES, process_cities), ("countries", BOUNDARIES, process_countries)
        ):
            archive, receipt = acquire(source, raw, offline)
            shp = extract_layer(archive, source, work / source.stem)
            frame = gpd.read_file(shp, engine="pyogrio", on_invalid="raise")
            result, stats = transform(frame)
            stats["source"] = {**receipt, "archive": archive.relative_to(root).as_posix()}
            write_layer(result, bundle / f"{layer}.gpkg", layer, stats, receipt)
            layers[layer] = stats
        fingerprint = hashlib.sha256("".join(s["sha256"] for s in layers.values()).encode()).hexdigest()
        snapshot = processed / fingerprint[:16]
        for layer, stats in layers.items():
            stats["file"] = (snapshot / f"{layer}.gpkg").relative_to(root).as_posix()
        try:
            bundle.rename(snapshot)
        except OSError:
            if not snapshot.is_dir():
                raise
            for stats in layers.values():
                if sha256_file(root / stats["file"]) != stats["sha256"]:
                    raise ValueError(f"Existing snapshot failed verification: {snapshot}")
    report = {
        "report_version": 1, "layers": layers,
        "runtime": {
            "python": platform.python_version(), "GDAL": pyogrio.__gdal_version_string__,
            "GEOS": shapely.geos_version_string, "PROJ": pyproj.proj_version_str,
            **{pkg: version(pkg) for pkg in ("geopandas", "numpy", "pandas", "pyogrio", "pyproj", "shapely", "requests")},
        },
    }
    # The report is the pointer to a complete pair of verified, immutable files.
    with tempfile.NamedTemporaryFile(dir=reports, prefix=".quality-", suffix=".tmp", delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        pending.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(pending, reports / "dataset_quality.json")
    finally:
        pending.unlink(missing_ok=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="require verified local release archives")
    args = parser.parse_args()
    try:
        report = build(offline=args.offline)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, sqlite3.Error) as exc:
        print(f"Data acquisition failed: {exc}", file=sys.stderr)
        return 1
    for name, stats in report["layers"].items():
        print(f"{name}: {stats['output_records']:,} records -> {stats['file']}")
    print("Quality report: reports/dataset_quality.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
