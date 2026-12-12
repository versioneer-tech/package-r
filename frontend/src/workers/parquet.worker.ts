import {
  parquetMetadataAsync,
  parquetReadObjects,
  parquetSchema,
} from "hyparquet";
import { compressors } from "hyparquet-compressors";
import type { Geometry, Position } from "geojson";
import {
  formatParquetValue,
  PARQUET_DECODE_LIMIT,
  PARQUET_MAP_ROWS,
  PARQUET_PAGE_SIZE,
  type GeometryColumn,
  type ParquetSummary,
  type ParquetWorkerRequest,
  type ParquetWorkerResponse,
} from "../utils/parquetPreview";
import {
  ParquetPreviewError,
  ParquetRangeBuffer,
} from "../utils/parquetRangeBuffer";

type Metadata = Awaited<ReturnType<typeof parquetMetadataAsync>>;
interface GeoColumn {
  encoding?: string;
  crs?: {
    id?: { authority?: string; code?: string | number };
    name?: string;
  } | null;
}
interface GeoMetadata {
  primary_column?: string;
  columns?: Record<string, GeoColumn>;
}

let file: ParquetRangeBuffer;
let metadata: Metadata;
let summary: ParquetSummary;
let generation = 0;

function send(message: ParquetWorkerResponse) {
  postMessage(message);
}

function json(value: unknown) {
  const text = JSON.stringify(
    value,
    (_key, item) => (typeof item === "bigint" ? item.toString() : item),
    2
  );
  return text.slice(0, 65536) + (text.length > 65536 ? "\n…" : "");
}

function geometryColumns(geo: GeoMetadata): GeometryColumn[] {
  return Object.entries(geo.columns ?? {}).map(([name, column]) => {
    const id = column.crs?.id;
    const code = id ? `${id.authority}:${id.code}` : "";
    const geographic =
      column.crs === undefined || ["OGC:CRS84", "EPSG:4326"].includes(code);
    return {
      name,
      encoding: column.encoding ?? "",
      crs:
        column.crs === undefined
          ? "OGC:CRS84"
          : code || column.crs?.name || "—",
      mapSupported: column.encoding === "WKB" && geographic,
    };
  });
}

async function open(url: string, size: number): Promise<ParquetSummary> {
  file = new ParquetRangeBuffer(url, size, (bytes) =>
    send({ type: "progress", bytes })
  );
  const header = new DataView(await file.slice(0, 4));
  if (header.getUint32(0, true) !== 0x31524150)
    throw new ParquetPreviewError("format");
  const footer = new DataView(await file.slice(size - 8, size));
  if (footer.getUint32(0, true) > 4 * 1024 * 1024)
    throw new ParquetPreviewError("limit");
  metadata = await parquetMetadataAsync(file, {
    initialFetchSize: 8,
    geoparquet: false,
  });
  const rowCount = Number(metadata.num_rows);
  if (!Number.isSafeInteger(rowCount) || rowCount < 0)
    throw new ParquetPreviewError("format");
  let geo: GeoMetadata = {};
  try {
    const value = metadata.key_value_metadata?.find(
      (item) => item.key === "geo"
    )?.value;
    const parsed: unknown = value ? JSON.parse(value) : {};
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed))
      geo = parsed as GeoMetadata;
    if (
      geo.columns &&
      Object.values(geo.columns).some(
        (column) => !column || typeof column !== "object"
      )
    )
      geo = {};
  } catch {
    // Keep the table available when optional geometry metadata is invalid.
  }
  if (geo.columns) {
    metadata = await parquetMetadataAsync(file, { initialFetchSize: 8 });
  }
  const schema = parquetSchema(metadata);
  return {
    rows: rowCount,
    columns: schema.children.map(({ element }) => ({
      name: element.name,
      type: element.logical_type
        ? json(element.logical_type)
        : (element.converted_type ?? element.type ?? "STRUCT"),
    })),
    rowGroups: metadata.row_groups.length,
    compression: [
      ...new Set(
        metadata.row_groups.flatMap((group) =>
          group.columns.map((column) => column.meta_data?.codec ?? "—")
        )
      ),
    ],
    writer: metadata.created_by ?? "—",
    schema: json(metadata.schema),
    metadata: json(metadata.key_value_metadata ?? []),
    rowGroupMetadata: json(metadata.row_groups),
    geometryColumns: geometryColumns(geo),
    primaryGeometry: geo.primary_column,
  };
}

