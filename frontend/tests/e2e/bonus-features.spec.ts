import { expect, test } from "@playwright/test";
import path from "path";

const SHOTS = path.resolve(__dirname, "../../public-screenshots");

test.describe("Phase 6 Bonus Features — Weather, Time, Voice Controls & Personalization", () => {
  test("live context card, voice composer controls, and personalization settings", async ({
    page,
  }) => {
    test.setTimeout(60_000);
    const email = `bonus_${Date.now()}@example.com`;
    await page.goto("/signup");
    await page.getByLabel("Full name").fill("Ananya Rao");
    await page.getByLabel("City").selectOption("Bengaluru");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel(/Password/).fill("BonusSafe#2026");
    await page.getByRole("button", { name: "Vegetarian" }).click();
    await page.getByLabel(/Default budget/).fill("600");
    await page.getByRole("button", { name: /Create account & open Genie/i }).click();
    await expect(page).toHaveURL(/\/chat/);

    // Voice record button & Auto-speak toggle render and toggle cleanly
    await expect(page.getByRole("button", { name: /Record voice message/i })).toBeVisible();
    const autoSpeakBtn = page.getByRole("button", { name: /Auto-speak:/i });
    await expect(autoSpeakBtn).toHaveText(/Off/);
    await autoSpeakBtn.click();
    await expect(autoSpeakBtn).toHaveText(/On/);

    // Live weather / meal context card loads on /browse
    await page.goto("/browse");
    const ctxSection = page.getByRole("region", { name: /Live weather and meal context/i });
    await expect(ctxSection).toBeVisible({ timeout: 15_000 });
    await page.screenshot({ path: path.join(SHOTS, "10-browse-context-desktop.png") });

    // Personalization toggle + timezone + clear memory controls on /profile
    await page.goto("/profile");
    await expect(page.getByRole("heading", { name: /Personalization & order memory/i })).toBeVisible();
    const memBtn = page.getByRole("button", { name: /Memory:/i });
    await expect(memBtn).toHaveText(/Enabled/);
    await memBtn.click();
    await expect(memBtn).toHaveText(/Off/);
    await expect(page.getByText(/Preference memory is paused/i)).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS, "12-profile-memory-desktop.png"), fullPage: true });

    // Mobile screenshot of /chat showing voice button + compact context card
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/chat");
    await expect(page.getByRole("button", { name: /Record voice message/i })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS, "11-chat-voice-mobile.png") });
  });
});
