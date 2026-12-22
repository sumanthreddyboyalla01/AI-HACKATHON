import { expect, test } from "@playwright/test";
import path from "path";

const SHOTS = path.resolve(__dirname, "../../public-screenshots/phase7");

const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "mobile", width: 390, height: 844 },
] as const;

async function waitReady(page: import("@playwright/test").Page) {
  await page.waitForLoadState("networkidle", { timeout: 3_000 }).catch(() => {});
  await page
    .waitForFunction(
      () =>
        Array.from(document.querySelectorAll("img"))
          .filter((img) => img.getBoundingClientRect().top < window.innerHeight + 100)
          .every((img) => img.complete && img.naturalWidth > 0),
      { timeout: 10_000 },
    )
    .catch(() => {});
  // Check zero horizontal overflow
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 2,
  );
  expect(overflow).toBe(false);
}

test.describe("Phase 7 Visual Regression — Desktop / Tablet / Mobile", () => {
  test("primary pages and bonus features render cleanly without overflow or failed requests", async ({
    page,
  }) => {
    test.setTimeout(150_000);
    const consoleErrors: string[] = [];
    const failedReqs: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("response", (res) => {
      if (res.status() >= 500) failedReqs.push(`${res.status()} ${res.url()}`);
    });

    // Public landing + MCP guide across all 3 viewports
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await waitReady(page);
    await page.screenshot({ path: path.join(SHOTS, "landing-desktop.png"), fullPage: true });

    await page.goto("/mcp-guide");
    await waitReady(page);
    await page.screenshot({ path: path.join(SHOTS, "mcp-guide-desktop.png"), fullPage: true });

    // Authenticated user journey
    const email = `vis7_${Date.now()}@example.com`;
    await page.goto("/signup");
    await page.getByLabel("Full name").fill("Kiran Mehta");
    await page.getByLabel("City").selectOption("Bengaluru");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel(/Password/).fill("VisualSafe#2026");
    await page.getByRole("button", { name: "Vegetarian" }).click();
    await page.getByRole("button", { name: "Peanut" }).click();
    await page.getByLabel(/Default budget/).fill("800");
    await page.getByRole("button", { name: /Create account & open Genie/i }).click();
    await expect(page).toHaveURL(/\/chat/);
    await expect(page.getByText(/Vegetarian/)).toBeVisible();

    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });

      await page.goto("/chat");
      await waitReady(page);
      await expect(page.getByRole("button", { name: /Record voice message/i })).toBeVisible();
      await page.screenshot({ path: path.join(SHOTS, `chat-${vp.name}.png`) });

      await page.goto("/browse");
      await expect(page.getByText(/Showing \d+ of \d+ eligible restaurants/)).toBeVisible();
      await expect(page.getByRole("region", { name: /Live weather and meal context/i })).toBeVisible({
        timeout: 15_000,
      });
      await waitReady(page);
      await page.screenshot({ path: path.join(SHOTS, `browse-${vp.name}.png`) });

      await page.goto("/groups");
      await expect(page.getByRole("heading", { name: "Group orders" })).toBeVisible();
      await waitReady(page);
      await page.screenshot({ path: path.join(SHOTS, `groups-${vp.name}.png`) });

      await page.goto("/profile");
      await expect(page.getByRole("heading", { name: /Personalization & order memory/i })).toBeVisible();
      await waitReady(page);
      await page.screenshot({ path: path.join(SHOTS, `profile-${vp.name}.png`) });
    }

    // Create a group order and capture desktop + mobile hydrated view
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/groups");
    await page.getByLabel("Session title").fill("Phase 7 Team Dinner");
    await page.getByLabel(/Total group budget/).fill("1200");
    await page.getByRole("button", { name: "Create group order" }).click();
    await expect(page).toHaveURL(/\/groups\/[0-9a-f-]+/);
    await expect(page.getByText(/Participants \(1\)/)).toBeVisible();
    await expect(page.getByRole("button", { name: /^Add$/ }).first()).toBeVisible();
    await waitReady(page);
    await page.screenshot({ path: path.join(SHOTS, "group-detail-desktop.png") });

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByText(/Participants \(1\)/)).toBeVisible();
    await waitReady(page);
    await page.screenshot({ path: path.join(SHOTS, "group-detail-mobile.png") });

    expect(failedReqs, `5xx responses detected: ${failedReqs.join(", ")}`).toEqual([]);
    // Allow zero unexpected severe console errors
    const realErrs = consoleErrors.filter((e) => !e.includes("favicon"));
    expect(realErrs, `Console errors: ${realErrs.join(" | ")}`).toEqual([]);
  });
});
