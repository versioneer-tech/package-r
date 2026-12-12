import type { AsyncBuffer } from "hyparquet";
import {
  PARQUET_TRANSFER_LIMIT,
  type ParquetErrorCode,
} from "./parquetPreview";
import { isCompatiblePartialResponse } from "./rangeResponse";

const MAX_RANGE = 16 * 1024 * 1024;
const MAX_CACHE = 16 * 1024 * 1024;

export class ParquetPreviewError extends Error {
  constructor(public readonly code: ParquetErrorCode) {
    super(code);
  }
}

export class ParquetRangeBuffer implements AsyncBuffer {
  private readonly cache = new Map<string, ArrayBuffer>();
  private readonly pending = new Map<string, Promise<ArrayBuffer>>();
  private cacheSize = 0;
  private reserved = 0;
  private active = 0;
  private readonly queue: Array<() => void> = [];
  private validator: string | null = null;
  private controller = new AbortController();
  private downloaded = 0;
  private draining: Promise<unknown> = Promise.resolve();

  constructor(
    private readonly url: string,
    public readonly byteLength: number,
    private readonly onData: (bytes: number) => void
  ) {
    if (!Number.isSafeInteger(byteLength) || byteLength < 12) {
      throw new ParquetPreviewError("format");
    }
  }

  cancel() {
    const pending = [...this.pending.values()];
    this.controller.abort();
    this.controller = new AbortController();
    this.pending.clear();
    this.draining = Promise.allSettled([this.draining, ...pending]);
    return this.draining;
  }

  slice(start: number, end = this.byteLength): Promise<ArrayBuffer> {
    if (start < 0) start += this.byteLength;
    if (end < 0) end += this.byteLength;
    if (
      !Number.isSafeInteger(start) ||
      !Number.isSafeInteger(end) ||
      start < 0 ||
      end > this.byteLength ||
      end <= start
    ) {
      return Promise.reject(new ParquetPreviewError("format"));
    }
    const key = `${start}:${end}`;
    const cached = this.cache.get(key);
    if (cached) return Promise.resolve(cached);
    const existing = this.pending.get(key);
    if (existing) return existing;
    const signal = this.controller.signal;
    const result = this.read(start, end, signal).then((data) => {
      if (this.cache.has(key)) return this.cache.get(key)!;
      while (this.cacheSize + data.byteLength > MAX_CACHE && this.cache.size) {
        const oldest = this.cache.keys().next().value!;
        this.cacheSize -= this.cache.get(oldest)!.byteLength;
        this.cache.delete(oldest);
      }
      this.cache.set(key, data);
      this.cacheSize += data.byteLength;
      return data;
    });
    this.pending.set(key, result);
    void result
      .finally(() => {
        if (this.pending.get(key) === result) this.pending.delete(key);
      })
      .catch(() => undefined);
    return result;
  }

  private async read(start: number, end: number, signal: AbortSignal) {
    const length = end - start;
    if (length > MAX_RANGE || this.reserved + length > PARQUET_TRANSFER_LIMIT) {
      throw new ParquetPreviewError("limit");
    }
    this.reserved += length;
    if (this.active >= 4) {
      await new Promise<void>((resolve) => this.queue.push(resolve));
    } else this.active++;
    let received = 0;
    try {
      signal.throwIfAborted();
      const response = await fetch(this.url, {
        headers: { Range: `bytes=${start}-${end - 1}` },
        cache: "no-store",
        credentials: "omit",
        referrerPolicy: "no-referrer",
        signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
      });
      const fail = async (code: ParquetErrorCode): Promise<never> => {
        await response.body?.cancel();
        throw new ParquetPreviewError(code);
      };
      if ([401, 403].includes(response.status)) return await fail("access");
      const contentRange = response.headers.get("content-range");
      const contentLength = response.headers.get("content-length");
      const partial = isCompatiblePartialResponse(
        response,
        start,
        end - 1,
        this.byteLength
      );
      const complete =
        start === 0 && end === this.byteLength && response.status === 200;
      if (
        !response.body ||
        (!partial && !complete && response.status !== 206) ||
        (contentLength !== null && Number(contentLength) !== length) ||
        (contentRange !== null &&
          contentRange !== `bytes ${start}-${end - 1}/${this.byteLength}`)
      ) {
        return await fail(response.ok ? "range" : "network");
      }
      const validator =
        response.headers.get("etag") ?? response.headers.get("last-modified");
      if (
        this.validator !== null &&
        validator !== null &&
        validator !== this.validator
      ) {
        return await fail("range");
      }
      this.validator ??= validator;
      const data = new Uint8Array(length);
      const reader = response.body.getReader();
      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          received += value.byteLength;
          this.downloaded += value.byteLength;
          this.onData(this.downloaded);
          if (received > length) {
            await reader.cancel();
            throw new ParquetPreviewError("range");
          }
          data.set(value, received - value.byteLength);
        }
      } finally {
        reader.releaseLock();
      }
      if (received !== length) throw new ParquetPreviewError("range");
      return data.buffer;
    } catch (error) {
      if (
        error instanceof TypeError ||
        (error instanceof DOMException && error.name === "TimeoutError")
      ) {
        throw new ParquetPreviewError("network");
      }
      throw error;
    } finally {
      this.reserved -= length - received;
      const next = this.queue.shift();
      if (next) next();
      else this.active--;
    }
  }
}
