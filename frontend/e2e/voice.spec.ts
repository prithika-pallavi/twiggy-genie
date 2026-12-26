import { expect, test, type Page } from "@playwright/test";
import { answer, enterAs } from "./helpers";

/** Browsers send speech to a service that a test cannot use. This stands in for it, and notes what is read aloud. */
async function pretendToSpeak(page: Page, result: { says?: string; error?: string }) {
  await page.addInitScript((given) => {
    const spoken: { text: string; lang: string }[] = [];
    Object.assign(window, { spoken });
    Object.defineProperty(window, "speechSynthesis", { value: { cancel() {}, getVoices: () => [], speak: (s: SpeechSynthesisUtterance) => spoken.push({ text: s.text, lang: s.lang }) } });
    class Ears {
      lang = "";
      onresult?: (e: unknown) => void;
      onerror?: (e: unknown) => void;
      onend?: () => void;
      start() {
        Object.assign(window, { heardIn: this.lang });
        setTimeout(() => (given.error ? this.onerror?.({ error: given.error }) : this.onresult?.({ results: [{ 0: { transcript: given.says } }] })), 100);
        setTimeout(() => this.onend?.(), 700);
      }
      stop() {}
      abort() {}
    }
    Object.assign(window, { SpeechRecognition: Ears, webkitSpeechRecognition: Ears });
  }, result);
}

test("order by voice, and Genie talks back", async ({ page }) => {
  await pretendToSpeak(page, { says: "masala dosa under 400 rupees" });
  await enterAs(page, "Asha");
  await page.getByRole("button", { name: "Order by voice" }).click();
  await expect(page.getByLabel("Message to Genie")).toHaveValue("masala dosa under 400 rupees"); // words appear while speaking
  await expect(await answer(page)).toContainText("Shall I order it?");
  const spoken = await page.waitForFunction(() => (window as never as { spoken: { text: string; lang: string }[] }).spoken[0]);
  const { text, lang } = (await spoken.jsonValue())!;
  expect(text).toMatch(/\d+ rupees.*Shall I order it\?/);
  expect(lang).toBe("en-IN");
});

test("speak Hindi", async ({ page }) => {
  await pretendToSpeak(page, { says: "एक मसाला डोसा" });
  await enterAs(page, "Asha");
  await page.getByRole("button", { name: "हिन्दी" }).click();
  await page.getByRole("button", { name: "Order by voice" }).click();
  await expect(await answer(page)).toContainText("Order kar doon?");
  expect(await page.evaluate(() => (window as never as { heardIn: string }).heardIn)).toBe("hi-IN");
});

for (const [error, words] of [["not-allowed", "Allow the microphone"], ["audio-capture", "No microphone was found"], ["network", "Type your order instead"], ["strange-new-error", "Type your order instead"]]) {
  test(`voice problem: ${error}`, async ({ page }) => {
    await pretendToSpeak(page, { error });
    await enterAs(page, "Asha");
    await page.getByRole("button", { name: "Order by voice" }).click();
    await expect(page.getByRole("alert")).toContainText(words);
    await expect(page.locator(".said")).toHaveCount(0);
  });
}
