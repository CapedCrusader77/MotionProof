// Takes the pictures of the app that the README, the docs and the homepage show (1440 x 900, at
// twice the resolution) from a running MotionProof server:
//
//   uv run motionproof serve --home <workspace> --port 8790
//   node tools/capture-screens.mjs http://127.0.0.1:8790 <folder> [light|dark] [screen ...]
//
// The workspace holds project PRJ_001 with the reference design MDL_001 and the experiment named in
// MP_EXPERIMENT (EXP_002 if not given), best the published run: the demo experiment with 1000
// assemblies, seed 42. Screens of analyses that were never run show their empty state.
// On a server with sign-in, MP_EMAIL and MP_PASSWORD name the account that owns the workspace.
import { mkdirSync } from "node:fs";
import { chromium } from "@playwright/test";

const ALL = ["projects", "workbench", "mechanics", "budget", "tolerances", "virtual", "builder", "robustness", "sensitivity",
  "worstcase", "gates", "optimisation", "parts", "comparison", "trust", "hardware", "benchmarks", "reports"];
const [base = "http://127.0.0.1:8790", out = ".", theme = "light", ...wanted] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
for (let i = 0; i < 60; i++) {
  try { if ((await fetch(`${base}/api/v1/health`)).ok) break; } catch { /* server still starting */ }
  await new Promise((r) => setTimeout(r, 1000));
}
const browser = await chromium.launch({ channel: process.env.MP_E2E_CHANNEL, executablePath: process.env.MP_E2E_BROWSER, args: ["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
if (process.env.MP_EMAIL) {
  const r = await ctx.request.post(`${base}/api/v1/auth/login`, { data: { email: process.env.MP_EMAIL, password: process.env.MP_PASSWORD } });
  if (!r.ok()) throw new Error(`could not sign in (${r.status()})`);
}
await ctx.addInitScript(([t, e, u]) => localStorage.setItem("motionproof.ui", JSON.stringify({
  projectId: "PRJ_001", modelId: "MDL_001", experimentId: e, theme: t, user: u })), [theme, process.env.MP_EXPERIMENT ?? "EXP_002", process.env.MP_EMAIL]);
const BUSY = /Loading|Analysing|Reading the|Opening|Checking your session|Collecting|Assembling|Laying out|Building|Running|Queued/;
const click = (page, name) => page.getByRole("button", { name, exact: true }).first().click();
// what is done on a screen before its picture is taken
const DO = {
  virtual: (page) => click(page, "Generate").then(() => page.locator("tr.click").nth(2).click()),
  budget: (page) => click(page, "Split up the error"),
  builder: async (page) => {
    await page.getByLabel("Experiment name").fill("Reversal with up to 0.5 kg");
    for (const m of ["Direction error at the end effector", "Lost motion"]) await click(page, m);
    await page.getByText("Payload", { exact: true }).click();
    await page.evaluate(() => document.querySelectorAll("*").forEach((e) => { e.scrollTop = 0; }));
  },
};
/** Nothing is loading or being computed any more, and it stays that way. */
async function quiet(page, key) {
  for (let i = 0, still = 0; i < 300; i++) {
    const text = await page.evaluate(() => (document.querySelector("h1") ? document.body.innerText : "Loading"));
    still = BUSY.test(text) ? 0 : still + 1;
    if (still === 6) return;
    await page.waitForTimeout(200);
  }
  console.log("still busy:", key);
}

const queue = wanted.length ? [...wanted] : [...ALL];
async function worker() {
  while (queue.length) {
    const key = queue.shift(), page = await ctx.newPage();
    await page.goto(`${base}/?${key}#/${key}`);
    await quiet(page, key);
    if (DO[key]) await DO[key](page).catch((e) => console.log(key, e.message.split("\n")[0]));
    if (DO[key]) await quiet(page, key);
    if (await page.locator("canvas").count()) await page.waitForTimeout(3000); // the 3D view settles
    await page.screenshot({ path: `${out}/${key}.png` });
    console.log("captured", key);
    await page.close();
  }
}
await Promise.all([worker(), worker()]);
await browser.close();
