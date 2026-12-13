import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { AuthPage } from "./fixtures/auth";

let server: Server;
let directory: string;
let origin: string;
const objects = new Map<string, Buffer>();
const reads: Array<{ name: string; range?: string; bytes: number }> = [];
const blockedReads = new Map<string, Promise<void>>();

test.beforeAll(async () => {
  directory = mkdtempSync(path.join(tmpdir(), "package-r-parquet-"));
  execFileSync(
    "uv",
    [
      "run",
      "--locked",
      "--only-group",
      "test",
      "python",
      "frontend/tests/fixtures/parquet.py",
      directory,
    ],
    { cwd: path.resolve(import.meta.dirname, "../..") }
  );
  for (const name of [
    "preview-snappy.parquet",
    "preview-gzip.parquet",
    "preview-zstd.parquet",
    "unknown-crs.parquet",
    "large-column.parquet",
  ]) {
    objects.set(name, readFileSync(path.join(directory, name)));
  }
  server = createServer(async (request, response) => {
    const name = new URL(request.url!, "http://127.0.0.1").pathname.slice(1);
    await blockedReads.get(name);
    const body = objects.get(name) ?? objects.get("preview-snappy.parquet")!;
    response.setHeader("Access-Control-Allow-Origin", "*");
    response.setHeader(
      "Access-Control-Expose-Headers",
      "Content-Range, Content-Length, ETag"
    );
    response.setHeader("ETag", '"test-preview-v1"');
    const range = request.headers.range;
    if (name === "expired.parquet") {
      response.writeHead(403);
      response.end();
      return;
    }
    if (name === "whole.parquet" || !range) {
      reads.push({ name, range, bytes: body.length });
      response.writeHead(200, { "Content-Length": body.length });
      response.end(body);
      return;
    }
    const match = /^bytes=(\d+)-(\d+)$/.exec(range);
    if (!match) {
      response.writeHead(416);
      response.end();
      return;
    }
    const start = Number(match[1]);
    const end = Number(match[2]);
    const chunk = body.subarray(start, end + 1);
    reads.push({ name, range, bytes: chunk.length });
    response.writeHead(name === "compat.parquet" ? 200 : 206, {
      "Content-Length": chunk.length,
      "Content-Range": `bytes ${start}-${end}/${body.length}`,
    });
    response.end(chunk);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string")
    throw new Error("object server unavailable");
  origin = `http://127.0.0.1:${address.port}`;
});

test.afterAll(async () => {
  if (server) {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
  if (directory) rmSync(directory, { recursive: true, force: true });
});

async function open(page: Page, name: string, publicShare = false) {
  if (!publicShare) {
    const auth = new AuthPage(page);
    await auth.goto();
    await auth.loginAs();
    await expect(page).toHaveURL(/\/files\/$/);
  }
  const file = objects.get(name) ?? objects.get("preview-snappy.parquet")!;
  await page.route(
    (url) =>
      url.pathname ===
      (publicShare
        ? `/api/public/share/test-parquet/${name}`
        : `/api/resources/${name}`),
    async (route) => {
      if (
        new URL(route.request().url()).searchParams.get("presign") === "true"
      ) {
        await route.fulfill({
          json: { presignedURL: `${origin}/preview-snappy.parquet` },
        });
      } else
        await route.fulfill({
          json: {
            name,
            path: `/${name}`,
            type: "parquet",
            isDir: false,
            size: file.length,
            extension: path.extname(name),
            modified: "2026-01-01T00:00:00Z",
            presignedURL: `${origin}/${name}`,
          },
        });
    }
  );
  await page.goto(
    publicShare ? `/share/test-parquet/${name}` : `/files/${name}`
  );
}

for (const codec of ["snappy", "gzip", "zstd"]) {
  test(`previews ${codec} through bounded ranges and preserves values`, async ({
    page,
  }) => {
    const name = `preview-${codec}.parquet`;
    const first = reads.length;
    await open(page, name, codec === "gzip");
    const viewer = page.locator("#parquet-viewer");
    await expect(
      viewer.getByRole("cell", { name: "9007199254740993", exact: true })
    ).toBeVisible({ timeout: 30_000 });
    await expect(
      viewer.getByRole("cell", {
        name: "<img src=x onerror=alert(1)>",
        exact: true,
      })
    ).toBeVisible();
    await expect(viewer.locator("tbody img")).toHaveCount(0);
    const requests = reads.slice(first).filter((read) => read.name === name);
    expect(requests.length).toBeGreaterThan(2);
    expect(
      requests.every((read) => /^bytes=\d+-\d+$/.test(read.range ?? ""))
    ).toBe(true);
    expect(requests.reduce((sum, read) => sum + read.bytes, 0)).toBeLessThan(
      objects.get(name)!.length / 4
    );
    await viewer.getByRole("button", { name: "Next", exact: true }).click();
    await expect(
      viewer.getByRole("cell", { name: "9007199254741093", exact: true })
    ).toBeVisible();
    await viewer.getByRole("tab", { name: "Schema and metadata" }).click();
    await expect(viewer.getByRole("tabpanel")).toContainText(
      codec.toUpperCase()
    );
    if (codec === "gzip")
      await expect(
        viewer.getByRole("button", { name: "Download", exact: true })
      ).toHaveCount(0);
  });
}

test("shows loading until the file or next page is ready", async ({ page }) => {
  const name = "loading.parquet";
  let release = () => {};
  function hold() {
    blockedReads.set(name, new Promise<void>((resolve) => (release = resolve)));
  }
  hold();
  const viewer = page.locator("#parquet-viewer");
  try {
    await open(page, name, true);
    const loading = viewer.getByRole("status");
    await expect(loading).toContainText("Loading...");
    blockedReads.delete(name);
    release();
    await expect(
      viewer.getByRole("cell", { name: "9007199254740993", exact: true })
    ).toBeVisible();
    hold();
    await viewer.getByRole("button", { name: "Next", exact: true }).click();
    await expect(loading).toContainText("Loading...");
    await expect(viewer.getByRole("table")).toHaveCount(0);
  } finally {
    blockedReads.delete(name);
    release();
  }
  await expect(
    viewer.getByRole("cell", { name: "9007199254741093", exact: true })
  ).toBeVisible();
});

test("previews Parquet with the production worker security policy", async ({
  page,
  browserName,
}) => {
  if (browserName === "chromium") {
    // The intercepted worker must read the loopback object server.
    await page.context().grantPermissions(["local-network-access"], {
      origin: new URL(test.info().project.use.baseURL!).origin,
    });
  }
  // Exclude Vite's development module loader from the production policy check.
  const { build } = await import("vite");
  const result = await build({
    configFile: false,
    logLevel: "silent",
    build: {
      write: false,
      minify: false,
      lib: {
        entry: path.resolve(
          import.meta.dirname,
          "../src/workers/parquet.worker.ts"
        ),
        formats: ["es"],
      },
    },
  });
  const bundle = Array.isArray(result) ? result[0] : result;
  if (!("output" in bundle)) throw new Error("worker bundle unavailable");
  const worker = bundle.output.find((output) => output.type === "chunk");
  if (!worker) throw new Error("worker chunk unavailable");
  await page.route("**/src/workers/parquet.worker.ts*", (route) =>
    route.fulfill({
      body: worker.code,
      contentType: "application/javascript",
      headers: {
        "content-security-policy":
          "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src http: https:;",
      },
    })
  );
  await open(page, "preview-snappy.parquet");
  await expect(
    page.getByRole("cell", { name: "9007199254740993", exact: true })
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("maps a bounded sample and links a selected feature to its table row", async ({
  page,
}) => {
  await open(page, "preview-snappy.parquet");
  await expect(
    page.getByRole("cell", { name: "9007199254740993", exact: true })
  ).toBeVisible();
  const mapWorker = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      /\/maplibre-gl-worker(?:-[^/]+)?\.mjs$/.test(url.pathname) &&
      !url.searchParams.has("url")
    );
  });
  await page.getByRole("tab", { name: "Map sample" }).click();
  expect((await mapWorker).ok()).toBe(true);
  await expect(page.getByRole("tabpanel")).toContainText(
    "First 1,000 rows: 1,000 geometries shown"
  );
  const canvas = page.locator(".parquet-map canvas");
  await expect(canvas).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  const showRow = page.getByRole("button", { name: "Show in table" });
  await expect(async () => {
    await canvas.click();
    await expect(showRow).toBeVisible();
  }).toPass();
  const selected = Number(
    (await page.locator(".selection").innerText()).match(/\d+/)![0]
  );
  await showRow.click();
  await expect(
    page.getByRole("cell", {
      name: String(9007199254740993n + BigInt(selected - 1)),
      exact: true,
    })
  ).toBeVisible();
});

test("keeps the table available for an unknown geometry CRS", async ({
  page,
}) => {
  await open(page, "unknown-crs.parquet", true);
  const firstValue = page.getByRole("cell", {
    name: "9007199254740993",
    exact: true,
  });
  await expect(firstValue).toBeVisible();
  await page.getByRole("tab", { name: "Map sample", exact: true }).click();
  await expect(page.getByRole("tabpanel")).toContainText(
    "unknown or unsupported coordinate reference system"
  );
  await expect(page.locator(".parquet-map canvas")).toHaveCount(0);
  await page.getByRole("tab", { name: "Data", exact: true }).click();
  await expect(firstValue).toBeVisible();
});

test("rejects an ignored range without consuming the whole object", async ({
  page,
}) => {
  const first = reads.length;
  await open(page, "whole.parquet");
  await expect(page.getByRole("alert")).toContainText(
    "did not return the requested bytes"
  );
  expect(
    reads.slice(first).filter((read) => read.name === "whole.parquet")
  ).toHaveLength(1);
  await expect(page.getByTestId("parquet-transfer")).toContainText(
    "Downloaded 0"
  );
});

test("keeps metadata available when a column exceeds the decode limit", async ({
  page,
}) => {
  await open(page, "large-column.parquet");
  const viewer = page.locator("#parquet-viewer");
  const error = viewer.getByRole("alert");
  await expect(error).toContainText(
    "Select fewer columns or view the schema and metadata"
  );
  await expect(
    error.getByRole("heading", {
      name: "Preview is not available for this file.",
      exact: true,
    })
  ).toBeVisible();
  await page.getByRole("tab", { name: "Schema and metadata" }).click();
  await expect(page.getByRole("tabpanel")).toContainText("payload");
  await expect(page.getByRole("tab", { name: "Map sample" })).toHaveCount(0);
  await page.getByRole("tab", { name: "Data", exact: true }).click();
  await viewer.locator(".columns > summary").click();
  await viewer.getByRole("checkbox", { name: "id", exact: true }).uncheck();
  await expect(error).toBeVisible();
  await viewer
    .getByRole("checkbox", { name: "payload", exact: true })
    .uncheck();
  await expect(viewer).toContainText("Select a column to view the data.");
  await expect(error).toHaveCount(0);
  await viewer.getByRole("checkbox", { name: "id", exact: true }).check();
  await expect(
    viewer.getByRole("cell", { name: "0", exact: true })
  ).toBeVisible();
  await expect(error).toHaveCount(0);
});

test("keeps the table available when the map cannot start", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const getContext = HTMLCanvasElement.prototype.getContext;
    Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
      value(contextId: string, ...args: unknown[]) {
        if (["webgl", "webgl2", "experimental-webgl"].includes(contextId))
          return null;
        return Reflect.apply(getContext, this, [contextId, ...args]);
      },
    });
  });
  await open(page, "preview-snappy.parquet", true);
  await page.getByRole("tab", { name: "Map sample", exact: true }).click();
  const error = page.getByRole("alert");
  await expect(
    error.getByRole("heading", {
      name: "Map preview is not available.",
      exact: true,
    })
  ).toBeVisible();
  await page.getByRole("tab", { name: "Data", exact: true }).click();
  await expect(
    page.getByRole("cell", { name: "9007199254740993", exact: true })
  ).toBeVisible();
});

test("supports bounded partial responses labelled 200 and refreshes an expired URL", async ({
  page,
}) => {
  await open(page, "compat.parquet");
  await expect(
    page.getByRole("cell", { name: "9007199254740993", exact: true })
  ).toBeVisible();
  await open(page, "expired.parquet");
  await expect(
    page.getByRole("cell", { name: "9007199254740993", exact: true })
  ).toBeVisible();
});
