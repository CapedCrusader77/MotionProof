// Takes the pictures of the two worked examples from a running local server (no sign-in): the hinge
// of docs/step-to-motion.md with its joint built and its tolerances set, and the six-axis arm of
// examples/robot_arm with its drives.
//   node tools/capture-step.mjs <base url> <project> <hinge model> <arm model> <folder>
import { chromium } from "@playwright/test";
const [base, projectId, hinge, arm, out] = process.argv.slice(2);
const b = await chromium.launch({ channel: process.env.MP_E2E_CHANNEL, executablePath: process.env.MP_E2E_BROWSER, args: ["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] });
async function open(modelId, route) {
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  await ctx.addInitScript(([p, m]) => localStorage.setItem("motionproof.ui", JSON.stringify({ projectId: p, modelId: m, experimentId: null, theme: "light" })), [projectId, modelId]);
  const page = await ctx.newPage();
  await page.goto(`${base}/#/${route}`);
  return page;
}
// the move of examples/robot_arm/arm_study.py, in degrees
const DEG = 180 / Math.PI, JOINTS = ["base_yaw", "shoulder_pitch", "elbow_pitch", "wrist_pitch", "wrist_yaw", "wrist_roll"];
const START = [-0.8, 1.3, -1.9, 0.3, 0.4, 0], TARGET = [0.4, 0.75, -1.5, 0.75, 0, 1];
const shoot = async (page, name) => { await page.waitForTimeout(3500); await page.screenshot({ path: `${out}/${name}.png` }); console.log("captured", name); };
await Promise.all([
  (async () => {
    const page = await open(hinge, "mechanics");
    await page.getByRole("button", { name: "Change", exact: true }).click();
    await page.getByLabel("Joint carried by cheek_B on arm").waitFor({ timeout: 30000 });
    await shoot(page, "step-build");
  })(),
  (async () => {
    const page = await open(hinge, "virtual");
    await page.getByLabel("Variants").fill("12");
    await page.getByRole("button", { name: "Generate" }).click();
    await page.locator("tr.click").filter({ hasText: /V0004/ }).first().click();
    await page.getByRole("button", { name: "Real solids", exact: true }).click();
    await page.getByLabel("Deviations drawn").selectOption("20");
    await page.waitForTimeout(3000);
    await shoot(page, "step-variant");
  })(),
  (async () => {
    const page = await open(arm, "mechanics");
    await page.locator("label").filter({ hasText: /^Task/ }).locator("select").selectOption("point_to_point");
    for (const [i, j] of JOINTS.entries()) for (const [name, pose] of [["start", START], ["target", TARGET]]) await page.getByLabel(`${name} · ${j} (deg)`).fill((pose[i] * DEG).toFixed(1));
    await page.getByLabel("Payload at the end effector (kg)").fill("1");
    const loads = page.locator("section.panel").filter({ has: page.getByRole("heading", { name: "What this task asks of the drives" }) }).last();
    await loads.waitFor({ timeout: 30000 });
    await page.waitForTimeout(2500);
    await loads.screenshot({ path: `${out}/robot-table.png` });
    console.log("captured robot-table");
  })(),
  (async () => {
    const page = await open(arm, "workbench");
    await page.locator("canvas").first().waitFor({ timeout: 30000 });
    for (const [i, j] of JOINTS.entries()) await page.getByRole("slider", { name: new RegExp(j) }).first().fill(String(TARGET[i])).catch((e) => console.log(j, e.message.split("\n")[0]));
    await page.waitForTimeout(3000);
    await page.getByRole("button", { name: "Fit", exact: true }).click();
    await page.waitForTimeout(3500);
    await page.locator("canvas").first().screenshot({ path: `${out}/robot-arm.png`, style: ".viewport > :not(:has(canvas)) { visibility: hidden !important; }" });
    console.log("captured robot-arm");
  })(),
]);
await b.close();
