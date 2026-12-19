"""Keep the Vienna STAC fixture tied to its cropped assets."""

import argparse
import hashlib
import os
from pathlib import Path

SENTINEL_LICENSE = "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice"


def prune_source_metadata(item: dict):
    # Full-tile statistics and processing records do not describe the crop.
    properties = item["properties"]
    assets = item["assets"]
    retained = {"datetime", "start_datetime", "end_datetime", "platform", "constellation", "instruments"}
    if set(assets) == {"rgb"} and "processing:lineage" in properties:
        retained.update({"processing:lineage", "processing:software", "renders"})
    item["properties"] = {
        key: value for key, value in properties.items()
        if key in retained
    }
    item["properties"].update({
        "license": "other",
        "description": "Contains modified Copernicus Sentinel data 2026.",
    })
    for asset in assets.values():
        asset.pop("license", None)
    if "vienna_boundary" in assets:
        assets["vienna_boundary"]["description"] = "City of Vienna Open Government Data."
        item["properties"]["description"] += (
            "\n\nThe Vienna administrative boundary is provided by the City of Vienna. "
            "[Data source](https://data.wien.gv.at/daten/geo), "
            "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)."
        )
    item.pop("collection", None)
    item["links"] = [{
        "rel": "license",
        "href": SENTINEL_LICENSE,
        "type": "application/pdf",
        "title": "Legal notice on the use of Copernicus Sentinel Data and Service Information",
    }]
    item["stac_extensions"] = [
        "https://stac-extensions.github.io/" + name + "/" + version + "/schema.json"
        for name, version in (("eo", "v1.1.0"), ("file", "v2.1.0"),
                              ("projection", "v2.0.0"), ("raster", "v1.1.0"))
    ]
    if "processing:lineage" in item["properties"]:
        item["stac_extensions"].append("https://stac-extensions.github.io/processing/v1.2.0/schema.json")
    if "renders" in item["properties"]:
        item["stac_extensions"].append("https://stac-extensions.github.io/render/v2.0.0/schema.json")


def repair_probability_nodata(path: Path):
    import numpy
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.shutil import copy as copy_raster
    from rasterio.warp import reproject

    with rasterio.open(path) as source:
        if source.nodata == 255:
            return
        data = source.read()
        profile = source.profile.copy()
        valid = numpy.zeros((source.height, source.width), dtype="uint8")
        with rasterio.open(path.parent / "red.tif") as reference:
            reproject(
                reference.read_masks(1), valid,
                src_transform=reference.transform, src_crs=reference.crs,
                dst_transform=source.transform, dst_crs=source.crs,
                resampling=Resampling.nearest,
            )
        data[:, valid == 0] = 255
        profile.update(nodata=255)

    temporary = path.with_suffix(".working.tif")
    output = path.with_suffix(".working.cog.tif")
    try:
        with rasterio.open(temporary, "w", **profile) as target:
            target.write(data)
        copy_raster(temporary, output, driver="COG", blocksize=512,
                    compress="DEFLATE", overview_resampling="NEAREST")
        os.replace(output, path)
    finally:
        temporary.unlink(missing_ok=True)
        output.unlink(missing_ok=True)


def normalize_item(item: dict, root: Path):
    import rasterio
    from rasterio.warp import transform_bounds

    if len(item["assets"]) > 1:
        item["assets"].pop("rgb", None)
    prune_source_metadata(item)
    mission, tile, *_ = item["id"].split("_")
    product = "Vienna enhanced RGB" if set(item["assets"]) == {"rgb"} else "Vienna crop"
    date = item["properties"]["datetime"][:10]
    item["properties"]["title"] = f"{product} · {date} · Sentinel-2{mission[-1]} · {tile.removeprefix('T')}"
    bounds = []
    for name, asset in item["assets"].items():
        path = root / asset["href"]
        if path.suffix != ".tif":
            if name == "vienna_boundary":
                asset["proj:code"] = "EPSG:4326"
            elif name in {"granule_metadata", "tileinfo_metadata", "product_metadata"}:
                asset["description"] = "Upstream metadata for the full source tile or product, before the Vienna crop."
            continue
        if name in {"cloud", "snow"}:
            repair_probability_nodata(path)
        with rasterio.open(path) as source:
            bounds.append(transform_bounds(source.crs, "EPSG:4326", *source.bounds, densify_pts=21))
            source_bands = asset.get("raster:bands", [])
            bands = []
            for index, dtype in enumerate(source.dtypes):
                band = {"data_type": dtype, "spatial_resolution": source.res[0]}
                if source.nodata is not None:
                    band["nodata"] = source.nodata
                if index < len(source_bands):
                    for key in ("scale", "offset"):
                        if key in source_bands[index]:
                            band[key] = source_bands[index][key]
                if name == "rgb" and set(item["assets"]) == {"rgb"}:
                    pixels = source.read(index + 1, masked=True)
                    count = pixels.count()
                    statistics = {"valid_percent": float(count * 100 / pixels.size)}
                    if count:
                        statistics.update(minimum=int(pixels.min()), maximum=int(pixels.max()))
                    band["statistics"] = statistics
                bands.append(band)
            asset.update({
                "proj:code": source.crs.to_string(),
                "proj:shape": [source.height, source.width],
                "proj:transform": list(source.transform)[:6],
                "gsd": source.res[0],
                "raster:bands": bands,
            })
        if name == "rgb":
            asset["eo:bands"] = [{"name": name, "common_name": name} for name in ("red", "green", "blue")]

    west = min(b[0] for b in bounds)
    south = min(b[1] for b in bounds)
    east = max(b[2] for b in bounds)
    north = max(b[3] for b in bounds)
    item["bbox"] = [west, south, east, north]
    item["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]],
    }
    update_asset_metadata(item["assets"], root)


def update_asset_metadata(assets: dict, root: Path) -> bool:
    changed = False
    for asset in assets.values():
        path = root / asset["href"]
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        metadata = {
            "file:size": path.stat().st_size,
            # STAC uses hexadecimal multihashes: SHA-256 code, length, digest.
            "file:checksum": "1220" + digest,
        }
        changed |= any(asset.get(key) != value for key, value in metadata.items())
        asset.update(metadata)
    return changed


def refresh_catalog(path: Path) -> bool:
    from copy import deepcopy

    import pyarrow.parquet as pq
    import stac_geoparquet.arrow

    table = pq.read_table(path)
    items = list(stac_geoparquet.arrow.stac_table_to_items(table))
    original = deepcopy(items)
    for item in items:
        normalize_item(item, path.parent)
    if items == original:
        return False

    table = stac_geoparquet.arrow.parse_stac_items_to_arrow(items)
    temporary = path.with_suffix(".working.parquet")
    try:
        stac_geoparquet.arrow.to_parquet(table, temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    arguments = parser.parse_args()
    refreshed = refresh_catalog(arguments.catalog)
    print("Fixture asset metadata " + ("refreshed." if refreshed else "is current."))
