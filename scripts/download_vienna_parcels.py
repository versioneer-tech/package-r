#!/usr/bin/env python3
# Copyright 2026, Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Build the Vienna field-parcel STAC GeoParquet from FTW HTTP ranges."""

import argparse
import gzip
import io
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import requests
import shapely
from pyproj import CRS, Transformer
from requests.adapters import HTTPAdapter
from shapely.geometry import MultiPolygon, shape
from stac_geoparquet import arrow as stac_arrow
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "tests/data/vienna-parcels/catalog.parquet"
BOUNDARY = ROOT / "scripts/fixtures/vienna-boundary.geojson.gz"
SOURCE = "https://data.source.coop/ftw/harmonized-field-data/at"
YEARS = range(2015, 2027)
LICENSE = "CC-BY-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
BBOX_FIELDS = ("xmin", "ymin", "xmax", "ymax")
ATTRIBUTES = (
    "crop:code", "crop:name", "hcat:code", "hcat:name", "hcat:name_en",
    "determination:datetime", "metrics:area",
)


class HTTPRangeFile(io.RawIOBase):
    """Expose a public object to PyArrow without a full-GET fallback."""

    def __init__(self, session, url):
        super().__init__()
        self.session = session
        self.url = url
        self.position = 0
        self.size = None
        self.etag = None
        self.transferred = 0
        self.tail = self.fetch("-8")

    def fetch(self, byte_range):
        headers = {"Range": f"bytes={byte_range}", "Accept-Encoding": "identity"}
        if self.etag:
            headers["If-Match"] = self.etag
        with self.session.get(self.url, headers=headers, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()
            span = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
            if response.status_code != 206 or not span:
                raise OSError(f"Server did not honor byte range {byte_range} on {self.url}")
            start, end, size = map(int, span.groups())
            expected = f"{size - 8}-{size - 1}" if byte_range == "-8" else byte_range
            etag = response.headers.get("ETag")
            if f"{start}-{end}" != expected or not etag or etag.startswith("W/") or (
                self.size is not None and (size != self.size or etag != self.etag)
            ):
                raise OSError(f"Inconsistent range or object version on {self.url}")
            length = end - start + 1
            data = response.raw.read(length + 1)
            if len(data) != length:
                raise OSError(f"Incorrect body length for byte range {byte_range} on {self.url}")
        self.size, self.etag = size, etag
        self.transferred += length
        return data

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        origin = {io.SEEK_SET: 0, io.SEEK_CUR: self.position, io.SEEK_END: self.size}
        position = origin[whence] + offset
        if position < 0:
            raise ValueError("Negative seek position")
        self.position = position
        return position

    def read(self, size=-1):
        start = self.position
        if start >= self.size or size == 0:
            return b""
        end = self.size if size < 0 else min(start + size, self.size)
        if start == 0 and end == self.size:
            raise OSError(f"Refusing a whole-object read on {self.url}")
        if start >= self.size - len(self.tail):
            data = self.tail[start - self.size + len(self.tail):end - self.size + len(self.tail)]
        else:
            data = self.fetch(f"{start}-{end - 1}")
        self.position = end
        return data


def load_boundary():
    with gzip.open(BOUNDARY, "rt", encoding="utf-8") as source:
        features = json.load(source)["features"]
    return shapely.union_all([shape(feature["geometry"]) for feature in features])


def overlapping_groups(metadata, covering, bounds):
    columns = {metadata.schema.column(i).path: i for i in range(metadata.num_columns)}
    indices = [columns[".".join(covering[key])] for key in BBOX_FIELDS]
    west, south, east, north = bounds
    for i in range(metadata.num_row_groups):
        group = metadata.row_group(i)
        stats = [group.column(column).statistics for column in indices]
        if not all(stat and stat.has_min_max for stat in stats):
            yield i
            continue
        xmin, ymin, xmax, ymax = stats
        if xmin.min <= east and ymin.min <= north and xmax.max >= west and ymax.max >= south:
            yield i


def overlapping_rows(table, covering, bounds):
    def coordinates(key):
        column, *fields = covering[key]
        values = table[column].combine_chunks()
        for field in fields:
            values = values.field(field)
        return values.to_numpy(zero_copy_only=False)

    west, south, east, north = bounds
    xmin, ymin, xmax, ymax = [coordinates(key) for key in BBOX_FIELDS]
    outside = (xmin > east) | (ymin > north) | (xmax < west) | (ymax < south)
    return np.flatnonzero(~outside)


def polygonal_part(geometry):
    if geometry.geom_type in {"Polygon", "MultiPolygon"}:
        return geometry
    if geometry.geom_type == "GeometryCollection":
        polygons = []
        for part in geometry.geoms:
            polygons.extend(shapely.get_parts(polygonal_part(part)))
        return MultiPolygon([polygon for polygon in polygons if not polygon.is_empty])
    return MultiPolygon()


def parcel_items(parquet, year, boundary, asset):
    metadata = parquet.metadata
    geo = json.loads(metadata.metadata[b"geo"])
    geometry = geo["primary_column"]
    geo_column = geo["columns"][geometry]
    source_crs = CRS.from_json_dict(geo_column["crs"])
    covering = geo_column["covering"]["bbox"]
    bbox_columns = sorted({covering[key][0] for key in BBOX_FIELDS})
    projection = Transformer.from_crs("OGC:CRS84", source_crs, always_xy=True)
    bounds = projection.transform_bounds(*boundary.bounds)
    to_lonlat = Transformer.from_crs(source_crs, "OGC:CRS84", always_xy=True)
    groups = list(overlapping_groups(metadata, covering, bounds))
    start = datetime(year, 1, 1, tzinfo=timezone.utc)
    end = datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    links = [
        {"rel": "license", "href": LICENSE_URL},
        {"rel": "derived_from", "href": f"{SOURCE}/year={year}/at-{year}.json"},
    ]
    items = []
    for group in groups:
        boxes = parquet.read_row_group(group, columns=bbox_columns)
        rows = overlapping_rows(boxes, covering, bounds)
        if not len(rows):
            continue
        candidates = parquet.read_row_group(group, columns=["id", geometry, *ATTRIBUTES]).take(rows)
        parcels = shapely.from_wkb(candidates[geometry].to_numpy())
        parcels = shapely.transform(parcels, to_lonlat.transform, interleaved=False)
        parcels = shapely.make_valid(parcels)
        selected = shapely.intersects(boundary, parcels)
        candidates = candidates.filter(selected).drop([geometry])
        clipped = shapely.intersection(parcels[selected], boundary)
        for row, parcel in zip(candidates.to_pylist(), clipped, strict=True):
            parcel = polygonal_part(parcel)
            if parcel.is_empty or parcel.area == 0:
                continue
            item_id = str(row.pop("id"))
            row["ftw:source_area"] = row.pop("metrics:area")
            items.append({
                "type": "Feature", "stac_version": "1.1.0", "stac_extensions": [],
                "id": item_id, "collection": str(year),
                "geometry": shapely.to_wkb(shapely.orient_polygons(parcel)), "bbox": list(parcel.bounds),
                "properties": {**row, "datetime": None, "start_datetime": start,
                               "end_datetime": end, "license": LICENSE},
                "links": links, "assets": {"parcels": asset},
            })
    return items, len(groups)


def extract_year(year, boundary, asset):
    url = f"{SOURCE}/year={year}/at-{year}.parquet"
    with requests.Session() as session:
        session.trust_env = False
        retries = Retry(total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retries))
        with HTTPRangeFile(session, url) as remote:
            parquet = pq.ParquetFile(remote, pre_buffer=True)
            items, groups = parcel_items(parquet, year, boundary, asset)
            if not items or remote.transferred >= remote.size:
                raise RuntimeError(f"Expected a non-empty subset of the {year} source")
            if any(item["id"] in {"", "None"} for item in items) or len({item["id"] for item in items}) != len(items):
                raise RuntimeError(f"Missing or duplicate parcel ID in {year}")
            print(f"{year}: {len(items):,} parcels, {groups}/{parquet.num_row_groups} row groups, "
                  f"{remote.transferred:,}/{remote.size:,} bytes", flush=True)
            return sorted(items, key=lambda item: item["id"]), remote.transferred, remote.size


