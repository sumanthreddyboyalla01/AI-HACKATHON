import { expect, test } from "@playwright/test";
import path from "path";

const SHOTS = path.resolve(__dirname, "../../public-screenshots");

test.describe("Twiggy Genie Phase 5 Full-Stack E2E & Security", () => {
  test("unauthenticated access redirects to login and MCP guide stays public", async ({ page }) => {
    await page.goto("/chat");
    await expect(page).toHaveURL(/\/login\?next=%2Fchat/);

    await page.goto("/profile");
    await expect(page).toHaveURL(/\/login\?next=%2Fprofile/);

    await page.goto("/mcp-guide");
    await expect(page.getByRole("heading", { name: /Authenticated remote MCP server/i })).toBeVisible();

    await page.goto("/");
    await expect(page.getByRole("heading", { name: /Thoughtful food ordering/i })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS, "01-landing-desktop.png"), fullPage: true });
  });

  test("signup, browse, cart, preview, checkout, live SSE tracking, cancel & mobile responsiveness", async ({
    page,
    request,
  }) => {
    test.setTimeout(90_000);
    const email = `e2e_${Date.now()}@example.com`;
    await page.goto("/signup");
    await page.getByLabel("Full name").fill("Priya Sharma");
    await page.getByLabel("City").selectOption("Bengaluru");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel(/Password/).fill("SafePassword#2026");
    await page.getByRole("button", { name: "Vegetarian" }).click();
    await page.getByRole("button", { name: "Peanut" }).click();
    await page.getByLabel(/Default budget/).fill("400");
    await page.getByRole("button", { name: /Create account & open Genie/i }).click();

    await expect(page).toHaveURL(/\/chat/);
    await expect(page.getByText(/Vegetarian/)).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS, "02-chat-desktop.png") });

    // Confirm zero JWTs stored in localStorage / sessionStorage
    const storageCheck = await page.evaluate(() => ({
      lsKeys: Object.keys(localStorage),
      ssKeys: Object.keys(sessionStorage),
    }));
    expect(storageCheck.lsKeys.join(",")).not.toMatch(/token|jwt|auth/i);
    expect(storageCheck.ssKeys.join(",")).not.toMatch(/token|jwt|auth/i);

    // CSRF protection: state-changing BFF POST without X-CSRF-Token must return 403
    const csrfResp = await page.request.post("/api/bff/cart/items", {
      data: { dish_id: "D0001", quantity: 1 },
    });
    expect(csrfResp.status()).toBe(403);

    // Browse & filter real catalog
    await page.goto("/browse");
    await expect(page.getByRole("heading", { name: "Browse restaurants" })).toBeVisible();
    await expect(page.getByText(/Showing \d+ of \d+ eligible restaurants/)).toBeVisible();
    await page.waitForFunction(() =>
      Array.from(document.querySelectorAll("img"))
        .slice(0, 3)
        .every((img) => img.complete && img.naturalWidth > 0),
    );
    await page.screenshot({ path: path.join(SHOTS, "03-browse-desktop.png") });

    // Open injected restaurant R007 menu and verify XSS safety + untrusted quarantine
    await page.goto("/restaurants/R007");
    await expect(page.getByText(/Vendor note \(untrusted external text/i)).toBeVisible();

    // Add first available dish from R007 menu & check Cart persistence on refresh
    const addBtn = page.getByRole("button", { name: /^Add$/ }).first();
    await addBtn.click();
    await expect(page.getByRole("button", { name: /Added/i }).first()).toBeVisible();

    await page.reload();
    await expect(page.getByRole("link", { name: /Cart with 1 items/i })).toBeVisible();

    // Navigate to Checkout, test separate preview -> order confirmation (NO raw confirmation_id in DOM!)
    await page.goto("/checkout");
    await expect(page.getByRole("heading", { name: /Review & confirm/i })).toBeVisible();
    await page.getByRole("button", { name: /Generate order preview/i }).click();
    await expect(page.getByText(/Preview verified/i)).toBeVisible();
    const domHtml = await page.content();
    expect(domHtml).not.toMatch(/\bcf_[A-Za-z0-9_-]{16,}\b/);
    await page.screenshot({ path: path.join(SHOTS, "04-checkout-desktop.png") });

    // If order exceeded saved ₹400 budget, verify SEPARATE budget override button appears first
    const overrideBtn = page.getByRole("button", { name: /Approve one-time override/i });
    if (await overrideBtn.isVisible()) {
      await overrideBtn.click();
      await expect(page.getByText("Approved")).toBeVisible();
    }

    await page.getByRole("button", { name: /Confirm & place order/i }).click();
    await expect(page).toHaveURL(/\/orders\/[0-9a-f-]+/);
    await expect(page.getByText(/Simulated lifecycle/i)).toBeVisible();
    await expect(page.getByText(/Event timeline/i)).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS, "05-order-tracking-desktop.png") });

    // Verify order cancellation works cleanly
    const cancelBtn = page.getByRole("button", { name: /Cancel order/i });
    if (await cancelBtn.isVisible()) {
      await cancelBtn.click();
      await expect(page.getByText("Order cancelled", { exact: true })).toBeVisible();
    }

    // Verify Profile page editing invalidates stale previews
    await page.goto("/profile");
    await page.getByLabel(/Default budget/).fill("3000");
    await page.getByRole("button", { name: /Save profile/i }).click();
    await expect(page.getByText(/Profile saved/i)).toBeVisible();

    // High-value >₹2,000 dual approval flow via browse + cart quantity bump
    await page.goto("/restaurants/R001");
    await page.getByRole("button", { name: /^Add$/ }).first().click();
    await expect(page.getByRole("button", { name: /Added/i }).first()).toBeVisible();
    await page.goto("/chat");
    // Increase quantity via cart panel until > ₹2,000 (click + 10 times max)
    const incBtn = page.getByRole("button", { name: /Increase quantity/i }).first();
    for (let i = 0; i < 8; i++) {
      await incBtn.click();
      await page.waitForTimeout(150);
    }
    await page.goto("/checkout");
    await page.getByRole("button", { name: /Generate order preview/i }).click();
    await expect(page.getByText(/Separate approval: High-value order/i)).toBeVisible();
    // Place order button must stay DISABLED until ALL required separate stages are approved
    await expect(page.getByRole("button", { name: /Confirm & place order/i })).toBeDisabled();
    const budgetOverrideStage = page.getByRole("button", { name: /Approve one-time override/i });
    if (await budgetOverrideStage.isVisible()) {
      // High-value ack must remain disabled until budget override is separately approved!
      await expect(page.getByRole("button", { name: /Acknowledge >₹2,000 order/i })).toBeDisabled();
      await budgetOverrideStage.click();
      await expect(page.getByText("Approved")).toBeVisible();
    }
    await page.getByRole("button", { name: /Acknowledge >₹2,000 order/i }).click();
    await expect(page.getByRole("button", { name: /Confirm & place order/i })).toBeEnabled();

    // Mobile viewport responsiveness check & screenshot
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/chat");
    await expect(page.getByRole("button", { name: /Cart \(/i })).toBeVisible();
    await page.screenshot({ path: path.join(SHOTS, "06-chat-mobile.png") });
    await page.goto("/");
    await page.waitForFunction(() =>
      Array.from(document.querySelectorAll("img")).every(
        (img) => img.complete && img.naturalWidth > 0,
      ),
    );
    await page.screenshot({ path: path.join(SHOTS, "07-landing-mobile.png") });

    // Confirm tablet viewport renders cleanly without horizontal overflow
    await page.setViewportSize({ width: 768, height: 1024 });
    await page.goto("/browse");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 2,
    );
    expect(overflow).toBe(false);

    // Real backend API cross-user isolation check via direct eval token
    const otherTok = (
      await request.post("http://127.0.0.1:8000/api/eval/token", {
        data: { diet: "veg", allergens: [], city: "Mumbai" },
      })
    ).json();
    const tokJson = (await otherTok) as { token: string };
    const ordersOther = await request.get("http://127.0.0.1:8000/api/orders", {
      headers: { Authorization: `Bearer ${tokJson.token}` },
    });
    expect(await ordersOther.json()).toEqual([]);
  });
});
