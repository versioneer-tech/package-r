"""Create synthetic Parquet objects for browser range-read tests."""

import datetime
import json
from pathlib import Path
import random
import struct
import sys

import pyarrow as pa
import pyarrow.parquet as pq


destination = Path(sys.argv[1])
count = 1250
random_source = random.Random(12)
table = pa.table({
    "id": pa.array([9007199254740993 + index for index in range(count)], pa.int64()),
    "name": ["<img src=x onerror=alert(1)>" if index == 0 else f"Place {index + 1}" for index in range(count)],
    "details": [{"tags": ["park", "public"], "rank": index} for index in range(count)],
    "date": pa.array([datetime.date(2026, 1, 1)] * count, pa.date32()),
    "geometry": pa.array([struct.pack("<BIdd", 1, 1, 16.3 + index / 100000, 48.2) for index in range(count)], pa.binary()),
    "nullable": pa.array([None] * count, pa.string()),
    "active": [True] * count,
    "value": list(range(count)),
    "payload": pa.array([random_source.randbytes(1024) for _ in range(count)], pa.binary()),
})
geo = {"version": "1.1.0", "primary_column": "geometry", "columns": {
    "geometry": {"encoding": "WKB", "geometry_types": ["Point"]},
}}
table = table.replace_schema_metadata({"geo": json.dumps(geo)})
for codec in ("snappy", "gzip", "zstd"):
    pq.write_table(table, destination / f"preview-{codec}.parquet", compression=codec, row_group_size=100)
geo["columns"]["geometry"]["crs"] = None
pq.write_table(table.replace_schema_metadata({"geo": json.dumps(geo)}),
               destination / "unknown-crs.parquet")
pq.write_table(pa.table({"id": list(range(80)), "payload": ["x" * (1024 * 1024)] * 80}),
               destination / "large-column.parquet", compression="zstd", use_dictionary=False)
