// The public page. What it shows is the product itself: the figures are the app's own, on a real run
// of the reference design, and every number on the page is read from that run.
import { useEffect, useMemo, useRef, useState } from "react";
import { LoginScreen } from "./login";
import { Mark } from "../components/Mark";
import { Basis, fmt, pct } from "../components/ui";
import { HBars, Population, Rate } from "../components/charts";
import { nameOf } from "../lib/names";
import { wilson } from "../lib/stats";
import "./home.css";

/** Signed-out site: the homepage, and the sign-in screen at #/signin. */
export function PublicSite() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const f = () => { setHash(window.location.hash); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  return hash === "#/signin" ? <LoginScreen /> : <Home />;
}

interface Data {
  provenance: { experiment: { scenarios: number; valid: number; passed: number } };
  population: { direction_error_ee: number[]; passed: boolean[] };
  sensitivity: { rows: { parameter: string; rho: number; interval: [number, number] }[] };
}
const whole = (n: number) => n.toLocaleString("en-GB");
const LIMIT = 2;  // mm, the requirement of the reference design on the direction error of the tool

const show = (id: string) => (e: React.MouseEvent) => {
  e.preventDefault();
  document.getElementById(id)?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
};

// ---------------------------------------------------------------- the film: an engine, followed down to one bore

// 480 rendered frames; the last 40, deep inside the bore, are the softest and are left out. Played
// backwards: it opens on the finished engine and ends on a single toleranced dimension.
const RENDERED = 480, FRAMES = 440;
const frame = (i: number) => `/home/engine/f${String(RENDERED - 1 - i).padStart(4, "0")}.webp`;
/** When a caption is up, in scroll progress: starts to appear, is there, starts to go, is gone. */
type Window4 = [number, number, number, number];
const BEATS: { at: Window4; name: string }[] = [
  { at: [-0.02, 0, 0.08, 0.1], name: "The finished engine" }, { at: [0.1, 0.13, 0.33, 0.37], name: "Taken apart" },
  { at: [0.39, 0.42, 0.51, 0.54], name: "The turbocharger" }, { at: [0.74, 0.78, 0.87, 0.9], name: "One cylinder bore" }, { at: [0.93, 0.955, 1, 1.02], name: "The count" }];
const clamp = (v: number) => Math.min(1, Math.max(0, v));
const seen = (p: number, [a, b, c, d]: Window4) => (p < a || p > d ? 0 : p < b ? (p - a) / (b - a) : p <= c ? 1 : (d - p) / (d - c));

