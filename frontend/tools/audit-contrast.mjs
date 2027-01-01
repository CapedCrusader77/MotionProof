// Text-contrast audit of the app in both themes, against a running server (WCAG AA: 4.5:1, or
// 3:1 for large text). For every visible text node, those in figures included, it composites the
// text colour over the real background and reports anything below the threshold. Exit code 1 if any.
//
//   node tools/audit-contrast.mjs http://127.0.0.1:8790            (a local server without sign-in)
//   MP_EMAIL=you@lab.org MP_PASSWORD=... node tools/audit-contrast.mjs http://127.0.0.1:8790
//
// MP_PROJECT, MP_MODEL and MP_EXPERIMENT name what is opened (default: the first of each). With
// nothing in the workspace the screens show empty states and little is checked.
import { chromium } from "@playwright/test";

const base = process.argv[2] ?? "http://127.0.0.1:8790";
const SCREENS = ["projects", "import", "workbench", "features", "tolerances", "process", "virtual", "mechanics", "budget", "versus", "asbuilt", "hardware", "calibration", "builder", "monitor", "adaptive",
  "robustness", "sensitivity", "investigate", "worstcase", "workspace", "degradation", "fidelity", "challenge", "tighter", "explore", "gates", "optimisation", "parts", "comparison", "trust", "reports", "benchmarks", "external", "settings"];
const PAGES = 4;  // screens looked at at the same time

const browser = await chromium.launch({ channel: process.env.MP_E2E_CHANNEL, executablePath: process.env.MP_E2E_BROWSER, args: ["--use-gl=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
if (process.env.MP_EMAIL) {
  const login = await ctx.request.post(`${base}/api/v1/auth/login`, { data: { email: process.env.MP_EMAIL, password: process.env.MP_PASSWORD } });
  if (!login.ok()) throw new Error(`sign-in failed (${login.status()})`);
}

const audit = (page) => page.evaluate(() => {
  // computed colours come as rgb()/rgba(), or color(srgb r g b / a) for color-mix() results
  const parse = (c) => {
    const srgb = c.match(/color\(srgb ([^)]+)\)/);
    if (srgb) { const [r, g, b, a = 1] = srgb[1].split(/[ /]+/).filter(Boolean).map(Number); return { r: r * 255, g: g * 255, b: b * 255, a }; }
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return { r: 0, g: 0, b: 0, a: 0 };
    const [r, g, b, a = 1] = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    return { r, g, b, a };
  };
  const lum = ({ r, g, b }) => { const f = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const over = (t, bo) => ({ r: t.r * t.a + bo.r * (1 - t.a), g: t.g * t.a + bo.g * (1 - t.a), b: t.b * t.a + bo.b * (1 - t.a), a: 1 });
  const bgOf = (el) => {
    const stack = [];
    for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c.a > 0) { stack.push(c); if (c.a === 1) break; } }
    let acc = { r: 255, g: 255, b: 255, a: 1 };
    for (const c of stack.reverse()) acc = over(c, acc);
    return acc;
  };
  const out = [];
  let checked = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walker.nextNode());) {
    const text = n.textContent.trim(), el = n.parentElement;
    if (!text || !el || el.closest("canvas,script,style,title,option,.skip-link,.sr-only,[disabled],[aria-disabled=true]")) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 2 || box.height < 2) continue;
    const cs = getComputedStyle(el), svg = el.closest("svg");
    if (cs.visibility === "hidden" || cs.display === "none" || +cs.opacity === 0) continue;
    const bg = bgOf(svg ? svg.parentElement : el), fg = over(parse(svg ? cs.fill : cs.color), bg);
    const ratio = (Math.max(lum(fg), lum(bg)) + 0.05) / (Math.min(lum(fg), lum(bg)) + 0.05);
    const size = parseFloat(cs.fontSize), large = size >= 24 || (size >= 18.66 && +cs.fontWeight >= 700);
    checked++;
    if (ratio < (large ? 3 : 4.5)) out.push({ ratio: +ratio.toFixed(2), text: text.slice(0, 30), cls: ((svg ? "svg " : "") + (el.className?.baseVal ?? el.className?.toString() ?? "") || el.tagName).slice(0, 40), color: svg ? cs.fill : cs.color });
  }
  return { app: !!document.querySelector(".stages"), checked, out };
});

const get = async (path) => (await ctx.request.get(`${base}/api/v1${path}`)).json();
const project = process.env.MP_PROJECT ?? (await get("/projects"))[0]?.id;
const detail = project ? await get(`/projects/${project}`) : { models: [], experiments: [] };
const experiment = process.env.MP_EXPERIMENT ?? detail.experiments.find((e) => e.summary)?.id ?? null;
const model = process.env.MP_MODEL ?? detail.experiments.find((e) => e.id === experiment)?.model_id ?? detail.models[0]?.id ?? null;

let failures = 0;
for (const theme of ["dark", "light"]) {
  const seen = new Map(), queue = [...SCREENS];
  let texts = 0;
  await Promise.all(Array.from({ length: PAGES }, async () => {
    const page = await ctx.newPage();
    await page.addInitScript(([t, e, p, m, x]) => localStorage.setItem("motionproof.ui", JSON.stringify({ projectId: p, modelId: m, experimentId: x, theme: t, ...(e ? { user: e } : {}) })), [theme, process.env.MP_EMAIL ?? null, project, model, experiment]);
    while (queue.length) {
      const key = queue.shift();
      await page.goto(`${base}/#/${key}`);
      await page.waitForSelector("h1", { timeout: 30000 }).catch(() => undefined);
      await page.waitForFunction(() => !/Loading|Reading the|Analysing|Collecting|Assembling/.test(document.body.innerText), null, { timeout: 30000 }).catch(() => undefined);
      await page.waitForTimeout(500);
      const r = await audit(page);
      if (!r.app) throw new Error(`the app did not render on ${key} (signed out?)`);
      texts += r.checked;
      for (const o of r.out) { const k = `${o.cls}|${o.color}`; seen.set(k, { ...o, n: (seen.get(k)?.n ?? 0) + 1, key }); }
    }
    await page.close();
  }));
  const n = [...seen.values()].reduce((s, o) => s + o.n, 0);
  failures += n;
  console.log(`${theme}: ${SCREENS.length} screens, ${texts} texts checked, ${n} below WCAG AA`);
  for (const o of [...seen.values()].sort((a, b) => b.n - a.n).slice(0, 14)) console.log(`  ${String(o.n).padStart(3)}x ${o.ratio}  ${o.cls}  ${o.color}  "${o.text}"  (${o.key})`);
}
await browser.close();
process.exit(failures ? 1 : 0);