def collection(year, items):
    west, south, east, north = np.array([item["bbox"] for item in items]).T
    providers = [{"name": "Agrarmarkt Austria", "roles": ["producer"]}]
    if year <= 2017:
        providers.append({"name": "European Commission, Joint Research Centre — EuroCropsV2",
                          "roles": ["producer"]})
    providers.append({"name": "City of Vienna Open Government Data", "roles": ["producer"],
                      "url": "https://data.wien.gv.at/daten/geo"})
    return {
        "type": "Collection", "stac_version": "1.1.0", "id": str(year), "title": str(year),
        "description": f"Vienna field parcels clipped from the {year} FTW edition.",
        "license": LICENSE,
        "extent": {
            "spatial": {"bbox": [[west.min(), south.min(), east.max(), north.max()]]},
            "temporal": {"interval": [[f"{year}-01-01T00:00:00Z", f"{year}-12-31T23:59:59Z"]]},
        },
        "providers": providers,
        "links": items[0]["links"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    boundary = load_boundary()
    asset = {"href": "./" + quote(args.output.name), "type": "application/vnd.apache.parquet",
             "title": "Vienna parcel dataset", "roles": ["data"]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda year: extract_year(year, boundary, asset), YEARS))

    collections = {str(year): collection(year, items) for year, (items, _, _) in zip(YEARS, results, strict=True)}
    table = stac_arrow.parse_stac_items_to_arrow(item for items, _, _ in results for item in items).read_all()
    # Keep each edition in its own row group so readers can skip other years.
    batches = []
    offset = 0
    for items, _, _ in results:
        batches.extend(table.slice(offset, len(items)).to_batches())
        offset += len(items)
    reader = pa.RecordBatchReader.from_batches(table.schema, batches)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=args.output.parent, suffix=".parquet", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        stac_arrow.to_parquet(reader, temporary, collections=collections, compression="zstd")
        temporary.chmod(0o644)
        os.replace(temporary, args.output)
    finally:
        temporary.unlink(missing_ok=True)

    count = sum(len(items) for items, _, _ in results)
    transferred = sum(transferred for _, transferred, _ in results)
    size = sum(size for _, _, size in results)
    print(f"Wrote {count:,} parcels to {args.output} ({args.output.stat().st_size:,} bytes).")
    print(f"Transferred {transferred:,} of {size:,} upstream bytes ({transferred / size:.2%}).")


if __name__ == "__main__":
    main()
