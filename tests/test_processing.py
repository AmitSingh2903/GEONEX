"""Synthetic, non-reference fixtures for branches absent from the real releases."""

import stat
import zipfile

import geopandas as gpd
import pytest
import requests
from shapely.geometry import Point, Polygon

from src.acquisition import PLACES, acquire, extract_layer
from src.preprocessing import process_cities, process_countries


def test_ambiguous_duplicate_and_missing_values():
    base = dict(ne_id=1, name="Test name", nameascii=None, adm0name="Test unit", adm1name=None,
                pop_max=-99, longitude=1.0, latitude=2.0, geometry=Point(1, 2))
    records = [
        base, base.copy(),
        dict(base, geometry=Point(2, 3), pop_max=0),
        dict(base, name=None, nameascii="Fallback", ne_id=None, geometry=None),
        dict(base, geometry=None, longitude=None),
        dict(base, name=None),
    ]
    frame = gpd.GeoDataFrame(records, crs=4326)
    cities, stats = process_cities(frame)
    assert list(cities.source_row) == [1, 3, 4]
    assert cities.city_id.is_unique and cities.city_id.notna().all()
    assert cities.ambiguous_name.tolist() == [True, True, False]
    assert cities.population.isna().tolist() == [True, False, True]
    assert cities.population.iloc[1] == 0
    assert cities.city_name.iloc[2] == "Fallback"
    assert cities.geometry.iloc[2].equals(Point(1, 2))
    assert cities.coordinate_source.iloc[2] == "source_attributes"
    assert stats["exact_duplicate_excess_rows"] == 1
    assert stats["missing_coordinate_attributes_input"]["longitude"] == 1
    assert [e["source_row"] for e in stats["audit"] if e["action"] == "excluded"] == [2, 5, 6]


def test_boundary_repair_and_exclusion():
    frame = gpd.GeoDataFrame({"ne_id": [1, 2], "admin": ["A", "B"]}, crs=4326,
                             geometry=[Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)]), None])
    polygons, stats = process_countries(frame)
    assert list(polygons.source_row) == [1] and polygons.is_valid.all()
    assert stats["invalid_geometries_input"] == stats["missing_geometries_input"] == 1
    assert [e["action"] for e in stats["audit"]] == ["repaired polygon", "excluded"]


@pytest.mark.parametrize("bad_member", ["../escape", "C:/escape", "symlink", "duplicate"])
def test_unsafe_archives_rejected(tmp_path, bad_member):
    source_zip = tmp_path / "test.zip"
    with zipfile.ZipFile(source_zip, "w") as archive:
        for ext in (".shp", ".shx", ".dbf", ".cpg", ".prj", ".VERSION.txt"):
            info = zipfile.ZipInfo(PLACES.stem + ext)
            if bad_member == "symlink" and ext == ".dbf":
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, PLACES.version if ext == ".VERSION.txt" else "test")
        if bad_member == "duplicate":
            with pytest.warns(UserWarning, match="Duplicate"):
                archive.writestr(PLACES.stem + ".shp", "duplicate")
        elif bad_member != "symlink":
            archive.writestr(bad_member, "unsafe")
    with pytest.raises(ValueError):
        extract_layer(source_zip, PLACES, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_corrupt_cache_preserved(tmp_path):
    bundle = tmp_path / PLACES.stem / PLACES.version
    bundle.mkdir(parents=True)
    archive = bundle / (PLACES.stem + ".zip")
    archive.write_bytes(b"corrupt")
    (bundle / "receipt.json").write_text("{}")
    with pytest.raises(ValueError, match="corrupt cache"):
        acquire(PLACES, tmp_path, offline=True)
    assert archive.read_bytes() == b"corrupt"


def test_download_timeout_leaves_no_partial_release(tmp_path, monkeypatch):
    def timeout(url, *, stream, timeout):
        assert url == PLACES.url and stream and all(t > 0 for t in timeout)
        raise requests.Timeout("test timeout")

    monkeypatch.setattr(requests, "get", timeout)
    with pytest.raises(RuntimeError, match="Download failed"):
        acquire(PLACES, tmp_path, offline=False)
    assert not (tmp_path / PLACES.stem / PLACES.version).exists()
