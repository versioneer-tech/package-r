"""Render each Vienna observation with the Manhattan notebook's color formula."""

import argparse
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import numpy
import pyarrow.parquet as pq
import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.shutil import copy as copy_raster
from rasterio.vrt import WarpedVRT
import stac_geoparquet.arrow

from fixture_metadata import normalize_item

ROOT = Path(__file__).resolve().parents[1] / "tests/data"
SOURCE_CATALOG = ROOT / "vienna-s2l2a-26/vienna-s2l2a-26.parquet"
OUTPUT_DIR = ROOT / "vienna-s2l2a-26-enhanced"
CATALOG_NAME = "vienna-s2l2a-26-enhanced.parquet"
BANDS = ("red", "green", "blue")
COLOR_FORMULA = "Gamma RGB 1.5 Sigmoidal RGB 6 0.3 Saturation 1"
NOTEBOOK_URL = "https://sentinel-hub.github.io/titiler-openeo/notebooks/manhattan/"


def enhance_rgb(reflectance):
    # Reflectance 0–1 corresponds to the notebook's mosaic values 0–10000.
    display = numpy.trunc(numpy.clip(reflectance, 0, 1) * 255).astype("uint8")
    # TiTiler converts back to uint8 after each color operation.
    gamma = (display.astype("float64") / 255) ** (1 / 1.5)
    display = (gamma * 255).astype("uint8")
    lower = 1 / (1 + numpy.exp(6 * 0.3))
    upper = 1 / (1 + numpy.exp(6 * (0.3 - 1)))
    sigmoid = 1 / (1 + numpy.exp(6 * (0.3 - display.astype("float64") / 255)))
    contrast = (sigmoid - lower) / (upper - lower)
    # Saturation 1 is neutral; no color-space conversion is needed.
    return numpy.clip(contrast * 255, 0, 255).astype("uint8")


def write_enhanced_cog(item, source_root, output_root, cloud_threshold=50):
    if not 0 <= cloud_threshold <= 100:
        raise ValueError("cloud threshold must be between 0 and 100 percent")
    inputs = {name: item["assets"][name] for name in (*BANDS, "cloud")}
    signature = hashlib.sha256(json.dumps(
        {"inputs": inputs, "cloud_threshold": cloud_threshold, "formula": COLOR_FORMULA,
         "source": NOTEBOOK_URL,
         "version": 1}, sort_keys=True,
    ).encode()).hexdigest()
    destination = output_root / item["id"] / "rgb.tif"
    if destination.is_file():
        with rasterio.open(destination) as source:
            if source.tags().get("source_signature") == signature:
                return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".working.tif")
    converted = destination.with_suffix(".working.cog.tif")
    try:
        with ExitStack() as stack:
            bands = [stack.enter_context(rasterio.open(source_root / inputs[name]["href"]))
                     for name in BANDS]
            reference = bands[0]
            grid = {"crs": reference.crs, "transform": reference.transform,
                    "width": reference.width, "height": reference.height}
            for band in bands[1:]:
                if (band.crs != reference.crs or band.transform != reference.transform
                        or band.shape != reference.shape):
                    raise ValueError("RGB source bands do not use the same grid")
            cloud_source = stack.enter_context(rasterio.open(source_root / inputs["cloud"]["href"]))
            # Zero is a valid clear-sky probability, even in upstream CLD files.
            cloud = stack.enter_context(WarpedVRT(
                cloud_source, **grid, src_nodata=255, nodata=255,
                resampling=Resampling.nearest,
            ))
            calibration = [inputs[name]["raster:bands"][0] for name in BANDS]
            with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(
                temporary, "w", driver="GTiff", **grid, count=3, dtype="uint8",
                tiled=True, blockxsize=512, blockysize=512,
                compress="DEFLATE", photometric="RGB",
            ) as target:
                target.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
                target.update_tags(source_signature=signature, color_formula=COLOR_FORMULA,
                                   color_formula_source=NOTEBOOK_URL,
                                   cloud_probability_threshold=cloud_threshold, source_id=item["id"])
                for _, window in target.block_windows(1):
                    data = numpy.ma.stack([band.read(1, window=window, masked=True) for band in bands])
                    valid = ~numpy.ma.getmaskarray(data).any(axis=0)
                    probabilities = cloud.read(1, window=window, masked=True)
                    valid &= ~numpy.ma.getmaskarray(probabilities)
                    valid &= probabilities.filled(255) < cloud_threshold
                    reflectance = data.filled(0).astype("float64")
                    for index, parameters in enumerate(calibration):
                        reflectance[index] *= parameters["scale"]
                        reflectance[index] += parameters.get("offset", 0)
                    valid &= numpy.isfinite(reflectance).all(axis=0)
                    reflectance[:, ~valid] = 0
                    target.write(enhance_rgb(reflectance), window=window)
                    # Preserve valid black pixels separately from missing data.
                    target.write_mask(valid.astype("uint8") * 255, window=window)
            copy_raster(temporary, converted, driver="COG", blocksize=512,
                        compress="DEFLATE", overview_resampling="AVERAGE")
        os.replace(converted, destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)
        converted.unlink(missing_ok=True)


def build_catalog(source_catalog=SOURCE_CATALOG, output_root=OUTPUT_DIR, cloud_threshold=50):
    items = list(stac_geoparquet.arrow.stac_table_to_items(pq.read_table(source_catalog)))
    enhanced_items = []
    for source in items:
        path = write_enhanced_cog(source, source_catalog.parent, output_root, cloud_threshold)
        item = deepcopy(source)
        item["assets"] = {"rgb": {
            "href": path.relative_to(output_root).as_posix(),
            "type": "image/tiff; application=geotiff; profile=cloud-optimized",
            "title": "Vienna enhanced RGB", "roles": ["visual"],
            "description": "RGB from calibrated surface reflectance 0-1, scaled to 0-255 and truncated, "
                           f"then {COLOR_FORMULA}. Each observation is processed separately. "
                           f"Exclude pixels with cloud probability >= {cloud_threshold}% or missing "
                           "cloud/RGB data. Cloud probabilities use nearest-neighbor resampling. "
                           "The internal mask marks excluded pixels. Shadows and snow are not separately masked.",
        }}
        item["properties"].update({
            "processing:lineage": f"Input scene: {source['id']}. " + item["assets"]["rgb"]["description"]
                                  + f" Recipe: {NOTEBOOK_URL}",
            "processing:software": {"numpy": numpy.__version__, "rasterio": rasterio.__version__},
            "renders": {"rgb": {"title": "Enhanced true color", "assets": ["rgb"],
                                "rescale": [[0, 255], [0, 255], [0, 255]]}},
        })
        normalize_item(item, output_root)
        enhanced_items.append(item)
        print(f"Enhanced {source['id']}: {path}", flush=True)
    table = stac_geoparquet.arrow.parse_stac_items_to_arrow(enhanced_items)
    destination = output_root / CATALOG_NAME
    temporary = destination.with_suffix(".working.parquet")
    try:
        stac_geoparquet.arrow.to_parquet(table, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud-threshold", type=int, default=50,
                        help="Exclude cloud probabilities at or above this percent (default: 50).")
    arguments = parser.parse_args()
    build_catalog(cloud_threshold=arguments.cloud_threshold)
