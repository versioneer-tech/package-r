import { expect, test, type Locator, type Page } from "@playwright/test";
import { AuthPage } from "./fixtures/auth";

async function login(page: Page) {
  const auth = new AuthPage(page);
  await auth.goto();
  await auth.loginAs();
  await expect(page).toHaveURL(/\/files\/$/);
}

async function expectPreviewLayout(viewer: Locator, name: string) {
  await expect(viewer).toBeVisible();
  const header = viewer.locator("header");
  const path = viewer.locator(".breadcrumbs");
  await expect(header.locator("title")).toHaveText(name);
  await expect(path).toContainText(name);
  await expect(header.getByRole("button")).toHaveCount(1);
  await expect(
    header.getByRole("button", { name: "Close", exact: true })
  ).toBeVisible();
  const headerBox = await header.boundingBox();
  const pathBox = await path.boundingBox();
  expect(pathBox!.y).toBeGreaterThanOrEqual(headerBox!.y + headerBox!.height);
}

for (const type of ["audio", "video"] as const) {
  test(`${type} keeps its playback controls within the shared layout`, async ({
    page,
  }) => {
    await login(page);
    let body: Buffer;
    if (type === "audio") {
      body = Buffer.alloc(16044);
      body.write("RIFF", 0);
      body.writeUInt32LE(body.length - 8, 4);
      body.write("WAVEfmt ", 8);
      body.writeUInt32LE(16, 16);
      body.writeUInt16LE(1, 20);
      body.writeUInt16LE(1, 22);
      body.writeUInt32LE(8000, 24);
      body.writeUInt32LE(16000, 28);
      body.writeUInt16LE(2, 32);
      body.writeUInt16LE(16, 34);
      body.write("data", 36);
      body.writeUInt32LE(body.length - 44, 40);
    } else {
      const bytes = await page.evaluate(async () => {
        const canvas = document.createElement("canvas");
        canvas.width = 160;
        canvas.height = 90;
        canvas.getContext("2d")!.fillRect(0, 0, 160, 90);
        const stream = canvas.captureStream(10);
        const recorder = new MediaRecorder(stream, {
          mimeType: "video/webm;codecs=vp8",
        });
        const chunks: Blob[] = [];
        recorder.ondataavailable = (event) => chunks.push(event.data);
        const stopped = new Promise<void>((resolve) => {
          recorder.onstop = () => resolve();
        });
        recorder.start();
        await new Promise((resolve) => setTimeout(resolve, 300));
        recorder.stop();
        await stopped;
        stream.getTracks().forEach((track) => track.stop());
        return Array.from(new Uint8Array(await new Blob(chunks).arrayBuffer()));
      });
      body = Buffer.from(bytes);
    }
    const extension = type === "audio" ? ".wav" : ".webm";
    const name = `test-preview${extension}`;
    const objectURL = new URL(`/test-preview-object${extension}`, page.url())
      .href;
    await page.route(objectURL, (route) =>
      route.fulfill({
        body,
        contentType: type === "audio" ? "audio/wav" : "video/webm",
      })
    );
    await page.route(
      (url) => url.pathname === `/api/resources/${name}`,
      (route) =>
        route.fulfill({
          json: {
            name,
            path: `/${name}`,
            extension,
            type,
            isDir: false,
            presignedURL: objectURL,
          },
        })
    );
    await page.goto(`/files/${name}`);
    const viewer = page.locator("#previewer");
    await expectPreviewLayout(viewer, name);
    const media = viewer.locator(type).first();
    await expect
      .poll(() =>
        media.evaluate((element) => (element as HTMLMediaElement).readyState)
      )
      .toBeGreaterThanOrEqual(1);
    if (type === "video") {
      await viewer
        .getByRole("button", { name: "Play Video", exact: true })
        .click();
    } else await media.click();
    await media.evaluate((element) => (element as HTMLMediaElement).play());
    await expect
      .poll(() =>
        media.evaluate((element) => (element as HTMLMediaElement).currentTime)
      )
      .toBeGreaterThan(0);
    await page.setViewportSize({ width: 390, height: 844 });
    await expectPreviewLayout(viewer, name);
    await expect(media).toBeVisible();
  });
}

