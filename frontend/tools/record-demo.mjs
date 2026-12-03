// Records the frames of the README demo (docs/images/demo.gif) from a MotionProof server that
// was started on an EMPTY data folder, exactly as the Docker quick start does:
//
//   uv run motionproof serve --port 8791 --home <empty folder>
//   MP_E2E_CHANNEL=msedge node tools/record-demo.mjs http://127.0.0.1:8791 <frames folder>
//   uv run python frontend/tools/demo_gif.py <frames folder> docs/images/demo.gif
//
// On first start in local mode the server seeds the Demo project and runs its 64-scenario
// reversal experiment; the recording waits for that, opens Robustness, lists the failed
// assemblies and replays one of them. Frames are screenshots; frames.json gives each one's
// display time and caption. Nothing is drawn into the app.
import { mkdirSync, writeFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const [base = "http://127.0.0.1:8791", out = "demo-frames"] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const frames = [];
let n = 0;

for (let i = 0; i < 90; i++) {
  try { if ((await fetch(`${base}/api/v1/health`)).ok) break; } catch { /* server starting */ }
  await new Promise((r) => setTimeout(r, 1000));
}
const browser = await chromium.launch({ channel: process.env.MP_E2E_CHANNEL });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });

async function shot(ms, caption) {
  const file = `f${String(n++).padStart(4, "0")}.png`;
  await page.screenshot({ path: `${out}/${file}` });
  frames.push({ file, ms, caption });
}
const main = () => page.locator("main");
async function scrollTo(target, steps, caption) {
  const from = await main().evaluate((m) => m.scrollTop);
  for (let i = 1; i <= steps; i++) {
    await main().evaluate((m, y) => { m.scrollTop = y; }, from + ((target - from) * i) / steps);
    await page.waitForTimeout(60);
    await shot(110, caption);
  }
}
const top = (sel) => main().evaluate((m, s) => {
  const el = [...m.querySelectorAll("*")].find((e) => e.textContent?.trim().startsWith(s) && e.children.length === 0);
  return el ? el.getBoundingClientRect().top - m.getBoundingClientRect().top + m.scrollTop - 70 : 0;
}, sel);

// 1. fresh workspace: the Demo project appears, its experiment runs in the background
const fresh = "Fresh start on an empty data folder: MotionProof creates a Demo project and simulates 64 virtual assemblies";
await page.goto(base);
await page.getByText("Demo", { exact: true }).first().waitFor({ timeout: 120000 });
await shot(2500, fresh);
for (let i = 0; i < 60 && !(await page.getByText("1 experiment").count()); i++) {
  await page.waitForTimeout(3000);
  await page.reload();
  await page.getByText("Demo", { exact: true }).first().waitFor();
  await shot(250, `${fresh} (waiting, sped up)`);
}
await page.getByText("Demo", { exact: true }).first().click();
await page.waitForTimeout(1500);
await shot(3000, "64-scenario demo: the reference elbow (NEMA 17 motor, 33:1 planetary gearbox) reversing, 64 assemblies with sampled tolerances");

// 2. robustness summary
await page.goto(`${base}/#/robustness`);
await page.waitForTimeout(1500);
if (!(await page.getByText("Robustness analysis").count()))   // experiment chooser shown
  await main().getByText("Demo: reversal robustness, 64 scenarios").first().click();
await page.getByText("Robustness analysis").waitFor();
await page.waitForFunction(() => !/Loading|Analysing/.test(document.body.innerText), null, { timeout: 120000 });
await page.waitForTimeout(1500);
await shot(5500, "Robustness: 47 of 64 assemblies meet every requirement (73.4 %, 95 % interval 61.5 to 82.7 %); 17 fail");
await scrollTo(await top("Constraints"), 12, "Which requirement fails: the 2 mm direction-error limit on reversal");
await shot(3500, "Which requirement fails: the 2 mm direction-error limit on reversal");

// 3. failed assemblies
await scrollTo(await top("Scenarios"), 16, "The simulated assemblies that failed");
await shot(4500, "The simulated assemblies that failed");
await page.getByText("S000039", { exact: true }).click();
await page.getByText("Reproduced exactly").waitFor({ timeout: 120000 });
await page.waitForTimeout(1000);

// 4. replay of one failure: the elbow reverses
await scrollTo(await top("Replay of S000039"), 14, "Replay of assembly S000039: the elbow drives forward, then reverses");
await shot(6500, "The elbow drives from 78 to 102 degrees, then reverses to 90; the gear play shows as a tracking error of about 4 mrad that changes sign with the drive direction");
await scrollTo(await top("End-effector position error"), 12, "This assembly's direction error at the end effector: 2.69 mm, over the 2 mm limit");
await shot(5500, "This assembly's direction error at the end effector: 2.69 mm, over the 2 mm limit");

writeFileSync(`${out}/frames.json`, JSON.stringify(frames, null, 1));
console.log(`${frames.length} frames, ${frames.reduce((s, f) => s + f.ms, 0) / 1000} s`);
await browser.close();
