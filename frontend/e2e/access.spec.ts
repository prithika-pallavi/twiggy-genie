import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { answer, enterAs, say } from "./helpers";

// Contrast, labels, headings and keyboard use, checked against WCAG 2.2 AA.

async function check(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.help} (${v.nodes.slice(0, 3).map((n) => n.target).join(" | ")})`)).toEqual([]);
}

for (const [name, size] of [["computer", { width: 1280, height: 800 }], ["phone", { width: 390, height: 780 }]] as const) {
  test(`every page is accessible on a ${name}`, async ({ page }) => {
    test.setTimeout(90_000);
    const complaints: string[] = [];
    page.on("console", (m) => m.type() === "error" && complaints.push(m.text()));
    page.on("pageerror", (e) => complaints.push(String(e)));
    await page.setViewportSize(size);
    await page.goto("/");
    await expect(page.locator(".guests")).toBeVisible();
    await check(page);
    await page.getByRole("button", { name: "create your own account" }).click();
    await check(page);
    await enterAs(page, "Asha");
    await say(page, "show me biryani or something spicy");
    await answer(page);
    await say(page, "masala dosa");
    await answer(page);
    await check(page);
    await say(page, "yes");
    await expect(page.locator(".update")).toBeVisible();
    await check(page);
    for (const path of ["/group", "/orders", "/assistants", "/rules", "/profile"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForTimeout(400);
      await check(page);
    }
    expect(complaints).toEqual([]);
  });
}

test("the whole order works with the keyboard alone", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Asha" }).focus();
  await page.keyboard.press("Enter");
  await page.getByLabel("Message to Genie").focus();
  await page.keyboard.type("masala dosa");
  await page.keyboard.press("Enter");
  await answer(page);
  await page.getByRole("button", { name: "Yes, order it" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".genie").last()).toContainText("Ordered.");
});
