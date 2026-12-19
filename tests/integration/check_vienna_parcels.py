# Copyright 2026, Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check the Vienna fixture and its publication through packageR and rclone."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import requests
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from download_vienna_parcels import load_boundary

YEARS = {str(year) for year in range(2015, 2027)}


def href(document, rel):
    return next(link["href"] for link in document["links"] if link["rel"] == rel)


def read_fixture(path):
    table = pq.read_table(path, columns=["id", "collection", "geometry"])
    ids, years = table["id"].to_pylist(), table["collection"].to_pylist()
    assert set(years) == YEARS, "Parcel rows must cover all twelve editions"
    assert len(set(zip(years, ids))) == table.num_rows, "Parcel IDs must be unique within an edition"
    metadata = json.loads(table.schema.metadata[b"stac-geoparquet"])
    assert set(metadata["collections"]) == YEARS, "Missing embedded STAC Collections"

    geometries = shapely.from_wkb(table["geometry"].to_numpy())
    assert shapely.is_valid(geometries).all() and (shapely.area(geometries) > 0).all()
    # Allow sub-millimeter rounding at vertices created by boundary intersections.
    boundary = load_boundary().buffer(1e-10)
    shapely.prepare(boundary)
    assert shapely.covers(boundary, geometries).all(), "Parcel geometry extends outside Vienna"
    return Counter(years), dict(zip(zip(years, ids), shapely.bounds(geometries)))


def check_publication(session, root_url, path, counts, bounds):
    def get(url):
        response = session.get(url, timeout=30)
        response.raise_for_status()
        return response.json()

    root = get(root_url)
    assert root["type"] == "Catalog"
    index = get(href(root, "data"))
    collections = {value["id"]: value for value in index["collections"]}
    assert set(collections) == YEARS
    assert {href(value, "self") for value in collections.values()} == {
        link["href"] for link in root["links"] if link["rel"] == "child"
    }

    for year in (min(YEARS), max(YEARS)):
        collection_url = href(collections[year], "self")
        collection = get(collection_url)
        assert collection["id"] == collection["title"] == year
        interval, = collection["extent"]["temporal"]["interval"]
        assert [value[:4] for value in interval] == [year, year]
        page = get(href(collection, "items") + "?limit=2")
        next_page = get(href(page, "next"))
        assert page["numberMatched"] == next_page["numberMatched"] == counts[year]
        assert page["numberReturned"] == next_page["numberReturned"] == 2
        features = page["features"] + next_page["features"]
        assert len({feature["id"] for feature in features}) == 4
        for feature in features:
            assert feature["collection"] == year
            np.testing.assert_allclose(feature["bbox"], bounds[year, feature["id"]], rtol=0, atol=1e-10)
        item = get(href(features[0], "self"))
        assert item == features[0] and href(item, "collection") == collection_url

    with path.open("rb") as source:
        source.seek(-8, 2)
        tail = source.read()
    with session.get(item["assets"]["parcels"]["href"], headers={"Range": "bytes=-8"},
                     stream=True, timeout=10) as response:
        assert response.status_code == 206, "The parcel asset must support range reads"
        assert response.headers["Content-Range"].endswith(f"/{path.stat().st_size}")
        assert response.content == tail, "The parcel asset must resolve to the fixture"


if __name__ == "__main__":
    catalog_url, fixture_path = sys.argv[1:]
    fixture = Path(fixture_path)
    parcel_counts, parcel_bounds = read_fixture(fixture)
    with requests.Session() as client:
        client.trust_env = False
        check_publication(client, catalog_url, fixture, parcel_counts, parcel_bounds)
