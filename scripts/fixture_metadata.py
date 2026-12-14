"""Keep STAC fixture sizes and checksums tied to the local asset bytes."""

import argparse
import hashlib
import os
from pathlib import Path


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
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    assets = table.column("assets").to_pylist()
    changed = False
    for item_assets in assets:
        changed |= update_asset_metadata(item_assets, path.parent)
    if not changed:
        return False

    table = table.set_column(table.schema.get_field_index("assets"), "assets", pa.array(assets))
    temporary = path.with_suffix(".working.parquet")
    try:
        pq.write_table(table, temporary)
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
