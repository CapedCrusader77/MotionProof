import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";

// End-to-end tests against the real backend and a fresh workspace (see playwright.config.ts).
// They drive the UI the way an engineer would and fail on any uncaught page error or a screen
// that falls into its error boundary.

const ROUTES = ["projects", "import", "workbench", "features", "tolerances", "process", "virtual",
  "mechanics", "budget", "asbuilt", "hardware", "calibration", "builder", "monitor", "adaptive", "robustness",
  "sensitivity", "investigate", "worstcase", "workspace", "degradation", "fidelity", "challenge",
  "tighter", "explore", "gates", "optimisation", "parts", "comparison", "versus", "trust", "reports", "benchmarks", "external", "settings"];

function watchErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  return errors;
}

test.describe.configure({ mode: "serial" });

// The app shows the public homepage until someone signs in. Each test opens a real server
// session for the test account (registered once) and marks the browser as signed in.
const ACCOUNT = { email: "e2e@lab.org", password: "e2e-password-1" };
test.beforeEach(async ({ page }) => {
  const r = await page.request.post("/api/v1/auth/register", { data: ACCOUNT });
  if (r.status() === 409) expect((await page.request.post("/api/v1/auth/login", { data: ACCOUNT })).ok()).toBe(true);
  else expect(r.status()).toBe(201);
  await page.addInitScript((email) => {
    try {
      const key = "motionproof.ui";
      const state = JSON.parse(localStorage.getItem(key) ?? "{}");
      if (!state.user) { state.user = email; localStorage.setItem(key, JSON.stringify(state)); }
    } catch { /* storage unavailable */ }
  }, ACCOUNT.email);
});

test("sign-in checks the password against the server", async ({ browser }) => {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto("/#/signin");
  await page.getByLabel("Email").fill(ACCOUNT.email);
  await page.getByLabel("Password", { exact: true }).fill("not-the-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("not correct");
  await page.getByLabel("Password", { exact: true }).fill(ACCOUNT.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await context.close();
});

test("shell loads and reports the backend healthy", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  // the stages of the work, and the screens of the one that is open
  for (const stage of ["Projects", "Model", "Tolerances", "Experiment", "Results", "Improve", "Evidence"])
    await expect(page.locator(".stage", { hasText: new RegExp(`^${stage}`) })).toBeVisible();
  await page.getByRole("button", { name: /^Evidence/ }).click();
  await page.getByRole("button", { name: "Benchmarks", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/reference problems/i);
  expect(errors).toEqual([]);
});

test("the public page counts a real run and lets the limit be moved", async ({ browser }) => {
  const context = await browser.newContext();
  const page = await context.newPage();
  const errors = watchErrors(page);
  await page.goto("/");
  const data = await (await page.request.get("/assets/motionproof/data.json")).json();
  const { passed, valid } = data.provenance.experiment;
  await expect(page.getByRole("heading", { name: `${passed} of ${valid.toLocaleString("en-GB")} assemblies meet every requirement` })).toBeAttached();
  const limit = page.getByRole("slider", { name: "Limit for Direction error at the tool" });
  await limit.focus();
  await page.keyboard.press("PageDown");
  const mm = Number(await limit.getAttribute("aria-valuenow"));
  expect(mm).toBeLessThan(2);
  const under = data.population.direction_error_ee.filter((v: number) => v * 1000 <= mm).length;
  await expect(page.getByText(`allowed, ${under} of ${valid.toLocaleString("en-GB")} assemblies stay within it`)).toBeVisible();
  await page.getByRole("tab", { name: "Improve" }).click();
  await expect(page.getByText("Spend where it counts.")).toBeVisible();
  expect(errors).toEqual([]);
  await context.close();
});

test("create a project and add the reference design through the UI", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/#/projects");
  await page.getByRole("button", { name: /New project|Create the first project/ }).first().click();
  await page.getByLabel("Name").fill("E2E project");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByText("E2E project").first()).toBeVisible();
  await page.getByRole("button", { name: "Add reference design" }).click();
  // geometry generation with the CAD kernel can take a while
  await expect(page.getByText("synthetic").first()).toBeVisible({ timeout: 90_000 });
  // someone who comes back without a selection finds the only project open
  if ((await (await page.request.get("/api/v1/projects")).json()).length === 1) {
    await page.evaluate(() => { const s = JSON.parse(localStorage.getItem("motionproof.ui") ?? "{}"); localStorage.setItem("motionproof.ui", JSON.stringify({ ...s, projectId: null, modelId: null })); });
    await page.goto("/?again#/projects");
    await expect(page.getByRole("heading", { level: 1, name: "E2E project" })).toBeVisible();
  }
  expect(errors).toEqual([]);
});

/** A screen loaded from nothing: a change of the hash alone would leave the one before in place. */
async function open(page: Page, route: string) {
  await page.goto(`/?${route}#/${route}`);
  await expect(page.getByRole("heading", { level: 1 }).first(), `screen ${route}`).toBeVisible();
  await page.waitForLoadState("networkidle");
}

/** Every screen from nothing, four at a time, each without an uncaught error. */
async function everyScreen(page: Page, check: (tab: Page, route: string) => Promise<void>) {
  const queue = [...ROUTES];
  await Promise.all(Array.from({ length: 4 }, async () => {
    const tab = await page.context().newPage();
    if (page.viewportSize()) await tab.setViewportSize(page.viewportSize()!);
    const errors = watchErrors(tab);
    for (let route = queue.shift(); route; route = queue.shift()) {
      await open(tab, route);
      await check(tab, route);
      expect(errors, `screen ${route}`).toEqual([]);
    }
    await tab.close();
  }));
}

