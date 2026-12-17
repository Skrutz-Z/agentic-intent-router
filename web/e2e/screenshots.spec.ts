import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";

const OUT = process.env.SHOT_DIR ?? "../docs/screenshots";
const REVIEWER = process.env.SHOT_REVIEWER_KEY ?? "";
const WIDTHS = [375, 768, 1440] as const;
const THEMES = ["light", "dark"] as const;
const HOME = "/?frame=60"; // deterministic ribbon frame so screenshots are reproducible
const FORMS = ["soar", "calm", "tangle", "ring", "braid"] as const;
mkdirSync(OUT, { recursive: true });

interface Problems {
  console: string[];
}

async function boot(page: Page, theme: string, opts: { configured?: boolean } = {}) {
  const configured = opts.configured ?? true;
  await page.addInitScript(
    ([theme, key, configured]) => {
      if (sessionStorage.getItem("__booted")) return;
      sessionStorage.setItem("__booted", "1");
      localStorage.setItem("sb.theme", theme);
      sessionStorage.setItem("sb.key.__workspace", key);
      if (configured) {
        localStorage.setItem(
          "sb.settings",
          JSON.stringify({ provider: "mock", model: "demo-large", routerModel: "", baseUrl: "", redactPii: true, showIntent: true, theme, maxTokens: 1024, background: "animated" }),
        );
      } else {
        localStorage.setItem("sb.settings", JSON.stringify({ theme }));
      }
    },
    [theme, REVIEWER, configured] as const,
  );
}

async function check(page: Page, name: string, problems: Problems) {
  await page.waitForFunction(() => (window as unknown as { __mb?: { ready: boolean } }).__mb?.ready, null, { timeout: 30_000 });
  await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => null)))); // let entrance motion settle
  await page.waitForTimeout(100);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, `${name}: horizontal overflow`).toBeLessThanOrEqual(0);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: false });
  expect(problems.console, `${name}: console errors`).toEqual([]);
}

async function send(page: Page, text: string) {
  await page.getByLabel("Message", { exact: true }).fill(text);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Stop generating" })).toBeHidden({ timeout: 30_000 });
}

for (const theme of THEMES) {
  for (const width of WIDTHS) {
    test.describe(`${theme} ${width}`, () => {
      let problems: Problems;
      test.beforeEach(async ({ page }) => {
        problems = { console: [] };
        page.on("console", (m) => m.type() === "error" && problems.console.push(m.text()));
        page.on("pageerror", (e) => problems.console.push(String(e)));
        await page.setViewportSize({ width, height: width === 375 ? 812 : width === 768 ? 1024 : 900 });
      });

      test("empty state", async ({ page }) => {
        await boot(page, theme);
        await page.goto(HOME);
        await expect(page.getByRole("heading", { name: "What can I route for you?" })).toBeVisible();
        await check(page, `empty-${theme}-${width}`, problems);
      });

      test("setup needed", async ({ page }) => {
        await boot(page, theme, { configured: false });
        await page.goto(HOME);
        await expect(page.getByText("Add your own API key to start")).toBeVisible();
        await check(page, `error-setup-${theme}-${width}`, problems);
      });

      test("chat with code and table", async ({ page }) => {
        await boot(page, theme);
        await page.goto(HOME);
        await send(page, "Write a Python function that returns the 3 most common words in a text");
        await send(page, "Now compare three team chat plans in a table: seats, price and support");
        await expect(page.locator("table")).toBeVisible();
        await page.getByRole("button", { name: /understood as/ }).last().click();
        await check(page, `chat-${theme}-${width}`, problems);
        await page.locator(".prose-chat pre").first().scrollIntoViewIfNeeded();
        await check(page, `chat-code-${theme}-${width}`, problems);
      });

      test("approval card", async ({ page }) => {
        await boot(page, theme);
        await page.goto(HOME);
        await send(page, "Schedule a 30 minute meeting with the design team tomorrow at 3pm about the launch");
        await expect(page.getByRole("region", { name: "Approval required" })).toBeVisible();
        await page.getByRole("region", { name: "Approval required" }).scrollIntoViewIfNeeded();
        await check(page, `approval-${theme}-${width}`, problems);
      });

      test("provider error", async ({ page }) => {
        await boot(page, theme);
        await page.goto(HOME);
        await send(page, "Please fail the mock provider now");
        await expect(page.getByRole("alert")).toBeVisible();
        await check(page, `error-provider-${theme}-${width}`, problems);
      });

      test("settings", async ({ page }) => {
        await boot(page, theme);
        await page.goto(HOME);
        await page.getByRole("button", { name: "Settings" }).first().click();
        await expect(page.getByRole("dialog")).toBeVisible();
        await expect(page.getByLabel("Chat model")).toBeVisible();
        await check(page, `settings-${theme}-${width}`, problems);
      });

      test("review dashboard", async ({ page }) => {
        await boot(page, theme);
        await page.goto(HOME);
        await send(page, "Schedule a 30 minute meeting with the design team tomorrow at 3pm about the launch");
        await page.goto("/review?frame=60");
        await expect(page.getByRole("article").first()).toBeVisible();
        await page.getByRole("button", { name: "Verify chain" }).click();
        await expect(page.getByText("Chain intact")).toBeVisible();
        await check(page, `review-${theme}-${width}`, problems);
      });

      if (width === 375) {
        test("mobile sidebar", async ({ page }) => {
          await boot(page, theme);
          await page.goto(HOME);
          await send(page, "Summarize this: the quarterly report shows revenue up twelve percent and costs flat across all regions.");
          await page.getByRole("button", { name: "Open sidebar" }).click();
          await expect(page.getByRole("complementary", { name: "Chat history" })).toBeVisible();
          await check(page, `sidebar-${theme}-${width}`, problems);
        });
      }
    });
  }
}

for (const theme of THEMES) {
  test.describe(`ribbons ${theme}`, () => {
    for (const form of FORMS) {
      test(`ribbon ${form}`, async ({ page }) => {
        const problems: Problems = { console: [] };
        page.on("pageerror", (e) => problems.console.push(String(e)));
        await page.setViewportSize({ width: 1440, height: 900 });
        await boot(page, theme);
        await page.goto(`/?frame=60&form=${form}${form === "ring" ? "&orbs=1" : ""}`);
        await expect(page.getByRole("heading", { name: "What can I route for you?" })).toBeVisible();
        await check(page, `ribbon-${form}-${theme}`, problems);
      });
    }
  });
}
