import { expect, test } from "@playwright/test";

const API_KEY = process.env.E2E_API_KEY ?? "e2e-key";

test("search → entity → impact → curation accept", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", (msg) => msg.type() === "error" && consoleErrors.push(msg.text()));
  test.info().annotations.push({ type: "console-errors", description: () => consoleErrors.join("\n") } as never);

  // wait for hydration: clicking before React attaches handlers does nothing
  await page.goto("/", { waitUntil: "networkidle" });
  await page.getByLabel("search").fill("research software");
  await page.getByLabel("mode").selectOption("bm25");
  await page.getByRole("button", { name: "Search" }).click();
  const first = page.getByTestId("results").getByRole("link").first();
  await expect(first, `console errors: ${consoleErrors.join(" | ")}`).toBeVisible({ timeout: 15_000 });
  await first.click();

  await expect(page.getByTestId("entity-title")).toBeVisible();
  await expect(page.getByTestId("graph")).toBeVisible();
  await page.getByTestId("impact-link").click();
  await expect(page.getByTestId("impact-count")).toContainText("affected entities");

  await page.goto("/curation", { waitUntil: "networkidle" });
  await page.getByLabel("api key").fill(API_KEY);
  const table = page.getByTestId("curation-table");
  await expect(table.getByRole("button", { name: "Accept" }).first()).toBeVisible();
  await table.getByRole("button", { name: "Accept" }).first().click();
  await expect(page.getByTestId("curation-message")).toContainText("accepted");
});
