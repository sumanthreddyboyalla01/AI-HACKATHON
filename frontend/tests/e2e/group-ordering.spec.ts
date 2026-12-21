import { expect, test } from "@playwright/test";
import path from "path";

const SHOTS = path.resolve(__dirname, "../../public-screenshots");

async function signup(page: import("@playwright/test").Page, name: string, email: string, diet = "Vegetarian") {
  await page.goto("/signup");
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("City").selectOption("Bengaluru");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/Password/).fill("GroupSafe#2026");
  await page.getByRole("button", { name: diet }).click();
  await page.getByLabel(/Default budget/).fill("1500");
  await page.getByRole("button", { name: /Create account & open Genie/i }).click();
  await expect(page).toHaveURL(/\/chat/);
}

test.describe("Phase 6 Stage D — 3-Context Collaborative Group Ordering", () => {
  test("host + two independent guests collaborate live over SSE with strict isolation", async ({
    browser,
  }) => {
    test.setTimeout(120_000);
    const stamp = Date.now();
    const hostCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const g1Ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const g2Ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });

    const hostPage = await hostCtx.newPage();
    const g1Page = await g1Ctx.newPage();
    const g2Page = await g2Ctx.newPage();

    try {
      await Promise.all([
        signup(hostPage, "Aarav Host", `host_${stamp}@example.com`, "Vegetarian"),
        signup(g1Page, "Maya Guest", `g1_${stamp}@example.com`, "Non-veg"),
        signup(g2Page, "Rohan Jain", `g2_${stamp}@example.com`, "Jain"),
      ]);

      // Host creates group order
      await hostPage.goto("/groups");
      await hostPage.getByLabel("Session title").fill("Friday Team Lunch");
      await hostPage.getByLabel(/Total group budget/).fill("1500");
      await hostPage.getByRole("button", { name: "Create group order" }).click();
      await expect(hostPage).toHaveURL(/\/groups\/[0-9a-f-]+/);
      await expect(hostPage.getByText(/Shareable invite link/i)).toBeVisible();

      const inviteUrl = (await hostPage.locator("p.font-mono.text-\\[var\\(--ink-secondary\\)\\]").textContent())?.trim();
      expect(inviteUrl).toContain("/groups/join/grp_");

      // Both guests join via shareable invite URL in parallel independent browser sessions
      await g1Page.goto(inviteUrl!);
      await g1Page.getByLabel("Display name").fill("Maya");
      await g1Page.getByRole("button", { name: "Join group session" }).click();
      await expect(g1Page).toHaveURL(/\/groups\/[0-9a-f-]+/);

      await g2Page.goto(inviteUrl!);
      await g2Page.getByLabel("Display name").fill("Rohan");
      await g2Page.getByRole("button", { name: "Join group session" }).click();
      await expect(g2Page).toHaveURL(/\/groups\/[0-9a-f-]+/);

      // Host sees all 3 participants live
      await expect(hostPage.getByText(/Participants \(3\)/)).toBeVisible({ timeout: 15_000 });

      // Host adds first safe dish -> locks restaurant
      await hostPage.getByRole("button", { name: /^Add$/ }).first().click();
      await expect(hostPage.getByText(/Added by Aarav Host/i)).toBeVisible();

      // Guest 1 adds a safe dish from the same restaurant
      await g1Page.reload();
      await g1Page.getByRole("button", { name: /^Add$/ }).first().click();
      await expect(g1Page.getByText(/Added by Maya/i)).toBeVisible();

      // Host sees both contributions & captures desktop screenshot
      await hostPage.reload();
      await expect(hostPage.getByText(/Added by Maya/i)).toBeVisible();
      await hostPage.screenshot({ path: path.join(SHOTS, "08-groups-desktop.png"), fullPage: true });

      // Guest 2 mobile view does NOT show host-only lock/checkout/revoke controls
      await g2Page.reload();
      await expect(g2Page.getByText(/Participants \(3\)/)).toBeVisible({ timeout: 15_000 });
      await expect(g2Page.getByRole("button", { name: /Lock & preview checkout/i })).toHaveCount(0);
      await expect(g2Page.getByRole("button", { name: /Revoke invite/i })).toHaveCount(0);
      await g2Page.screenshot({ path: path.join(SHOTS, "09-groups-mobile.png"), fullPage: true });

      // Host locks & previews checkout, then explicitly places group order
      await hostPage.getByRole("button", { name: /Lock & preview checkout/i }).click();
      await expect(hostPage.getByText(/Host approval required/i)).toBeVisible();
      await hostPage.getByRole("button", { name: /Confirm & place group order/i }).click();
      await expect(hostPage).toHaveURL(/\/orders\/[0-9a-f-]+/);

      // Guest 1 never sees a private Track order link to host's order
      await g1Page.reload();
      await expect(g1Page.getByRole("link", { name: /Track order/i })).toHaveCount(0);
    } finally {
      await Promise.all([hostCtx.close(), g1Ctx.close(), g2Ctx.close()]);
    }
  });
});
