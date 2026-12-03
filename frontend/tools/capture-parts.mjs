// Captures docs/images/parts-choice.png from a running local server (no sign-in) whose experiment
// EXP_001 has a stored parts-choice result:  node tools/capture-parts.mjs <base url> <png> [dark|light]
import { chromium } from "@playwright/test";
const [base, out, theme = "dark"] = process.argv.slice(2);
const b = await chromium.launch({ channel: process.env.MP_E2E_CHANNEL });
const ctx = await b.newContext({ viewport: { width: 1600, height: 1000 } });
await ctx.addInitScript(([t]) => localStorage.setItem("motionproof.ui", JSON.stringify({
  projectId: "PRJ_001", modelId: "MDL_001", experimentId: "EXP_001", theme: t, navCollapsed: true })), [theme]);
const p = await ctx.newPage();
await p.goto(`${base}/#/parts`);
await p.waitForSelector(".verdict-hero", { timeout: 60000 });
await p.waitForTimeout(2500);
await p.screenshot({ path: out });
await b.close();