for (const [name, content] of [
  ["sample.jpg", ".image-ex-img-ready"],
  ["sample.png", ".image-ex-img-ready"],
  ["sample.pdf", "object.pdf"],
  ["sample.tif", "canvas[data-rendered='true']"],
  ["sample.parquet", "tbody tr"],
]) {
  test(`${name} keeps the path and content below a preview-only header`, async ({
    page,
  }) => {
    await login(page);
    await page.goto(`/files/sample-files/${name}`);
    const viewer = page.locator(".file-view-layout");
    await expectPreviewLayout(viewer, name);
    await expect(viewer.locator(content).first()).toBeVisible({
      timeout: 30_000,
    });
    for (const theme of ["light", "dark"]) {
      await page.evaluate((value) => {
        document.documentElement.className = value;
      }, theme);
      expect(
        await viewer.evaluate((element) => {
          const probe = document.createElement("div");
          probe.style.background = "var(--background)";
          element.append(probe);
          const matches =
            getComputedStyle(element).backgroundColor ===
            getComputedStyle(probe).backgroundColor;
          probe.remove();
          return matches;
        })
      ).toBe(true);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await expectPreviewLayout(viewer, name);
    await expect(viewer.locator(content).first()).toBeVisible();
    await viewer.getByRole("button", { name: "Close", exact: true }).click();
    await expect(page).toHaveURL(/\/files\/sample-files\/$/);
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.getByLabel(name, { exact: true }).click();
    await expect(
      page.getByRole("button", { name: "Info", exact: true })
    ).toBeVisible();
  });
}

test("image navigation replaces the content and keeps the header visible", async ({
  page,
}) => {
  await login(page);
  await page.goto("/files/sample-files/sample.jpg");
  await expect(page.locator(".image-ex-img-ready")).toBeVisible();
  const firstSource = await page
    .locator(".image-ex-img-ready")
    .getAttribute("src");
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL(/\/sample.pdf$/);
  await expect(page.locator("object.pdf")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL(/\/sample.png$/);
  await expect(page.locator(".image-ex-img-ready")).toBeVisible();
  await expect(page.locator(".image-ex-img-ready")).not.toHaveAttribute(
    "src",
    firstSource!
  );
  await page.waitForTimeout(2000);
  await expectPreviewLayout(page.locator("#previewer"), "sample.png");
});

for (const [name, content] of [
  ["sample.txt", "[data-testid='text-viewer']"],
  ["sample.json", "[data-testid='text-viewer']"],
  ["sample.md", "[data-testid='markdown-viewer']"],
]) {
  test(`public ${name} uses the same read-only layout`, async ({ page }) => {
    await page.goto(`/share/sample-share/${name}`);
    const viewer = page.locator("#text-viewer-container");
    await expectPreviewLayout(viewer, name);
    await expect(viewer.locator(content)).toBeVisible();
    await expect(page.locator("#save-button, .ace_editor")).toHaveCount(0);
  });
}

test("immutable text is a preview even for a user with modify permission", async ({
  page,
}) => {
  await login(page);
  await page.route(
    (url) => url.pathname === "/api/resources/immutable.xml",
    (route) =>
      route.fulfill({
        json: {
          name: "immutable.xml",
          path: "/immutable.xml",
          extension: ".xml",
          type: "textImmutable",
          content: "<root>Read only</root>",
          isDir: false,
        },
      })
  );
  await page.goto("/files/immutable.xml");
  await expectPreviewLayout(
    page.locator("#text-viewer-container"),
    "immutable.xml"
  );
  await expect(page.getByTestId("text-viewer")).toHaveText(
    "<root>Read only</root>"
  );
  await expect(page.locator("#save-button, .ace_editor")).toHaveCount(0);
});

test("only the editor exposes Save and keeps unsaved changes until saved", async ({
  page,
}) => {
  await login(page);
  let saved = "";
  await page.route(
    (url) => url.pathname === "/api/resources/editable.xml",
    async (route) => {
      if (route.request().method() === "PUT") {
        saved = route.request().postData() ?? "";
        await route.fulfill({ status: 200, body: "" });
      } else
        await route.fulfill({
          json: {
            name: "editable.xml",
            path: "/editable.xml",
            extension: ".xml",
            type: "text",
            content: "<root>Original</root>",
            isDir: false,
          },
        });
    }
  );
  await page.goto("/files/editable.xml");
  const editor = page.locator("#editor-container");
  await expect(editor.locator(".breadcrumbs")).toContainText("editable.xml");
  await expect(editor.locator("header").getByRole("button")).toHaveCount(2);
  await page.locator("#editor .ace_content").click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.insertText("<root>Changed</root>");
  await editor.getByRole("button", { name: "Close", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Discard", exact: true })
  ).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect.poll(() => saved).toContain("Changed");
  await editor.getByRole("button", { name: "Close", exact: true }).click();
  await expect(page).toHaveURL(/\/files\/$/);
});
