// Records the frames of the README demo (docs/images/demo.gif) from a MotionProof server that
// was started on an EMPTY data folder, exactly as the Docker quick start does:
//
//   uv run motionproof serve --port 8791 --home <empty folder>
//   node frontend/tools/record-demo.mjs http://127.0.0.1:8791 <frames folder>
//   uv run python frontend/tools/demo_gif.py <frames folder> docs/images/demo.gif
//
// On first start in local mode the server makes the Demo project and runs its experiment with 64
// assemblies. The recording waits for that, opens Robustness, moves the limit, plays one failing
// assembly and asks what makes the error. Frames are screenshots; frames.json gives each one's
// display time and caption. Every number in a caption is read from the page or the server, and
// nothing is drawn into the app.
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
const browser = await chromium.launch({ channel: process.env.MP_E2E_CHANNEL, executablePath: process.env.MP_E2E_BROWSER, args: ["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] });
const context = await browser.newContext({ viewport: { width: 1200, height: 750 }, reducedMotion: "reduce", colorScheme: "light" });
const page = await context.newPage();

async function shot(ms, caption) {
  const file = `f${String(n++).padStart(4, "0")}.png`;
  await page.screenshot({ path: `${out}/${file}` });
  frames.push({ file, ms, caption });
}
const api = async (path) => (await context.request.get(`${base}/api/v1${path}`)).json();
const settled = async () => {
  for (let still = 0; still < 5;) { still = /Loading|Analysing|Simulating it again|Building|Running|Queued/.test(await page.evaluate(() => document.body.innerText)) ? 0 : still + 1; await page.waitForTimeout(150); }
};

// 1. an empty workspace: the Demo project appears, its experiment runs in the background
const fresh = "Started on an empty folder, MotionProof makes a Demo project and simulates 64 copies of a robot joint, each with parts as the shop would deliver them.";
await page.goto(base);
await page.getByRole("heading", { level: 1, name: "Demo" }).waitFor({ timeout: 60000 });
await shot(3200, fresh);
let demo;
for (let i = 0; i < 90; i++) {
  demo = await api("/experiments/EXP_001");
  if (demo.status === "completed") break;
  await page.waitForTimeout(1000);
}
await page.getByRole("button", { name: "See what fails" }).waitFor({ timeout: 20000 });
await settled();
const { passed, valid } = demo.summary.scenarios;
await shot(2600, `Done: ${passed} of ${valid} do what they have to.`);

// 2. every assembly as a dot, and a limit that can be moved
await page.getByRole("button", { name: "See what fails" }).click();
await page.getByRole("slider", { name: /^Limit for/ }).waitFor();
await settled();
await page.locator('svg[aria-label*="assemblies by"]').first().evaluate((e) => e.scrollIntoView({ block: "end" }));
await shot(4200, `Every dot is one assembly, placed by the error of its tool. ${valid - passed} miss a requirement.`);
const limit = page.getByRole("slider", { name: /^Limit for/ });
const text = () => limit.getAttribute("aria-valuetext");
await limit.focus();
for (let i = 0; i < 12; i++) { await page.keyboard.press("ArrowRight"); await shot(90, "What if more were allowed? The limit can be dragged."); }
await shot(3000, `What if more were allowed? The limit can be dragged: here to ${await text()}.`);
for (let i = 0; i < 12; i++) { await page.keyboard.press("ArrowLeft"); if (i % 3 === 2) await shot(90, "What if more were allowed? The limit can be dragged."); }

// 3. the assembly with the largest error, simulated again and played beside the nominal machine
const dots = page.locator('svg[aria-label*="assemblies by"] circle[fill="var(--fail)"]');
const box = await dots.last().boundingBox();
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
await shot(1200, "The one furthest out:");
await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
const clock = page.getByRole("slider", { name: "Moment of the run" });
await clock.waitFor({ timeout: 60000 });
await settled();
const which = (await page.getByText(/^Assembly S\d{6}/).first().innerText()).match(/S\d{6}/)[0];
await page.getByText(/^Assembly S\d{6}/).first().evaluate((h) => h.scrollIntoView({ block: "start" }));
await page.waitForTimeout(3500);
const end = Number(await clock.getAttribute("max")), step = Number(await clock.getAttribute("step"));
const story = `Assembly ${which}, simulated again beside the nominal machine in blue: up, back, and up to the same point from the other side. Its deviation is drawn larger.`;
for (let i = 0; i <= 26; i++) {
  const t = Math.min(end, Math.round(((end * i) / 26) / step) * step);
  await clock.evaluate((el, v) => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, String(v)); el.dispatchEvent(new Event("input", { bubbles: true })); }, t);
  await page.waitForTimeout(220);
  await shot(i === 26 ? 3600 : 130, story);
}

// 4. what it depends on, and which physics makes the error
await page.goto(`${base}/?s#/sensitivity`);
await page.locator("h1").waitFor(); await settled(); await page.waitForTimeout(500);
await shot(4200, `${(await page.locator("h1").innerText()).replace(/\s+/g, " ")}.`);
await page.goto(`${base}/?b#/budget`);
await page.getByRole("button", { name: "Split up the error" }).click();
await page.getByRole("heading", { level: 1, name: /instead of|No single/ }).waitFor({ timeout: 120000 });
await settled();
await shot(5200, "Each cause taken out in turn. Curing the backlash would help. A stiffer gearbox would be money for nothing.");

writeFileSync(`${out}/frames.json`, JSON.stringify(frames, null, 1));
console.log(`${frames.length} frames, ${frames.reduce((s, f) => s + f.ms, 0) / 1000} s`);
await browser.close();