test("every screen renders with a project and model selected", async ({ page }) => {
  const request = page.request;
  const projects = await (await request.get("/api/v1/projects")).json();
  const project = projects.find((p: { name: string }) => p.name === "E2E project");
  expect(project, "project created by the previous test").toBeTruthy();
  const detail = await (await request.get(`/api/v1/projects/${project.id}`)).json();
  const modelId = detail.models.find((m: { kind: string }) => m.kind === "reference_design").id;
  await page.context().addInitScript(([p, m]) => {
    localStorage.setItem("motionproof.ui", JSON.stringify({ projectId: p, modelId: m, theme: "light", user: "e2e@lab.org" }));
  }, [project.id, modelId]);
  await everyScreen(page, async (tab, route) => {
    await expect(tab.getByText("This screen failed to render"), `screen ${route}`).toHaveCount(0);
  });
});

test("a screen that needs a model offers the workspace's models and opens on a pick", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/#/tolerances");
  await expect(page.getByRole("heading", { name: "Tolerances needs a model" })).toBeVisible();
  const pick = page.locator(".choices button").filter({ hasText: "synthetic reference" }).first();
  await expect(pick).toBeVisible();
  await pick.click();
  await expect(page.getByText("Choose one to go on.")).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1, name: "Tolerances", exact: true })).toBeVisible();
  // the selection persists
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Tolerances", exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});

async function selectReferenceModel(page: Page) {
  const projects = await (await page.request.get("/api/v1/projects")).json();
  const project = projects.find((p: { name: string }) => p.name === "E2E project");
  const detail = await (await page.request.get(`/api/v1/projects/${project.id}`)).json();
  await page.context().addInitScript(([p, m]) => {
    localStorage.setItem("motionproof.ui", JSON.stringify({ projectId: p, modelId: m, theme: "dark", user: "e2e@lab.org" }));
  }, [project.id, detail.models.find((m: { kind: string }) => m.kind === "reference_design").id]);
}

// Launch real runs from the screens and wait for their results (small budgets keep them short).
test("process batch runs from the UI", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/process");
  const add = page.getByLabel("Add feature");
  await add.selectOption({ index: 1 });
  await page.getByLabel("Process", { exact: true }).fill("CNC turning");
  await page.getByLabel("Standard deviation").fill("0.003");
  await page.getByRole("button", { name: "Generate" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/of the parts miss|parts are within their limits/, { timeout: 120_000 });
  await expect(page.getByText("Where the scatter comes from")).toBeVisible();
  await expect(page.locator(".toast.error, .toasts .error")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("mechanical model runs a what-if stepper and a frequency response", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/mechanics");
  // edit without saving: the run uses the edits, the saved model is untouched
  await page.getByLabel("Drive type").selectOption("stepper");
  await expect(page.getByText("unsaved changes")).toBeVisible();
  await page.getByRole("button", { name: "Run task" }).click();
  await expect(page.getByText("Steps lost").first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/This run: stepper/)).toBeVisible();
  // a second run with the servo again is compared with the stepper run
  await page.getByLabel("Drive type").selectOption("servo");
  await page.locator("label.field", { has: page.locator("span", { hasText: /^Task$/ }) }).locator("select").selectOption("frequency_response");
  await page.getByRole("button", { name: "Run task" }).click();
  await expect(page.getByText(/Closed-loop gain/).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("FRF bandwidth").first()).toBeVisible();
  await expect(page.locator(".toast.error, .toasts .error")).toHaveCount(0);
  // how warm a stepper gets when the task is repeated: too warm, until it may rest
  await page.getByLabel("Drive type").selectOption("stepper");
  await page.getByText("Winding and heat").click();
  await field(page, "Task").selectOption("reversal");
  for (const [label, value] of [["Torque constant \\(N·m\\/A\\)", "0.3"], ["Resistance \\(Ω\\)", "2.4"], ["Thermal resistance \\(K\\/W\\)", "7"], ["Time constant \\(s\\)", "1500"], ["Winding up to \\(°C\\)", "60"]]) await field(page, label).fill(value);
  await expect(page.getByRole("heading", { name: /^The winding passes 60 °C after \d+ min$/ })).toBeVisible();
  await page.getByRole("button", { name: "Try it" }).click();
  await expect(page.getByRole("heading", { name: /^The winding settles at 5\d °C, below its 60 °C$/ })).toBeVisible();
  expect(errors).toEqual([]);
});

test("a STEP file becomes a moving joint whose real parts can vary", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  // import the example assembly; STEP says nothing about motion
  await page.goto("/#/import");
  await page.getByRole("button", { name: "Use the example hinge" }).click();
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await page.getByRole("button", { name: "Build the moving model" }).click({ timeout: 60_000 });

  // say what moves: the bearings that carry it are found and ticked
  const parts = page.getByRole("group", { name: "Moving parts" });
  await parts.getByText("arm", { exact: true }).click();
  await expect(page.getByLabel("Joint carried by cheek_B on arm")).toBeChecked();
  await expect(page.getByLabel("Joint carried by base_and_cheek_A on arm")).toBeChecked();
  await expect(page.getByRole("button", { name: "Build", exact: true })).toBeDisabled();
  await page.getByLabel("Material of arm").selectOption("Aluminium");
  await page.getByLabel("Joint name").fill("elbow");
  await page.getByRole("button", { name: "Build", exact: true }).click();
  await page.getByRole("button", { name: "Add drive to elbow" }).click();
  await page.getByRole("button", { name: "Run task" }).click();
  await expect(page.getByText(/This run: servo/)).toBeVisible({ timeout: 60_000 });

  // a tolerance on a real bearing seat moves the joint axis
  await page.goto("/#/tolerances");
  await page.getByRole("button", { name: "Add tolerance" }).click();
  for (const [label, value] of [["Id", "cheek_x"], ["Parameter", "position"], ["Nominal", "0"], ["Lower deviation", "-0.1"], ["Upper deviation", "0.1"],
    ["Low", "0.08"], ["High", "0.1"], ["Source", "example"]]) await page.getByLabel(label, { exact: true }).fill(value);
  await page.getByLabel("Characteristic").selectOption("position_x");
  await page.getByLabel("Feature").selectOption("solid_002_seat_1");
  await expect(page.getByLabel("Changes on the solid")).toHaveValue("offset_x");
  await expect(page.getByText(/this moves the joint axis in every simulation/)).toBeVisible();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.locator("tr.click").filter({ hasText: "cheek_x" })).toBeVisible();

  // the solid of one variant is changed and measured: the seat sits 80 to 100 um off
  await page.goto("/#/virtual");
  await page.getByRole("button", { name: "Generate" }).click();
  await page.locator("tr.click").first().click();
  await expect(page.getByText("Measured on the real solids")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("cell", { name: /^\+(8|9)\d(\.\d)?, 0$/ })).toBeVisible();
  await page.getByRole("button", { name: "Real solids" }).click();
  await expect(page.getByText(/the real parts of this variant, deviations drawn 50 times larger/)).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: /Changed parts as STEP/ }).click();
  expect((await download).suggestedFilename()).toMatch(/solid_002\.step$/);
  await expect(page.locator(".toast.error, .toasts .error")).toHaveCount(0);
  expect(errors).toEqual([]);
});

