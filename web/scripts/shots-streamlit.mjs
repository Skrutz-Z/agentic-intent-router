// Streamlit screenshots (mock provider): welcome with hero, active chat, HITL card, Review page.
// Usage: start `streamlit run streamlit_app.py --server.port 8502` with ENABLE_MOCK_PROVIDER=1, then
//   node scripts/shots-streamlit.mjs [baseUrl]
import { chromium } from "@playwright/test";

const base = process.argv[2] || "http://127.0.0.1:8502";
const out = "../docs/screenshots";
const b = await chromium.launch({ channel: "chrome", args: ["--use-angle=d3d11"] });

async function settle(p, ms = 1200) {
  await p.waitForFunction(() => !document.querySelector('[data-testid="stStatusWidget"]'), null, { timeout: 90000 }).catch(() => {});
  await p.waitForTimeout(ms);
}

for (const [w, h, tag] of [[1440, 900, "1440"], [375, 812, "375"]]) {
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: tag === "375" ? 2 : 1 });
  await p.goto(base);
  await p.getByText("Model provider").first().waitFor({ state: "attached", timeout: 120000 });
  await settle(p, 3500);
  await p.screenshot({ path: `${out}/streamlit-welcome-${tag}.png` });

  // choose the mock provider + model (sidebar)
  if (tag === "375") await p.locator('[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button').first().click().catch(() => {});
  await p.locator('[data-testid="stSidebar"] [data-testid="stSelectbox"]').first().click();
  await p.keyboard.type("Demo");
  await p.keyboard.press("Enter");
  await settle(p);
  const model = p.locator('[data-testid="stSidebar"] input[aria-label="Chat model"]');
  await model.fill("demo-large");
  await model.press("Enter");
  await settle(p);
  if (tag === "375") await p.locator('[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] button, [data-testid="stSidebarCollapseButton"]').first().click().catch(() => {});
  await settle(p);

  const chat = p.locator('[data-testid="stChatInputTextArea"], [data-testid="stChatInput"] textarea').first();
  await chat.fill("Look up order 10234 and draft a short apology email to the customer about the delay");
  await chat.press("Enter");
  await p.getByText("understood as").first().waitFor({ timeout: 120000 });
  await settle(p, 2500);
  await p.screenshot({ path: `${out}/streamlit-chat-${tag}.png` });

  await chat.fill("Schedule a 30 minute meeting with the design team tomorrow at 3pm about the launch");
  await chat.press("Enter");
  await p.getByText("Waiting for approval").first().waitFor({ timeout: 120000 });
  await settle(p, 2000);
  await p.getByRole("button", { name: "Approve" }).last().scrollIntoViewIfNeeded();
  await p.mouse.wheel(0, 120);
  await p.waitForTimeout(600);
  await p.screenshot({ path: `${out}/streamlit-hitl-${tag}.png` });

  await p.goto(`${base}/review`);
  await p.getByText("Review queue").first().waitFor({ timeout: 120000 });
  await settle(p, 2500);
  await p.screenshot({ path: `${out}/streamlit-review-${tag}.png` });
  console.log(tag, "ok");
  await p.close();
}
await b.close();
