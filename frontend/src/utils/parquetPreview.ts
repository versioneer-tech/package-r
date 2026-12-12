import type { FeatureCollection, Geometry } from "geojson";

export const PARQUET_PAGE_SIZE = 100;
export const PARQUET_MAP_ROWS = 1000;
export const PARQUET_TRANSFER_LIMIT = 64 * 1024 * 1024;
export const PARQUET_DECODE_LIMIT = 64 * 1024 * 1024;

export type ParquetErrorCode =
  "network" | "access" | "range" | "limit" | "format";

export interface ParquetColumn {
  name: string;
  type: string;
}

export interface GeometryColumn {
  name: string;
  encoding: string;
  crs: string;
  mapSupported: boolean;
}

export interface ParquetSummary {
  rows: number;
  columns: ParquetColumn[];
  rowGroups: number;
  compression: string[];
  writer: string;
  schema: string;
  metadata: string;
  rowGroupMetadata: string;
  geometryColumns: GeometryColumn[];
  primaryGeometry?: string;
}

export interface ParquetCell {
  text: string;
  detail?: string;
}

export type ParquetWorkerRequest =
  | { type: "cancel"; id: number }
  | { type: "open"; id: number; url: string; size: number }
  | { type: "rows"; id: number; start: number; columns: string[] }
  | { type: "map"; id: number; column: string };

export type ParquetWorkerResponse =
  | { type: "progress"; bytes: number }
  | { type: "ready"; id: number; summary: ParquetSummary }
  | { type: "rows"; id: number; rows: ParquetCell[][] }
  | {
      type: "map";
      id: number;
      data: FeatureCollection<Geometry, { row: number }>;
      sampled: number;
      omitted: number;
    }
  | { type: "error"; id: number; code: ParquetErrorCode };

export function formatParquetValue(value: unknown): ParquetCell {
  if (value === null || value === undefined) return { text: "null" };
  if (value instanceof Date) return { text: value.toISOString() };
  if (value instanceof Uint8Array) {
    const hex = Array.from(value.subarray(0, 256), (byte) =>
      byte.toString(16).padStart(2, "0")
    ).join(" ");
    return { text: `${value.byteLength} bytes`, detail: hex };
  }
  const detail =
    typeof value === "object"
      ? JSON.stringify(value, (_key, item) =>
          typeof item === "bigint" ? item.toString() : item
        )
      : String(value);
  if (typeof value !== "object" && detail.length <= 120)
    return { text: detail };
  const text = Array.isArray(value)
    ? `[${value.length}]`
    : typeof value === "object"
      ? "{…}"
      : `${detail.slice(0, 120)}…`;
  return {
    text,
    detail: detail.slice(0, 8192) + (detail.length > 8192 ? "…" : ""),
  };
}