/** A form field by its exact label (a label that wraps a select also contains its options). */
const field = (page: Page, label: string) => page.locator("label.field").filter({ has: page.locator("span", { hasText: new RegExp(`^${label}$`) }) }).locator("select, input").first();

test("a linear axis goes from STEP to a pass rate in millimetres", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/import");
  await page.getByRole("button", { name: "Use the example linear axis" }).click();
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await page.getByRole("button", { name: "Build the moving model" }).click({ timeout: 60_000 });
  await page.getByRole("group", { name: "Moving parts" }).getByText("ram", { exact: true }).click();
  await field(page, "The part").selectOption("prismatic");
  await page.getByLabel("Joint name").fill("x");
  await page.getByLabel("Travel to (mm)").fill("100");
  await page.getByLabel("Material of ram").selectOption("Steel");
  await page.getByRole("button", { name: "Build", exact: true }).click();
  await page.getByRole("button", { name: "Add drive to x" }).click();
  await expect(page.getByLabel("Travel per turn (mm)")).toHaveValue("5");
  await page.getByRole("button", { name: "Run task" }).click();
  await expect(page.getByText(/This run: servo, motor encoder, 5 mm\/turn/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Joint position (mm)")).toBeVisible();

  // a tolerance that is only a number until it is told what it acts on; the unit is checked
  await page.goto("/#/tolerances");
  await page.getByRole("button", { name: "Add tolerance" }).click();
  for (const [label, value] of [["Id", "lead"], ["Parameter", "lead error"], ["Nominal", "0"], ["Lower deviation", "-0.2"], ["Upper deviation", "0.2"],
    ["Low", "-0.2"], ["High", "0.2"], ["Source", "example"]]) await page.getByLabel(label, { exact: true }).fill(value);
  await page.getByRole("button", { name: "Act on a drive parameter" }).click();
  await field(page, "Acts on").selectOption("lead_error");
  await page.getByRole("button", { name: "Use mm/m", exact: true }).click();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.locator("tr.click").filter({ hasText: "lead" }).first()).toBeVisible();
  await expect(page.getByText(/cannot influence simulation/)).toHaveCount(0);

  // 0.2 mm/m over at most 90 mm of travel is up to 18 um: a limit of 9 um splits the scenarios
  await page.goto("/#/builder");
  await page.getByLabel("Experiment name").fill("Lead error");
  await page.getByLabel("Samples").fill("30");
  await field(page, "Task").selectOption("workspace_sweep");
  await expect(page.getByRole("button", { name: "Launch experiment" })).toBeDisabled(); // no requirement yet
  await page.getByRole("button", { name: /End-effector error max/ }).click({ timeout: 30_000 });
  await page.getByLabel("Limit", { exact: true }).fill("0.009");
  await page.getByRole("button", { name: "Launch experiment" }).click();
  await expect(page.getByText("Completed").first()).toBeVisible({ timeout: 90_000 });
  await page.goto("/#/robustness");
  await expect(page.getByText("End-effector error max ≤ 9 µm")).toBeVisible();
  const found = (await page.getByRole("heading", { level: 1 }).textContent())!.match(/^(\d+) of 30 assemblies meet every requirement$/);
  expect(found, "the heading states how many pass").toBeTruthy();
  expect(Number(found![1])).toBeGreaterThan(3);
  expect(Number(found![1])).toBeLessThan(27);
  // one assembly, simulated again and played back beside the nominal machine
  await page.locator("tr.click", { hasText: /^S\d{6}/ }).first().click();
  await expect(page.getByRole("slider", { name: "Moment of the run" })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await expect(page.locator(".toast.error, .toasts .error")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("every analysis of an experiment is launched from its screen", async ({ page }) => {
  const errors = watchErrors(page);
  const get = async (path: string) => (await page.request.get(`/api/v1${path}`)).json();
  let state: Record<string, string> = {};
  for (const p of await get("/projects")) {
    const e = (await get(`/projects/${p.id}`)).experiments.find((x: { name: string }) => x.name === "Lead error");
    if (e) state = { projectId: p.id, modelId: e.model_id, experimentId: e.id };
  }
  await page.addInitScript((s) => localStorage.setItem("motionproof.ui", JSON.stringify({ ...s, theme: "dark", user: "e2e@lab.org" })), state);

  await page.goto("/#/virtual");
  await page.getByRole("button", { name: "Generate" }).click();
  await expect(page.locator("tr.click")).toHaveCount(20);
  await page.goto("/#/investigate");
  await page.getByRole("button", { name: /^Investigate S/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/S\d{6}/);
  await expect(page.getByText(/with one dimension as designed$/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Joint position (mm)")).toBeVisible(); // the axis slides: no degrees
  await page.goto("/#/gates");
  await page.getByRole("combobox", { name: "Gate on another dimension" }).selectOption({ index: 1 });
  await page.getByRole("slider", { name: /^Upper end of the band/ }).focus();
  for (let i = 0; i < 12; i++) await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Behind this gate");
  // a gauge that may be wrong
  await page.getByLabel(/^Uncertainty of the gauge/).fill("0.002");
  await expect(page.getByText(/because of the gauge/)).toBeVisible();
  await expect(page.getByText("Where matching parts helps most")).toHaveCount(0); // one dimension has no partner
  await page.getByLabel("Assemblies to simulate").fill("10");
  await page.getByRole("button", { name: "Check with fresh assemblies" }).click();
  await expect(page.getByText(/from 10 new assemblies/)).toBeVisible({ timeout: 60_000 });
  await page.goto("/#/sensitivity");
  await page.getByRole("tab", { name: "By mechanism" }).click();
  await page.getByLabel("Assemblies to simulate again").fill("10");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByRole("row", { name: /^Error of the transmission/ })).toBeVisible({ timeout: 60_000 });
  await page.goto("/#/budget");
  await page.getByRole("button", { name: "Split up the error" }).click();
  await expect(page.getByText("How much of each there is")).toBeVisible({ timeout: 60_000 });
  await page.goto("/#/worstcase");
  await field(page, "Evaluation budget").fill("12");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText("Fresh confirmation run")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/^matches$/i)).toBeVisible();
  await page.goto("/#/fidelity");
  await page.getByRole("button", { name: "Compare L1 and L2" }).click();
  await expect(page.getByText("L1 versus L2 on 10 variants")).toBeVisible({ timeout: 60_000 });
  await page.goto("/#/workspace");
  await expect(field(page, "Positions · x \\(mm\\)")).toHaveValue("0, 25, 50, 75, 100");
  await field(page, "Assemblies").fill("5");
  await page.getByRole("button", { name: "Compute" }).click();
  await expect(page.getByText("Level 2 check of the worst poses")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("cell", { name: "x 100 mm" })).toBeVisible();
  await page.goto("/#/comparison");
  await page.getByRole("group", { name: "Tolerances to scale" }).locator(".picks-list input").first().check();
  await page.getByLabel("Assemblies each").fill("20");
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await expect(page.getByText("All requirements met")).toBeVisible({ timeout: 60_000 });
  // the same experiment once more: every assembly is compared with itself, and nothing changed
  const { manifest } = await get(`/experiments/${state.experimentId}`);
  const again = await (await page.request.post("/api/v1/experiments", { data: { model_id: state.modelId, config: { ...manifest.config, name: "Lead error again" } } })).json();
  const job = await (await page.request.post(`/api/v1/experiments/${again.id}/run`, { data: {} })).json();
  await expect.poll(async () => (await get(`/jobs/${job.id}`)).status, { timeout: 60_000 }).toBe("completed");
  await page.goto("/#/versus");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("As many pass as before");
  await expect(page.getByText("Nothing. It is the same experiment twice.")).toBeVisible();
  // the report can be read sheet by sheet before it is saved
  await page.goto("/#/reports");
  await page.getByRole("button", { name: /^Sheet 1 of/ }).click({ timeout: 60_000 });
  const sheet = page.getByRole("dialog", { name: /^Sheet/ });
  await expect(sheet.getByRole("img", { name: "Sheet 1 of the report" })).toBeVisible();
  await expect.poll(() => sheet.getByRole("img").evaluate((i) => (i as HTMLImageElement).naturalWidth)).toBeGreaterThan(900);
  await page.keyboard.press("ArrowRight");
  await expect(sheet.getByRole("img", { name: "Sheet 2 of the report" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(page.locator(".toast.error, .toasts .error")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("an experiment is made longer, noted, predicts a batch and is deleted", async ({ page }) => {
  const errors = watchErrors(page);
  const get = async (path: string) => (await page.request.get(`/api/v1${path}`)).json();
  const all = async () => (await get("/experiments")) as { id: string; name: string; note: string; project_id: string; model_id: string; summary: { scenarios: { completed: number } } }[];
  const e = (await all()).find((x) => x.name === "Lead error")!;
  const n = e.summary.scenarios.completed;
  await page.addInitScript((s) => { if (!localStorage.getItem("motionproof.ui")?.includes("experimentId")) localStorage.setItem("motionproof.ui", JSON.stringify({ ...s, user: "e2e@lab.org" })); }, { projectId: e.project_id, modelId: e.model_id, experimentId: e.id });

  await page.goto("/#/robustness");
  await page.getByLabel("Machines to build").fill("8");
  await expect(page.getByText(/^\d+( to \d+)? of 8 will miss a requirement/)).toBeVisible();
  await page.getByLabel("Good ones needed").fill("3");
  await expect(page.getByText(/to have 3 good ones/)).toBeVisible();
  await expect(page.getByText(/takes at least 59 assemblies; there are 30/)).toBeVisible();
  await page.getByRole("button", { name: "Make it more certain" }).click();
  await field(page, "Assemblies in all").fill(String(n + 5));
  await page.getByRole("button", { name: "Simulate 5 more" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `All ${n + 5} assemblies are simulated` })).toBeVisible({ timeout: 60_000 });
  // the header follows the run to its end
  await expect(page.getByRole("navigation", { name: "Main navigation" }).getByText(`${n + 5} assemblies`)).toBeVisible();
  const longer = (await all()).find((x) => x.name === `Lead error, ${n + 5} assemblies`)!;
  const [a, b] = await Promise.all([e, longer].map(async (x) => (await get(`/experiments/${x.id}/results`)).results));
  expect(b.slice(0, n)).toEqual(a);

  // the project as a file, opened again as another project
  await page.goto("/#/projects");
  await page.getByRole("button", { name: "Change this project" }).click();
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("menuitem", { name: "Save as a file" }).click()]);
  expect(file.suggestedFilename()).toMatch(/\.motionproof\.zip$/);
  const projects = (await get("/projects")).length;
  await page.getByLabel("Project file").setInputFiles(await file.path());
  await expect(page.getByText(/is opened as a new project/)).toBeVisible({ timeout: 60_000 });
  const copies = (await all()).filter((x) => x.name === e.name);
  expect([(await get("/projects")).length - projects, copies.length]).toEqual([1, 2]);
  const copy = copies.find((x) => x.id !== e.id)!;
  expect((await get(`/experiments/${copy.id}/results`)).results).toEqual(a);
  await page.request.delete(`/api/v1/projects/${copy.project_id}?confirm=${copy.project_id}`);
  await page.evaluate((s) => localStorage.setItem("motionproof.ui", JSON.stringify({ ...s, user: "e2e@lab.org" })), { projectId: e.project_id, modelId: e.model_id, experimentId: e.id });
  await page.goto(`/?back#/projects?experiment=${longer.id}`);
  await page.getByRole("button", { name: `Change ${longer.name}` }).click();
  await page.keyboard.press("Enter"); // the first entry has the keyboard
  await page.getByLabel("Name").fill("Lead error, longer");
  await page.getByLabel("Note (optional)").fill("five more");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("row", { name: /Lead error, longer/ }).getByText("five more")).toBeVisible();
  await page.getByRole("button", { name: "Change Lead error, longer" }).click();
  await page.getByRole("menuitem", { name: "Delete experiment" }).click();
  await page.getByRole("button", { name: "Delete permanently" }).click();
  await expect(page.getByRole("row", { name: /Lead error, longer/ })).toHaveCount(0);
  expect((await all()).map((x) => x.id)).not.toContain(longer.id);
  expect((await all()).map((x) => x.id)).toContain(e.id);
  expect(errors).toEqual([]);
});

test("two dimensions are sorted into classes and mated", async ({ page }) => {
  const errors = watchErrors(page);
  const projects = await (await page.request.get("/api/v1/projects")).json();
  const project = projects.find((p: { name: string }) => p.name === "E2E project");
  const model = (await (await page.request.get(`/api/v1/projects/${project.id}`)).json()).models.find((m: { kind: string }) => m.kind === "reference_design");
  const post = async (path: string, data: unknown) => (await page.request.post(`/api/v1${path}`, { data })).json();
  const e = await post("/experiments", { model_id: model.id, config: { name: "To match", sampling: { samples: 24, seed: 2 }, task: { type: "reversal", joint: "shoulder", target: { shoulder: 1.5708 } },
    constraints: [{ name: "direction", metric: "direction_error_ee", op: "<=", limit: 0.0018 }] } });
  const job = await post(`/experiments/${e.id}/run`, {});
  await expect.poll(async () => (await (await page.request.get(`/api/v1/jobs/${job.id}`)).json()).status, { timeout: 60_000 }).toBe("completed");
  await page.addInitScript((s) => localStorage.setItem("motionproof.ui", JSON.stringify({ ...s, user: "e2e@lab.org" })), { projectId: project.id, modelId: model.id, experimentId: e.id });
  // any two against each other, and the assembly behind a mark
  await page.goto("/#/explore");
  await expect(page.getByRole("img", { name: /^Direction error at the end effector, mm against .*, 24 points$/ })).toBeVisible();
  await page.getByLabel("What goes across").selectOption("d:output_friction");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Direction error at the end effector against output friction");
  await page.getByRole("button", { name: "Share that passes" }).click();
  await expect(page.getByRole("img", { name: /^Share of assemblies that pass by Output friction, N·m/ })).toBeVisible();
  // closer zones from the stored assemblies, then with fresh ones
  await page.goto("/#/tighter");
  const zone = page.getByRole("slider", { name: "Width of Output friction" });
  await zone.focus();
  for (let i = 0; i < 8; i++) await page.keyboard.press("ArrowLeft");
  await expect(zone).toHaveValue("60");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/^With this zone closer [\d.]+.% would pass instead of [\d.]+.%$/);
  await page.getByLabel("Assemblies each").fill("10");
  await page.getByRole("button", { name: "Check with fresh assemblies" }).click();
  await expect(page.getByText(/from 10 new assemblies/)).toBeVisible({ timeout: 60_000 });
  // the same assemblies against a limit that all of them meet
  await page.goto("/#/robustness");
  await page.getByRole("button", { name: "Other requirements" }).click();
  await page.getByLabel("Limit of Direction").fill("50");
  await page.getByRole("button", { name: "Judge again" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "All 24 assemblies meet every requirement" })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: /^\d+ of 24 assemblies/ })).toBeVisible();
  // the machine is changed: the same experiment once more, each assembly against itself
  const spec = (await (await page.request.get(`/api/v1/models/${model.id}`)).json()).spec;
  spec.drives.shoulder.friction = 0.1;
  await post("/mechanics/configure", { model_id: model.id, drives: spec.drives });
  await page.goto("/?changed#/robustness");
  await page.getByRole("button", { name: "Run it again on the model as it is now" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "All 24 assemblies are simulated" })).toBeVisible({ timeout: 60_000 });
  await page.goto("/?changed#/versus");
  await expect(page.getByText(/^Both have the same 24 assemblies/)).toBeVisible();
  await expect(page.getByRole("row", { name: /Drive of shoulder/ }).first()).toContainText("0.1");
  spec.drives.shoulder.friction = 0.05;
  await post("/mechanics/configure", { model_id: model.id, drives: spec.drives });
  // a new experiment that starts from this one
  await page.goto("/#/builder");
  await page.getByLabel("Start from an experiment").selectOption({ label: "To match" });
  await expect(page.getByLabel("Experiment name")).toHaveValue(/^To match, run 3$/);
  await expect(page.getByLabel("Samples")).toHaveValue("24");
  await expect(page.getByLabel("Limit", { exact: true })).toHaveValue("1.8");
  await page.goto(`/#/gates?experiment=${e.id}`);
  await page.getByLabel("Classes").selectOption("2");
  await expect(page.getByText(/too few to choose a pair for 2 classes/)).toBeVisible();
  await page.getByLabel("Dimension to sort by").selectOption("output_shaft_diameter");
  await page.getByLabel("Dimension to mate it with").selectOption("bearing_bore_diameter");
  await page.getByRole("button", { name: "Match these" }).click();
  await expect(page.getByText("2 classes, large with large")).toBeVisible();
  await expect(page.getByText(/^Sort output shaft diameter at [\d.]+ mm and bearing bore diameter at [\d.]+ mm\.$/)).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("With matched parts");
  await page.getByLabel("Assemblies to simulate").fill("10");
  await page.getByRole("button", { name: "Check with fresh assemblies" }).click();
  await expect(page.getByText(/from 10 new assemblies/)).toBeVisible({ timeout: 60_000 });
  expect(errors).toEqual([]);
});

test("links say what is open, and the keyboard finds its way", async ({ page }) => {
  const errors = watchErrors(page);
  const e = ((await (await page.request.get("/api/v1/experiments")).json()) as { id: string; name: string }[]).find((x) => x.name === "Lead error")!;
  // nothing remembered: the address alone has to do
  await page.goto(`/#/robustness?experiment=${e.id}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("of 30 assemblies meet every requirement");
  await page.locator("tr.click").filter({ hasText: /S\d{6}/ }).first().click();
  await expect(page).toHaveURL(new RegExp(`experiment=${e.id}&assembly=S\\d{6}$`));
  const assembly = page.url().slice(-7);
  const other = await page.context().newPage();
  await other.goto(page.url());
  await expect(other.getByRole("heading", { level: 2, name: new RegExp(`^Assembly ${assembly}`) })).toBeVisible();
  await other.close();
  // back closes the assembly again
  await page.goBack();
  await expect(page).toHaveURL(new RegExp(`experiment=${e.id}$`));
  await expect(page.getByRole("heading", { level: 2, name: /^Assembly S/ })).toHaveCount(0);
  // another study in between: back returns to the one before
  await page.keyboard.press("]");
  await expect(page).toHaveURL(new RegExp(`#/sensitivity\\?experiment=${e.id}$`));
  await page.getByRole("button", { name: /Lead error/ }).first().click();
  await page.locator(".study-row").filter({ hasNotText: "Lead error" }).first().click();
  await expect(page).not.toHaveURL(new RegExp(`experiment=${e.id}`));
  await page.goBack();
  await expect(page).toHaveURL(new RegExp(`#/sensitivity\\?experiment=${e.id}$`));
  await expect(page.locator(".study-button")).toContainText("Lead error");
  await page.keyboard.press("2");
  await expect(page).toHaveURL(/#\/workbench\?experiment=/);
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  // a link into another workspace
  await page.goto("/?far#/robustness?experiment=EXP_999");
  await expect(page.getByText(/EXP_999, which is not in this workspace/)).toBeVisible();
  expect(errors).toEqual([]);
});

const GANTRY = `<mujoco model="gantry"><compiler angle="radian"/><worldbody>
<geom name="table" type="box" size="0.25 0.2 0.01" pos="0.15 0 -0.03" contype="0" conaffinity="0"/>
<body name="bridge"><joint name="x" type="slide" axis="1 0 0" range="0 0.3" limited="true"/><geom type="box" size="0.04 0.15 0.02" mass="4" contype="0" conaffinity="0"/>
<body name="head"><joint name="y" type="slide" axis="0 1 0" range="0 0.2" limited="true"/><geom type="box" size="0.03 0.03 0.03" mass="1.5" contype="0" conaffinity="0"/>
<body name="wrist"><joint name="c" type="hinge" axis="0 0 1"/><geom type="sphere" size="0.01" mass="0.3" contype="0" conaffinity="0"/></body></body></body>
</worldbody></mujoco>`;

test("a robot is imported from the folder it was published in", async ({ page }, info) => {
  const errors = watchErrors(page);
  // the model lies below other XML files, finds its mesh by a package path and names a second file
  const folder = info.outputPath("arm_description");
  for (const d of ["urdf", "meshes"]) mkdirSync(join(folder, d), { recursive: true });
  writeFileSync(join(folder, "package.xml"), "<package><name>arm_description</name></package>");
  writeFileSync(join(folder, "world.xml"), "<mujoco model='world'><worldbody><geom type='box' size='1 1 1'/></worldbody></mujoco>");
  const v = [[0, -20, -20], [400, -20, -20], [400, 20, -20], [0, 20, -20], [0, -20, 20], [400, -20, 20], [400, 20, 20], [0, 20, 20]];
  const f = [[1, 3, 2], [1, 4, 3], [5, 6, 7], [5, 7, 8], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 4, 8], [3, 8, 7], [4, 1, 5], [4, 5, 8]];
  writeFileSync(join(folder, "meshes", "link.obj"), [...v.map((p) => `v ${p.map((x) => x / 1000).join(" ")}`), ...f.map((t) => `f ${t.join(" ")}`)].join("\n"));
  writeFileSync(join(folder, "urdf", "arm.urdf"), `<robot name="arm"><link name="base"/><link name="link">
    <collision><geometry><mesh filename="package://arm_description/meshes/link.obj"/></geometry></collision></link>
    <joint name="shoulder" type="revolute"><parent link="base"/><child link="link"/><axis xyz="0 1 0"/><limit lower="-1" upper="1" effort="1" velocity="1"/></joint></robot>`);
  await selectReferenceModel(page);
  await page.goto("/#/import");
  await page.getByRole("button", { name: "Use the example robot arm" }).click();
  await expect(page.getByText("arm.urdf", { exact: true })).toBeVisible();
  await page.getByLabel("Folder").setInputFiles(folder);
  const choice = page.locator("label.field", { hasText: "Model file" }).locator("select");
  await expect(choice).toHaveValue("arm_description/urdf/arm.urdf");
  await expect(choice.locator("option")).toHaveCount(2); // package.xml is no model
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await page.getByRole("button", { name: "Open in workbench" }).click();
  await page.getByText("link", { exact: true }).first().click();
  await expect(page.getByText("640 g")).toBeVisible(); // 0.4 x 0.04 x 0.04 m at 1000 kg/m3
  // a first drive is sized for the joint: the loads are shown at once, and the first run holds
  await page.goto("/#/mechanics");
  await page.getByRole("button", { name: "Add drive to shoulder" }).click();
  const loads = page.locator("tbody tr").filter({ hasText: /^shoulder/ }).filter({ hasText: "N·m" });
  await expect(loads.getByText(/^\d+\s?%$/)).toHaveCount(3);
  await page.getByRole("button", { name: "Run task" }).click();
  await expect(page.getByText("Torque utilisation peak")).toBeVisible();
  expect(errors).toEqual([]);
});

test("every joint of an imported machine can be driven, held and traced", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/import");
  await page.locator("input[type=file]").first().setInputFiles({ name: "gantry.xml", mimeType: "text/xml", buffer: Buffer.from(GANTRY) });
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await page.getByRole("button", { name: "Open in workbench" }).click();
  await expect(page.getByText("fixed parts")).toBeVisible();  // the machine's own frame is drawn too
  await page.goto("/#/mechanics");
  await page.getByRole("button", { name: "Add drive to x" }).click();
  await page.getByRole("button", { name: "Add drive to y" }).click();
  await expect(page.getByText(/^C has no drive and is not held/)).toBeVisible();
  await page.getByRole("button", { name: "Hold c" }).click();
  await expect(page.getByText(/no drive and is not held/)).toHaveCount(0);
  // the last link of the chain is reported by default, and the point on it can be chosen
  await expect(page.locator("label.field", { hasText: "Position errors are reported" }).locator("select")).toHaveValue("wrist");
  await page.getByLabel("Reported point X").fill("80");
  await page.getByRole("button", { name: "Set point" }).click();
  await expect(page.getByRole("button", { name: "Set point" })).toBeDisabled();
  await field(page, "Joint").selectOption("y");
  await page.getByRole("button", { name: "Run task" }).click();
  await expect(page.getByText("Joint shown")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("tab", { name: "y", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: "x", exact: true }).click();
  await expect(page.locator(".toast.error, .toasts .error")).toHaveCount(0);
  // both screws get the same play in one go
  await page.goto("/#/tolerances");
  await page.getByRole("button", { name: "For several joints" }).click();
  const form = page.getByRole("dialog", { name: "Tolerance for several joints" });
  await form.getByLabel("Upper deviation").fill("0.02");
  await form.getByLabel("Source").fill("screw catalogue");
  await form.getByRole("button", { name: "Add 2 tolerances" }).click();
  await expect(page.locator("tr.click")).toHaveCount(2);
  await expect(page.getByText("x_backlash").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("adaptive experiment runs from the UI", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/adaptive");
  await page.getByLabel("Limit (mm)").fill("5");
  await page.getByLabel("Initial simulations").fill("6");
  await page.getByLabel("Simulation budget").fill("8");
  await page.getByLabel("Assemblies predicted").fill("200");
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByText("Surrogate PREDICTION")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("8", { exact: true }).first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("degradation projection runs from the UI", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/degradation");
  await page.getByLabel("Add mechanism").selectOption("backlash");
  await page.getByLabel("Rate per cycle").fill("0.000000001");
  await page.getByLabel("≤ limit (mm)").fill("10");
  await page.getByLabel("Cycles", { exact: true }).fill("0, 500000, 1000000");
  await page.getByRole("button", { name: "Project", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/stays within its limit up to 1,000,000 cycles/, { timeout: 90_000 });
  await expect(page.getByText(/MODEL-BASED PROJECTION/)).toBeVisible();
  expect(errors).toEqual([]);
});

test("account panel changes the password", async ({ page }) => {
  await page.goto("/#/settings");
  await expect(page.getByText("Administrator").first()).toBeVisible();
  await page.getByLabel("Current password").fill(ACCOUNT.password);
  await page.getByLabel("New password", { exact: true }).fill("e2e-password-2");
  await page.getByLabel("New password again").fill("e2e-password-2");
  // wait for the server's answer, not just a toast: hashing takes a moment, and the next test signs
  // in with the original password as soon as this one ends
  const answered = () => page.waitForResponse((r) => r.url().endsWith("/account/password") && r.request().method() === "POST");
  let reply = answered();
  await page.getByRole("button", { name: "Change password" }).click();
  expect((await reply).status()).toBe(200);
  // put it back so later tests can sign in
  await page.getByLabel("Current password").fill("e2e-password-2");
  await page.getByLabel("New password", { exact: true }).fill(ACCOUNT.password);
  await page.getByLabel("New password again").fill(ACCOUNT.password);
  reply = answered();
  await page.getByRole("button", { name: "Change password" }).click();
  expect((await reply).status()).toBe(200);
});

test("a screen whose file vanished after a rebuild reloads and opens", async ({ page }) => {
  await selectReferenceModel(page);
  let blocked = 0;
  await page.route(/manufacturing-[^/]*\.js$/, (route) => (blocked++ === 0 ? route.fulfill({ status: 404, body: "" }) : route.continue()));
  await page.goto("/#/tolerances");
  await expect(page.getByRole("heading", { level: 1, name: "Tolerances", exact: true })).toBeVisible({ timeout: 30_000 });
  expect(blocked).toBeGreaterThanOrEqual(2);
});

test("command palette navigates", async ({ page }) => {
  await page.goto("/#/projects");
  // the shell (and its shortcut) mounts once the server has confirmed the session
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await page.keyboard.press("Control+k");
  const box = page.getByRole("dialog").getByRole("combobox").first();
  await expect(box).toBeVisible();
  await box.fill("Benchmarks");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/benchmarks/);
});

test("theme toggle switches and persists", async ({ page }) => {
  await page.goto("/#/projects");
  const before = await page.evaluate(() => document.documentElement.dataset.theme);
  await page.getByRole("button", { name: /Switch to (dark|light) theme/ }).click();
  const after = await page.evaluate(() => document.documentElement.dataset.theme);
  expect(after).not.toBe(before);
  await page.reload();
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe(after);
});

test("invalid tolerance input is reported, not accepted", async ({ page }) => {
  const r = await page.request.post("/api/v1/tolerances", { data: { not_a_field: 1 } });
  expect(r.status()).toBeGreaterThanOrEqual(400);
  expect(r.status()).toBeLessThan(500);
});

test("limits come from an ISO class and the spread from Cp and Cpk", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/tolerances");
  await page.locator("tr.click").filter({ hasText: "output_shaft_diameter" }).click();
  await page.getByLabel(/^ISO class/).fill("k6");
  await page.getByRole("button", { name: "Take its limits" }).click();
  await expect(page.getByText("8 k6, a shaft: +10 / +1 µm.")).toBeVisible();
  await expect(page.getByLabel("Upper deviation")).toHaveValue("0.01");
  await expect(page.getByLabel("Lower truncation")).toHaveValue("8.001");
  await page.getByText("From Cp and Cpk").click();
  await page.getByLabel("Cp", { exact: true }).fill("1.5");
  await page.getByLabel("Cpk", { exact: true }).fill("1");
  await page.getByLabel("Mean lies").selectOption("high");
  await page.getByRole("button", { name: "Take them" }).click();
  await expect(page.getByLabel("Mean", { exact: true })).toHaveValue("8.007"); // 5.5 + (1 - 1 / 1.5) 4.5 um
  await expect(page.getByLabel("Standard deviation")).toHaveValue("0.001");
  await expect(page.getByLabel("Lower truncation")).toHaveCount(0); // the indices speak of parts outside the limits
  await page.getByLabel(/^ISO class/).fill("k99");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/There is no grade 99/)).toBeVisible();
  expect(errors).toEqual([]);
});

test("a saved change is found in the history and undone", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/mechanics");
  const stiffness = field(page, "Stiffness \\(N·m\\/rad\\)");
  const before = await stiffness.inputValue();
  await stiffness.fill("1234");
  await page.getByRole("button", { name: "Save parameters" }).click();
  await expect(page.getByText("unsaved changes")).toHaveCount(0);
  await page.getByRole("button", { name: "History", exact: true }).click();
  const list = page.getByRole("dialog", { name: "History of this model" });
  await expect(list.getByRole("row", { name: /Gearbox stiffness/ }).first()).toContainText("1234");
  await list.getByRole("button", { name: "Undo this change" }).click();
  await expect(list).toHaveCount(0);
  await expect(stiffness).toHaveValue(before);
  expect(errors).toEqual([]);
});

test("tolerances are read back from a spreadsheet after a look at the changes", async ({ page }) => {
  const errors = watchErrors(page);
  await selectReferenceModel(page);
  await page.goto("/#/tolerances");
  await page.getByRole("button", { name: "As a table" }).click();
  const dialog = page.getByRole("dialog", { name: "Tolerances as a table" });
  const file = (text: string) => ({ name: "tolerances.csv", mimeType: "text/csv", buffer: Buffer.from(text) });
  await dialog.locator("input[type=file]").setInputFiles(file("id;upper;lower\ns1_pin_radial_0;thin;\n"));
  await expect(dialog.getByText("Line 2, s1_pin_radial_0: upper: 'thin' is not a number")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Write the changes" })).toBeDisabled();
  await dialog.locator("input[type=file]").setInputFiles(file("id;upper;lower\ns1_pin_radial_0;0,01;-0,01\n"));
  await expect(dialog.getByText("The distribution follows the new limits")).toBeVisible();
  await expect(dialog.getByText("26 tolerances are not in the table and stay as they are.")).toBeVisible();
  await dialog.getByRole("button", { name: "Write 1 change" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator("tr.click", { hasText: "s1_pin_radial_0" })).toContainText("±0.01");
  expect(errors).toEqual([]);
});

test("no screen overflows sideways on a phone", async ({ page }) => {
  await selectReferenceModel(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await everyScreen(page, async (tab, route) => {
    const over = await tab.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(over, `screen ${route}`).toBeLessThanOrEqual(1);
  });
  // every screen can still be reached: the stages move into one sheet
  await open(page, "projects");
  await page.getByRole("button", { name: "All screens" }).click();
  await page.getByRole("dialog", { name: "All screens" }).getByRole("button", { name: /^Reports/ }).click();
  await expect(page).toHaveURL(/#\/reports/);
});
