import { expect, test } from "@playwright/test";
import { answer, enterAs } from "./helpers";

test("create an account, sign out, and log in again", async ({ page }) => {
  const email = `test-${Date.now()}@example.com`;
  await page.goto("/");
  await page.getByRole("button", { name: "create your own account" }).click();
  await page.getByLabel("Name").fill("Meera");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/^Password/).fill("a long password");
  await page.getByLabel("City").selectOption("Pune");
  await page.getByLabel("Address").fill("12 FC Road, Shivajinagar");
  await page.getByText("Jain", { exact: true }).click();
  await page.getByText("Peanuts", { exact: true }).click();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("link", { name: /Meera/ })).toContainText("Jain, Pune");

  await page.getByRole("button", { name: "Sign out" }).first().click();
  await page.getByRole("button", { name: "log in" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not this one");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByLabel("Password").fill("a long password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "What are you hungry for, Meera?" })).toBeVisible();
});

test("friends order together, each with their own allergies", async ({ page, browser }) => {
  await enterAs(page, "Kabir");
  await page.goto("/group");
  await page.getByRole("button", { name: "Start here" }).first().click();
  const link = await page.locator(".copy-box pre").innerText();

  const phone = await browser.newContext({ viewport: { width: 390, height: 780 }, isMobile: true, hasTouch: true });
  const friend = await phone.newPage();
  await friend.goto(link);
  await friend.getByLabel("Your name").fill("Meera");
  await friend.getByText("Dairy", { exact: true }).click();
  await friend.getByRole("button", { name: "Join the order" }).click();
  await expect(friend.getByRole("heading", { name: "Pick your food, Meera" })).toBeVisible();
  await expect(friend.locator(".dish-blocked").first()).toContainText("Meera's"); // refused for her, not for the host
  await friend.getByRole("button", { name: /^One more/ }).first().click();

  await expect(page.locator(".group-bill")).toContainText("for Meera");
  await page.getByRole("button", { name: "Close the group and review" }).click();
  await expect(await answer(page)).toContainText("Shall I order it?");
  await phone.close();
});

test("the house rules hold on the live server", async ({ page }) => {
  await enterAs(page, "Asha");
  await page.goto("/rules");
  await page.getByRole("button", { name: "Test all the rules" }).click();
  await expect(page.getByText("The rule held")).toHaveCount(9);
});

test("if the session ends, the front door opens again", async ({ page }) => {
  await enterAs(page, "Asha");
  await page.context().clearCookies();
  await page.goto("/orders");
  await expect(page.getByRole("heading", { name: "Order food by asking for it" })).toBeVisible();
});