async function read(start: number, end: number, columns: string[]) {
  if (
    !metadata ||
    !Number.isSafeInteger(start) ||
    start < 0 ||
    !columns.length ||
    columns.length > 32 ||
    columns.some(
      (name) => !summary.columns.some((column) => column.name === name)
    )
  )
    throw new ParquetPreviewError("format");
  let offset = 0;
  let decoded = 0n;
  for (const group of metadata.row_groups) {
    const next = offset + Number(group.num_rows);
    if (offset < end && next > start) {
      for (const column of group.columns) {
        const chunk = column.meta_data;
        if (chunk && columns.includes(chunk.path_in_schema[0])) {
          decoded += BigInt(chunk.total_uncompressed_size);
        }
      }
    }
    offset = next;
  }
  if (decoded > BigInt(PARQUET_DECODE_LIMIT))
    throw new ParquetPreviewError("limit");
  if (start >= summary.rows) return [];
  return parquetReadObjects({
    file,
    metadata,
    compressors,
    columns,
    rowStart: start,
    rowEnd: Math.min(end, summary.rows),
    utf8: false,
  });
}

function mapGeometry(
  value: unknown,
  budget: { remaining: number }
): Geometry | null {
  if (!value || typeof value !== "object") return null;
  const geometry = value as Geometry;
  if (geometry.type === "GeometryCollection") {
    if (
      !Array.isArray(geometry.geometries) ||
      geometry.geometries.length > 1000
    )
      return null;
    const geometries = geometry.geometries.map((child) =>
      mapGeometry(child, budget)
    );
    if (geometries.some((child) => child === null)) return null;
    return { type: "GeometryCollection", geometries: geometries as Geometry[] };
  }
  const depths: Record<string, number> = {
    Point: 0,
    MultiPoint: 1,
    LineString: 1,
    MultiLineString: 2,
    Polygon: 2,
    MultiPolygon: 3,
  };
  const depth = depths[geometry.type];
  if (depth === undefined) return null;
  function valid(coordinates: unknown, level: number): boolean {
    if (!Array.isArray(coordinates) || !coordinates.length) return false;
    if (level > 0) return coordinates.every((part) => valid(part, level - 1));
    const [lon, lat] = coordinates as Position;
    return (
      --budget.remaining >= 0 &&
      coordinates.length >= 2 &&
      Number.isFinite(lon) &&
      Number.isFinite(lat) &&
      Math.abs(lon) <= 180 &&
      Math.abs(lat) <= 90
    );
  }
  return valid(geometry.coordinates, depth) ? geometry : null;
}

async function run(request: ParquetWorkerRequest) {
  const current = ++generation;
  await file?.cancel();
  if (current !== generation) return;
  if (request.type === "cancel") return;
  try {
    if (request.type === "open") {
      summary = await open(request.url, request.size);
      if (current === generation)
        send({ type: "ready", id: request.id, summary });
    } else if (request.type === "rows") {
      const rows = await read(
        request.start,
        request.start + PARQUET_PAGE_SIZE,
        request.columns
      );
      if (current === generation)
        send({
          type: "rows",
          id: request.id,
          rows: rows.map((row) =>
            request.columns.map((column) => formatParquetValue(row[column]))
          ),
        });
    } else {
      const column = summary.geometryColumns.find(
        (column) => column.name === request.column
      );
      if (!column?.mapSupported) throw new ParquetPreviewError("format");
      const rows = await read(0, PARQUET_MAP_ROWS, [request.column]);
      const data: Extract<ParquetWorkerResponse, { type: "map" }>["data"] = {
        type: "FeatureCollection",
        features: [],
      };
      const budget = { remaining: 100000 };
      rows.forEach((row, index) => {
        const geometry = mapGeometry(row[request.column], budget);
        if (geometry)
          data.features.push({
            type: "Feature",
            id: index + 1,
            properties: { row: index + 1 },
            geometry,
          });
      });
      if (current === generation)
        send({
          type: "map",
          id: request.id,
          data,
          sampled: rows.length,
          omitted: rows.length - data.features.length,
        });
    }
  } catch (error) {
    if (current !== generation) return;
    const code = error instanceof ParquetPreviewError ? error.code : "format";
    send({ type: "error", id: request.id, code });
  }
}

onmessage = (event: MessageEvent<ParquetWorkerRequest>) => {
  void run(event.data);
};
