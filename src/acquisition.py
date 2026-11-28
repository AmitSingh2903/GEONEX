"""Fetch and verify the two pinned, public Natural Earth releases."""

import hashlib
import json
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests


@dataclass(frozen=True)
class Source:
    stem: str
    version: str
    sha256: str
    page: str

    @property
    def url(self):
        return f"https://naturalearth.s3.amazonaws.com/{self.version}/10m_cultural/{self.stem}.zip"


PLACES = Source(
    "ne_10m_populated_places", "5.1.2",
    "cd149186f03d2603e0410da399b980a4357d0ac32d3a2305a49ed3dffcc41d7b",
    "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-populated-places/",
)
BOUNDARIES = Source(
    "ne_10m_admin_0_countries", "5.1.1",
    "ce1ac7036499a0edd641fbc093cd209a98f96a49d2eca8480aaacad35138a7f6",
    "https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-0-countries/",
)
DOWNLOAD_LIMIT = 32 * 1024 * 1024
EXTRACT_LIMIT = 128 * 1024 * 1024


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def acquire(source: Source, raw: Path, offline: bool):
    directory = raw / source.stem / source.version
    archive = directory / f"{source.stem}.zip"
    receipt = directory / "receipt.json"
    if not directory.exists():
        if offline:
            raise ValueError(f"Offline cache missing: {archive}")
        directory.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
            bundle = Path(temp) / "bundle"
            bundle.mkdir()
            payload = bundle / archive.name
            try:
                with requests.get(source.url, stream=True, timeout=(10, 60)) as response:
                    response.raise_for_status()
                    with payload.open("xb") as output:
                        for block in response.iter_content(256 * 1024):
                            if output.tell() + len(block) > DOWNLOAD_LIMIT:
                                raise ValueError(f"Download exceeds size limit: {source.url}")
                            output.write(block)
                    last_modified = response.headers.get("Last-Modified")
            except requests.RequestException as exc:
                raise RuntimeError(f"Download failed for {source.url}: {exc}") from exc
            if sha256_file(payload) != source.sha256:
                raise ValueError(f"Downloaded SHA-256 mismatch: {source.url}")
            metadata = {
                "publisher": "Natural Earth", "scale": "1:10,000,000", "url": source.url,
                "source_page": source.page, "version": source.version, "sha256": source.sha256,
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "http_last_modified": last_modified, "archive_bytes": payload.stat().st_size,
            }
            (bundle / receipt.name).write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
            try:
                bundle.rename(directory)
            except OSError:
                if not directory.is_dir():  # Another process may have published the same release.
                    raise
    if not archive.is_file() or not receipt.is_file() or sha256_file(archive) != source.sha256:
        raise ValueError(f"Incomplete or corrupt cache; preserve and move it aside to refetch: {directory}")
    metadata = json.loads(receipt.read_text(encoding="utf-8"))
    expected = {
        "url": source.url, "version": source.version, "sha256": source.sha256,
        "archive_bytes": archive.stat().st_size,
    }
    if not isinstance(metadata, dict) or any(metadata.get(k) != v for k, v in expected.items()):
        raise ValueError(f"Cache receipt does not match pinned source: {receipt}")
    try:
        retrieved = datetime.fromisoformat(metadata["retrieved_at_utc"])
        if retrieved.utcoffset() is None:
            raise ValueError("missing UTC offset")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid retrieval time in cache receipt: {receipt}") from exc
    return archive, metadata


def extract_layer(archive: Path, source: Source, destination: Path):
    """Extract only fixed-name regular shapefile components into a new directory."""
    sidecars = {source.stem + ext for ext in (".shp", ".shx", ".dbf", ".cpg", ".prj")}
    version_file = source.stem + ".VERSION.txt"
    required = sidecars | {version_file}
    allowed = required | {source.stem + ".README.html"}
    with zipfile.ZipFile(archive) as zipped:
        members = zipped.infolist()
        names = {info.filename for info in members}
        if len(names) != len(members) or names - allowed or not required.issubset(names):
            raise ValueError(f"Unexpected or missing ZIP members: {archive.name}")
        if sum(info.file_size for info in members) > EXTRACT_LIMIT:
            raise ValueError(f"ZIP exceeds extraction limit: {archive.name}")
        for info in members:
            file_type = stat.S_IFMT(info.external_attr >> 16)
            if file_type not in (0, stat.S_IFREG) or info.flag_bits & 1:
                raise ValueError(f"Non-regular or encrypted ZIP member: {info.filename}")
        if zipped.read(version_file).decode("ascii").strip() != source.version:
            raise ValueError(f"Version in ZIP does not match {source.version}: {archive.name}")
        destination.mkdir()
        for name in sorted(sidecars):
            with zipped.open(name) as member, (destination / name).open("xb") as output:
                shutil.copyfileobj(member, output)
    return destination / f"{source.stem}.shp"
