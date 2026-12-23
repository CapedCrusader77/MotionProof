// Captures the two pictures of docs/step-to-motion.md from a running local server (no sign-in):
//   node tools/capture-step.mjs <base url> <project id> <model id> <output directory>
// The model is the example hinge with its joint built and six tolerances (docs/step-to-motion.md).
import { chromium } from "@playwright/test";
const [base, projectId, modelId, out] = process.argv.slice(2);
const b = await chromium.launch({ channel: process.env.MP_E2E_CHANNEL });
const ctx = await b.newContext({ viewport: { width: 1500, height: 940 } });
await ctx.addInitScript(([p, m]) => localStorage.setItem("motionproof.ui", JSON.stringify({
  projectId: p, modelId: m, experimentId: null, theme: "dark", navCollapsed: true })), [projectId, modelId]);
const page = await ctx.newPage();
await page.goto(`${base}/#/mechanics`);
await page.getByRole("button", { name: "Change", exact: true }).click();
await page.getByLabel("Joint carried by cheek_B on arm").waitFor({ timeout: 60000 });
await page.waitForTimeout(3000);
await page.screenshot({ path: `${out}/step-build.png` });
await page.goto(`${base}/#/virtual`);
await page.getByLabel("Variants").fill("12");
await page.getByRole("button", { name: "Generate" }).click();
await page.locator("tr.click").filter({ hasText: "lignment" }).first().click();
await page.getByText("Real solids of this variant").waitFor({ timeout: 60000 });
await page.getByRole("button", { name: "Real solids" }).click();
await page.getByLabel("Deviations drawn").selectOption("20");
await page.waitForTimeout(5000);
await page.screenshot({ path: `${out}/step-variant.png` });
await b.close();
