import { createHash, randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { bill, enterAs } from "./helpers";

test("sign in from an outside assistant, the way Claude's connector does it", async ({ page, request }) => {
  const callback = "http://localhost:9876/callback";
  await page.route(`${callback}*`, (route) => route.fulfill({ body: "back in the assistant" }));

  // The assistant introduces itself and sends the person to Twiggy.
  const client = await (await request.post("/register", { data: { client_name: "Test Assistant", redirect_uris: [callback], token_endpoint_auth_method: "none" } })).json();
  const secret = randomBytes(32).toString("base64url");
  const question = new URLSearchParams({
    response_type: "code",
    client_id: client.client_id,
    redirect_uri: callback,
    code_challenge: createHash("sha256").update(secret).digest("base64url"),
    code_challenge_method: "S256",
    state: "my-state",
    scope: "order",
  });
  await page.goto(`/authorize?${question}`);

  // The person signs in and says yes.
  await page.getByRole("button", { name: "Asha" }).click();
  await expect(page.getByRole("main")).toContainText("Test Assistant");
  await page.getByRole("button", { name: /^(Allow|Connect)/ }).click();
  await page.waitForURL(`${callback}*`);
  const back = new URL(page.url()).searchParams;
  expect(back.get("state")).toBe("my-state");

  // The assistant swaps the code for a token, once, and orders with it.
  const form = { grant_type: "authorization_code", code: back.get("code")!, redirect_uri: callback, client_id: client.client_id, code_verifier: secret };
  const { access_token } = await (await request.post("/token", { form })).json();
  expect((await request.post("/token", { form })).status()).toBe(400);
  const added = await request.post("/mcp", {
    headers: { Authorization: `Bearer ${access_token}`, Accept: "application/json, text/event-stream" },
    data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "add_to_cart", arguments: { dish_id: "D0001" } } },
  });
  expect(added.ok()).toBe(true);
  await page.goto("/");
  await expect(bill(page)).toContainText("Mysore Masala Dosa");
});

test("a token made on the website can be switched off again", async ({ page, request }) => {
  await enterAs(page, "Asha");
  await page.goto("/assistants");
  await page.getByRole("button", { name: "Create a token" }).click();
  const token = await page.locator(".copy-box pre").nth(1).innerText();
  expect(token).toMatch(/^twg_/);
  const call = () => request.post("/mcp", { headers: { Authorization: `Bearer ${token}`, Accept: "application/json, text/event-stream" }, data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "view_cart", arguments: {} } } });
  expect((await call()).status()).toBe(200);
  await page.getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByRole("button", { name: "Disconnect" })).toHaveCount(0);
  expect((await call()).status()).toBe(401);
});