function Film({ data }: { data: Data | null }) {
  const wrap = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [p, setP] = useState(0);
  const [ready, setReady] = useState(false);
  const still = useMemo(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches, []);

  useEffect(() => {
    const el = wrap.current!, cv = canvas.current!, ctx = cv.getContext("2d")!;
    const stride = window.matchMedia("(max-width: 760px)").matches ? 2 : 1;   // phones fetch every second frame
    const imgs: (ImageBitmap | HTMLImageElement | null)[] = Array(FRAMES).fill(null);
    let count = 0, cur = 0, target = 0, raf = 0, dead = false, active = 0;
    // the ends first, then ever finer steps, so that scrolling works long before all frames are here
    const order: number[] = [0, FRAMES - 1];
    for (let step = 16; step >= 1; step /= 2) for (let i = 0; i < FRAMES; i += step * stride) order.push(i);
    const queue = [...new Set(order)];
    const pump = () => {
      while (active < 8 && queue.length && !dead) {
        const i = queue.shift()!; active++;
        const im = new Image(); im.decoding = "async"; im.src = frame(i);
        // decoded to a bitmap beforehand, so that drawing never waits
        const done = (b: ImageBitmap | HTMLImageElement) => { if (dead) return; imgs[i] = b; count++; active--; if (count === 1) setReady(true); pump(); };
        im.onload = () => { ("createImageBitmap" in window ? createImageBitmap(im) : Promise.reject()).then(done, () => done(im)); };
        im.onerror = () => { active--; pump(); };
      }
    };
    pump();
    const nearest = (i: number) => { for (let d = 0; d < FRAMES; d++) { const a = imgs[i - d], b = imgs[i + d]; if (a) return a; if (b) return b; } return null; };
    const draw = (i: number) => {
      const im = nearest(i); if (!im) return;
      const w = "naturalWidth" in im ? im.naturalWidth : im.width, h = "naturalHeight" in im ? im.naturalHeight : im.height;
      if (cv.width !== w) { cv.width = w; cv.height = h; }
      ctx.drawImage(im, 0, 0);
    };
    const onScroll = () => { const r = el.getBoundingClientRect(), q = clamp(-r.top / (r.height - window.innerHeight)); target = q * (FRAMES - 1); setP(q); };
    let shown = -1, drawnWith = -1;
    const tick = () => {
      cur += (target - cur) * (still ? 1 : 0.12);   // follows the scroll softly, both ways
      if (Math.abs(target - cur) < 0.02) cur = target;
      const i = Math.round(cur);
      if (i !== shown || drawnWith !== count) { draw(i); shown = i; drawnWith = count; }
      raf = requestAnimationFrame(tick);
    };
    onScroll(); window.addEventListener("scroll", onScroll, { passive: true }); window.addEventListener("resize", onScroll);
    raf = requestAnimationFrame(tick);
    return () => { dead = true; cancelAnimationFrame(raf); window.removeEventListener("scroll", onScroll); window.removeEventListener("resize", onScroll); };
  }, [still]);

  const jump = (q: number) => { const el = wrap.current!; window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY + q * (el.offsetHeight - window.innerHeight), behavior: still ? "auto" : "smooth" }); };
  const now = BEATS.findIndex((b) => seen(p, b.at) > 0.5);
  const e = data?.provenance.experiment;
  const beat = (i: number, body: React.ReactNode) => { const o = seen(p, BEATS[i].at); return (
    <div key={i} className={`fm-cap ${i === 0 ? "first" : ""}`} aria-hidden={o < 0.5} style={{ opacity: o, transform: `translateY(${(1 - o) * 12}px)`, pointerEvents: o > 0.5 ? "auto" : "none", visibility: o > 0.02 ? "visible" : "hidden" }}>{body}</div>); };
  return (
    <section className="fm" ref={wrap} aria-label="An engine, taken apart down to one bore as you scroll">
      <div className="fm-stick">
        <canvas ref={canvas} width={1600} height={900} className={ready ? "on" : ""} role="img" aria-label="Rendered turbocharged four-cylinder engine: finished, taken apart, past the turbocharger and into one cylinder bore." />
        <div className="fm-shade" aria-hidden="true" />
        {beat(0, <><h1>Build your machine a thousand times before you build it once.</h1>
          <p>MotionProof takes a CAD assembly and its tolerances, makes virtual copies with parts as they come from the shop, moves every copy, and counts how many do what they have to.</p>
          <div className="fm-do"><a className="btn primary" href="#count" onClick={show("count")}>See a thousand of them</a><a className="btn" href="#/signin">Sign in</a></div></>)}
        {beat(1, <><h2>No part is made to the size on the drawing.</h2><p>The drawing allows each dimension a little room, and the shop uses it.</p></>)}
        {beat(2, <><h2>The deviations add up.</h2><p>Over flanges, housings and shafts, until the last part sits where nobody drew it.</p></>)}
        {beat(3, <><h2>This bore may be 86.000{"\u00a0"}mm or 86.035{"\u00a0"}mm.</h2><p>Ø86 H7 accepts both. Whether the machine does, the drawing does not say.</p></>)}
        {beat(4, <><h2>{e ? `${whole(e.passed)} of ${whole(e.valid)} copies do what they have to.` : "So count them."}</h2><p>Not of this engine, but of MotionProof's reference design: a robot joint with two planetary stages.</p>
          <div className="fm-do"><a className="btn primary" href="#count" onClick={show("count")}>See the count</a></div></>)}
        <nav className="fm-rule" aria-label="Parts of the film">{BEATS.map((b, i) => <button key={b.name} style={{ top: `${100 * clamp((b.at[1] + b.at[2]) / 2)}%` }} className={i === now ? "on" : ""} aria-current={i === now} onClick={() => jump((b.at[1] + b.at[2]) / 2)}><span>{b.name}</span></button>)}
          <i style={{ top: `${100 * p}%` }} aria-hidden="true" /></nav>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- the count: the app's own figure on a real run

function Count({ data, failed }: { data: Data | null; failed: boolean }) {
  const [limit, setLimit] = useState(LIMIT);
  const items = useMemo(() => (data ? data.population.direction_error_ee.map((v, i) => ({ id: `S${String(i + 1).padStart(6, "0")}`, v: v * 1000, other: !data.population.passed[i] && v * 1000 <= LIMIT })) : []), [data]);
  const under = items.filter((d) => d.v <= limit).length, e = data?.provenance.experiment;
  return (
    <section className="hm-sec" id="count" aria-labelledby="h-count">
      <h2 id="h-count">{e ? `${whole(e.passed)} of ${whole(e.valid)} assemblies meet every requirement` : "A thousand assemblies, counted"}</h2>
      <p className="hm-lede">Every dot is one simulated robot joint, built from parts drawn at random within their tolerances. It stands where its tool ends up: how far apart the same point comes out when the joint arrives from one side and from the other. Drag the limit.</p>
      {failed && <p className="hm-lede">The results file did not load. Reload the page to try again.</p>}
      {data && e && (<>
        <div className="hm-figure"><Population items={items} limit={limit} onLimit={setLimit} unit="mm" label="Direction error at the tool" height={340} /></div>
        <div className="hm-two">
          <div>
            <h3>What another limit would give</h3>
            <p aria-live="polite">With at most {fmt(limit, 3)} mm allowed, <b>{whole(under)}</b> of {whole(items.length)} assemblies stay within it.{Math.abs(limit - LIMIT) > 0.004 && <> <button className="linkish" onClick={() => setLimit(LIMIT)}>Back to {LIMIT} mm</button></>}</p>
            <div className="hm-rate"><Rate value={under / items.length} interval={wilson(under, items.length)} /><span>{pct(under / items.length)}</span></div>
            <p className="hm-small">The bar is the 95 % interval: what a thousand can say about all the others. Three more requirements apply; together with the {LIMIT} mm, {whole(e.passed)} pass.</p>
          </div>
          <div>
            <h3>What decides it</h3>
            <HBars rows={data.sensitivity.rows.slice(0, 6).map((r) => ({ name: r.parameter, title: nameOf(r.parameter), value: r.rho, lo: r.interval[0], hi: r.interval[1] }))} domain={[-0.2, 0.6]} label="How closely the error of the joint follows it, rank correlation" />
          </div>
        </div>
        <p className="hm-small">The joint is a synthetic reference design. Its tolerances, motor and gearbox are illustrative assumptions, nobody's hardware.</p>
      </>)}
    </section>
  );
}

// ---------------------------------------------------------------- what a drawing allows

const PARTS: { key: string; name: string; alt: string; fits: [string, string, string][] }[] = [
  { key: "crank", name: "Pistons, rods and crank", alt: "Section through four cylinders with pistons, connecting rods and crankshaft", fits: [["Cylinder bore", "Ø86 H7", "+0.035 / 0"], ["Crank pin", "Ø44 g6", "−0.009 / −0.025"]] },
  { key: "timing", name: "Timing drive", alt: "Timing belt over two cam sprockets, idler, tensioner and crank pulley", fits: [["Cam bearing", "Ø25 H7", "+0.021 / 0"], ["Cam journal", "Ø25 f6", "−0.020 / −0.033"]] },
  { key: "turbo", name: "Turbocharger", alt: "Section through a turbocharger with compressor wheel, shaft and turbine wheel", fits: [["Bearing bore", "Ø12 H6", "+0.011 / 0"], ["Shaft", "Ø12 h5", "0 / −0.008"]] }];

function Parts() {
  return (
    <section className="hm-sec" aria-labelledby="h-parts">
      <h2 id="h-parts">What a drawing allows</h2>
      <p className="hm-lede">Every tolerance leaves room. Give MotionProof that room as limits, as a fit or as measurements from the shop, and it fills it with parts.</p>
      <ul className="hm-parts">{PARTS.map((p) => (
        <li key={p.key}><img src={`/home/part-${p.key}.webp`} alt={p.alt} loading="lazy" width={1200} height={900} /><h3>{p.name}</h3>
          <table><tbody>{p.fits.map(([n, f, d]) => <tr key={n}><td>{n}</td><td>{f}</td><td>{d}</td></tr>)}</tbody></table></li>))}</ul>
      <p className="hm-small">Limits in millimetres after ISO 286. The engine is an illustration rendered in Blender, not a manufacturer's design and not a MotionProof result.</p>
    </section>
  );
}

// ---------------------------------------------------------------- the stages of the work, as they are named in the app

const STAGES: { key: string; name: string; shot: string; alt: string; text: string; more: string }[] = [
  { key: "model", name: "Model", shot: "workbench", alt: "The assembly in 3D with its parts and what is still missing", text: "Bring your CAD.", more: "STEP, STL, OBJ, or a robot as URDF or MJCF. In a STEP assembly MotionProof finds the shafts that sit in bores and takes joints, masses and inertias from the solids. Add motors, gearboxes, screws and belts, and it tells you what is still missing." },
  { key: "tolerances", name: "Tolerances", shot: "tolerances", alt: "The table of tolerances with their zones and where each value comes from", text: "Say how much room each dimension has.", more: "Limits, distributions, datums, fits, and dimensions that move together. Each value keeps its source, so an assumption never passes for a measurement." },
  { key: "experiment", name: "Experiment", shot: "builder", alt: "The experiment page with task, requirements and what varies", text: "Say what the machine has to do.", more: "A move, a reversal, a hold, a sweep, and how far it may miss. Every copy is then moved in MuJoCo, with backlash, windup, friction and the limits of its motor. Any of them can be replayed bit for bit." },
  { key: "results", name: "Results", shot: "robustness", alt: "A thousand assemblies as dots along the error, with the limit", text: "See how many pass, and why the others do not.", more: "The pass rate with the interval that the sample allows, the dimensions that decide it, the worst machine that can be found, and any single copy moving beside the nominal one." },
  { key: "improve", name: "Improve", shot: "gates", alt: "Inspection gates with the pass rate behind them", text: "Spend where it counts.", more: "The cheapest tolerances or bought parts that still pass, or the one dimension worth sorting. Each answer is checked on fresh assemblies before it is called an answer." },
  { key: "evidence", name: "Evidence", shot: "trust", alt: "Every value of a model with the evidence behind it", text: "Know what the numbers rest on.", more: "Fit the model to your own measurements, run it against public recordings of real robots and against reference problems with known answers, and see for each value whether it was measured, specified, estimated or assumed." }];

function Work() {
  const [on, setOn] = useState(3);
  const s = STAGES[on];
  // on a narrow window the chosen tab may lie outside: bring it in without moving the page
  useEffect(() => { const tab = document.getElementById(`wt-${s.key}`), row = tab?.parentElement; if (tab && row) row.scrollLeft = tab.offsetLeft - row.offsetLeft - 16; }, [s.key]);
  const move = (e: React.KeyboardEvent) => { const k = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key]; if (!k) return; e.preventDefault(); const n = (on + k + STAGES.length) % STAGES.length; setOn(n); document.getElementById(`wt-${STAGES[n].key}`)?.focus(); };
  return (
    <section className="hm-sec" id="work" aria-labelledby="h-work">
      <h2 id="h-work">From the CAD file to the answer</h2>
      <div className="wk">
        <div className="wk-tabs" role="tablist" aria-label="Stages of the work" onKeyDown={move}>{STAGES.map((x, i) => <button key={x.key} id={`wt-${x.key}`} role="tab" aria-selected={i === on} aria-controls="work-panel" tabIndex={i === on ? 0 : -1} onClick={() => setOn(i)}>{x.name}</button>)}</div>
        <div id="work-panel" className="wk-panel" role="tabpanel" aria-labelledby={`wt-${s.key}`}>
          <div className="wk-text"><h3>{s.text}</h3><p>{s.more}</p></div>
          <img key={s.shot} src={`/home/${s.shot}.png`} alt={s.alt} width={2880} height={1800} loading="lazy" /></div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- the page

function Home() {
  const [data, setData] = useState<Data | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => { fetch("/assets/motionproof/data.json").then((r) => r.json()).then(setData).catch(() => setFailed(true)); }, []);
  return (
    <div className="hm" data-theme="light">
      <a className="skip-link" href="#hm-main">Skip to content</a>
      <header className="hm-bar"><a className="hm-brand" href="#/"><Mark />MotionProof</a>
        <nav aria-label="Sections"><a href="#count" onClick={show("count")}>A thousand assemblies</a><a href="#work" onClick={show("work")}>How you work with it</a><a href="#limits" onClick={show("limits")}>What it cannot tell</a></nav>
        <a className="btn primary" href="#/signin">Sign in</a></header>
      <main id="hm-main">
        <Film data={data} />
        <Count data={data} failed={failed} />
        <Parts />
        <Work />
        <section className="hm-sec hm-limits" id="limits" aria-labelledby="h-limits">
          <h2 id="h-limits">What it cannot tell you</h2>
          <div className="hm-two">
            <p className="hm-lede">The results are predictions of a model. They hold as far as your geometry, tolerances and drive values do. Contact between teeth, stress, fatigue, wear and heat in the parts are not calculated, and nothing here certifies a machine. That is what a test on the machine is for, and MotionProof can lay that test beside its own prediction.</p>
            <div><h3>Every value says where it comes from</h3><ul className="hm-basis">{([["measured", "taken from a real part or a recording"], ["specified", "from a drawing or a data sheet"], ["estimated", "worked out from something else"], ["assumed", "a guess, and marked as one"]] as const).map(([b, t]) => <li key={b}><Basis value={b} /><span>{t}</span></li>)}</ul>
              <a className="btn primary" href="#/signin">Sign in</a></div>
          </div>
        </section>
      </main>
      <footer className="hm-foot"><span>MotionProof, MIT licence</span><span>Physics by MuJoCo</span></footer>
    </div>
  );
}
