import { test, expect } from "./fixtures/auth";

test("copy and rename preserve literal destination names", async ({
  authPage,
  page,
}) => {
  await authPage.goto();
  await authPage.loginAs();
  await expect(page).toHaveURL(/\/files\/$/);

  const result = await page.evaluate(async () => {
    const modulePath = "/src/api/files.ts";
    const files = await import(/* @vite-ignore */ modulePath);
    const source = "/files/sample-files/sample.txt";
    const copiedName = "test-copy+a%2Fb 100%.txt";
    const movedName = "test-move+a%2Fb 100%.txt";
    const copied = "/files/" + encodeURIComponent(copiedName);
    const moved = "/files/" + encodeURIComponent(movedName);
    try {
      const original = await files.fetch(source);
      await files.copy([{ from: source, to: copied }]);
      const copy = await files.fetch(copied);
      await files.move([{ from: copied, to: moved }]);
      const renamed = await files.fetch(moved);
      return {
        original: original.content,
        copy,
        renamed,
        copiedName,
        movedName,
      };
    } finally {
      await Promise.allSettled([files.remove(copied), files.remove(moved)]);
    }
  });

  expect(result.copy.name).toBe(result.copiedName);
  expect(result.renamed.name).toBe(result.movedName);
  expect(result.copy.content).toBe(result.original);
  expect(result.renamed.content).toBe(result.original);
});
