import { expect, type Page } from "@playwright/test";

/** Go in as one of the three guests. Each one is a new user, so tests never share a cart. */
export async function enterAs(page: Page, name: "Asha" | "Kabir" | "Rhea") {
  await page.goto("/");
  await page.getByRole("button", { name }).click();
  await expect(page.getByRole("heading", { name: `What are you hungry for, ${name}?` })).toBeVisible();
}

export async function say(page: Page, text: string) {
  await page.getByLabel("Message to Genie").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
}

/** Genie's newest answer, once it is finished. */
export async function answer(page: Page) {
  const last = page.locator(".genie").last();
  await expect(last.locator(".chips")).toBeVisible();
  return last;
}

export const bill = (page: Page) => page.getByRole("complementary", { name: "Your bill" });
