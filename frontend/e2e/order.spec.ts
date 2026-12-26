import { expect, test } from "@playwright/test";
import { answer, bill, enterAs, say } from "./helpers";

test("a whole order, from words to a moving delivery", async ({ page }) => {
  await enterAs(page, "Asha");
  await say(page, "something spicy under ₹300 that arrives in 30 minutes, no peanuts");
  const preview = await answer(page);
  await expect(preview).toContainText("Not ordered yet");
  await expect(preview).toContainText("Shall I order it?");
  await expect(preview.locator(".steps li")).toHaveCount(3);

  // Two would cost more than the ₹300 they asked for, so Genie checks before touching the bill.
  await preview.getByRole("button", { name: "Make it two" }).click();
  await expect(await answer(page)).toContainText("₹300");
  await expect(bill(page).getByLabel("Quantity")).toHaveText("1");
  await say(page, "yes that's fine");
  await expect(bill(page).getByLabel("Quantity")).toHaveText("2");
  await (await answer(page)).getByRole("button", { name: "Yes, order it" }).click();

  await expect(page.locator(".genie").last()).toContainText("Ordered.");
  await expect(page.locator(".update")).toContainText("accepted your order"); // pushed by the server, nobody asked
  await expect(bill(page)).toContainText("Nothing on it yet");
});

test("a refusal says why", async ({ page }) => {
  await enterAs(page, "Asha");
  await say(page, "chocolate brownie");
  await expect(await answer(page)).toContainText("made with egg");
  await expect(bill(page)).toContainText("Nothing on it yet");
});

test("food added by another assistant appears on the bill at once", async ({ page }) => {
  await enterAs(page, "Asha");
  const { token } = await (await page.request.post("/api/tokens", { data: { label: "Test" } })).json();
  await page.request.post("/mcp", {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json, text/event-stream" },
    data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "add_to_cart", arguments: { dish_id: "D0001" } } },
  });
  await expect(bill(page)).toContainText("Mysore Masala Dosa");
  await bill(page).getByRole("button", { name: "Review and order" }).click();
  await expect(await answer(page)).toContainText("Shall I order it?");
});

test("a reload keeps the conversation, and a new chat starts clean", async ({ page }) => {
  await enterAs(page, "Kabir");
  await say(page, "fish fry");
  await answer(page);
  await page.reload();
  await expect(page.locator(".said")).toHaveText("fish fry");
  await page.getByRole("button", { name: "Start a new chat" }).click();
  await expect(page.getByRole("heading", { name: "What are you hungry for, Kabir?" })).toBeVisible();
});

test("when the connection breaks, it says so in plain words", async ({ page }) => {
  await enterAs(page, "Asha");
  await page.route("/api/chat", (route) => route.abort());
  await say(page, "masala dosa");
  await expect(page.locator(".genie").last()).toContainText("Can't reach Twiggy");
  await page.unroute("/api/chat");
  await page.locator(".genie").last().getByRole("button", { name: "masala dosa" }).click(); // the offered retry works
  await expect(await answer(page)).toContainText("Shall I order it?");
});
