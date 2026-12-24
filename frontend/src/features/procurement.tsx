import { useEffect, useMemo, useState } from "react";
import { FileUp, Play, Plus, Sparkles, Star, Trash2, X } from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Procurement, ProcurementRow } from "../lib/types";
import { Alert, Badge, Empty, Field, Num, Panel, Stat, fmt, pct } from "../components/ui";
import { HBars, Points } from "../components/charts";
import { JobLine, NoExperiment, useAnalysis } from "./analysis";

/* Parts choice: which combination of catalogue options is the cheapest that still meets the
   motion target in simulation? Same engine as `motionproof procure`. */

type Change = { tol: string; mode: "scale" | "uniform"; scale: number; low: number; high: number };
type DriveChange = "none" | "output_encoder" | "stepper" | "custom";
type Opt = { name: string; cost: number; changes: Change[]; batch?: { file: string; text: string }; drive?: DriveChange;
  drives?: Record<string, Record<string, unknown>> };

/** What a drive preset changes in every driven joint's drive train. */
const DRIVE_PATCH: Record<Exclude<DriveChange, "none" | "custom">, Record<string, unknown>> = {
  output_encoder: { controller: { feedback: "output" } },
  stepper: { controller: { kind: "stepper" } },
};
const DRIVE_LABEL: Record<DriveChange, string> = {
  none: "drive unchanged", output_encoder: "+ output encoder", stepper: "stepper instead", custom: "custom drive change" };
function driveKind(drives?: Record<string, Record<string, unknown>>): DriveChange {
  const first = drives && Object.values(drives)[0];
  if (!first) return "none";
  const ctl = first.controller as Record<string, unknown> | undefined;
  if (Object.keys(first).length === 1 && ctl && Object.keys(ctl).length === 1) {
    if (ctl.feedback === "output") return "output_encoder";
    if (ctl.kind === "stepper") return "stepper";
  }
  return "custom";
}
type Slot = { name: string; options: Opt[] };

const uniform = (tol: string, low: number, high: number): Change => ({ tol, mode: "uniform", scale: 1, low, high });
const scale = (tol: string, s: number): Change => ({ tol, mode: "scale", scale: s, low: 0, high: 0 });

/** The worked example of docs/parts-choice.md (synthetic costs), for the reference elbow. */
const EXAMPLE: Slot[] = [
  { name: "bearings", options: [
    { name: "CN, normal clearance", cost: 4, changes: [] },
    { name: "C2, reduced clearance", cost: 8, changes: [uniform("bearing_internal_clearance", 0.001, 0.009),
      uniform("s1_planet_bearing_clearance", 0.003, 0.010), uniform("s2_planet_bearing_clearance", 0.003, 0.010)] },
    { name: "C2, matched set", cost: 14, changes: [uniform("bearing_internal_clearance", 0.001, 0.006),
      uniform("s1_planet_bearing_clearance", 0.002, 0.006), uniform("s2_planet_bearing_clearance", 0.002, 0.006)] },
  ] },
  { name: "gearbox", options: [
    { name: "Supplier A, standard", cost: 22, changes: [] },
    { name: "Supplier B, precision", cost: 38, changes: [scale("s1_backlash_sp", 0.6), scale("s1_backlash_pr", 0.6),
      scale("s2_backlash_sp", 0.6), scale("s2_backlash_pr", 0.6), uniform("output_friction", 0.02, 0.06)] },
  ] },
];
const EXAMPLE_TOLS = [...new Set(EXAMPLE.flatMap((s) => s.options.flatMap((o) => o.changes.map((c) => c.tol))))];

const VERDICT: Record<ProcurementRow["verdict"], "ok" | "bad" | "warn" | "plain"> = {
  QUALIFIES: "ok", FAILS: "bad", UNDECIDED: "warn", "OVER BUDGET": "plain" };

function toConfig(slots: Slot[], joints: string[]) {
  const drivesOf = (o: Opt) => (o.drive === "custom" ? o.drives ?? {}
    : o.drive && o.drive !== "none" ? Object.fromEntries(joints.map((j) => [j, DRIVE_PATCH[o.drive as "stepper"]])) : {});
  return Object.fromEntries(slots.map((s) => [s.name.trim(), s.options.map((o) => ({
    name: o.name.trim(), cost: o.cost, drives: drivesOf(o),
    scales: Object.fromEntries(o.changes.filter((c) => c.mode === "scale" && c.tol).map((c) => [c.tol, c.scale])),
    distributions: Object.fromEntries(o.changes.filter((c) => c.mode === "uniform" && c.tol).map((c) => [c.tol, { type: "uniform", low: c.low, high: c.high }])),
  }))]));
}

/** Pass-rate interval drawn against the target: the decision rule at a glance. */
function IntervalBar({ row, target, from }: { row: ProcurementRow; target: number; from: number }) {
  if (!row.interval) return <span className="muted small">not simulated</span>;
  const [lo, hi] = row.interval;
  const x = (v: number) => `${((v - from) / (1 - from)) * 100}%`;
  return (
    <div className="ivbar" title={`${pct(lo)} to ${pct(hi)}; target ${pct(target, 0)}`}>
      <span className={`ivbar-range ${VERDICT[row.verdict]}`} style={{ left: x(lo), width: `calc(${x(hi)} - ${x(lo)} + 2px)` }} />
      <span className="ivbar-point" style={{ left: x(row.pass_rate ?? 0) }} />
      <span className="ivbar-target" style={{ left: x(target) }} />
    </div>);
}
/** Left end of the interval bars: a round 5 % below the lowest bound or target, so close calls are visible. */
const barFrom = (rows: ProcurementRow[], target: number) =>
  Math.max(0, Math.floor(Math.min(target, ...rows.flatMap((r) => (r.interval ? [r.interval[0]] : []))) * 20) / 20 - 0.05);

export function ProcurementScreen() {
  const { experimentId, modelId } = useApp();
  const exp = useExperiment();
  const modelInfo = useModel();
  const joints = Object.keys(modelInfo.data?.spec.drives ?? {});
  const tols = useAsync(modelId ? () => api.tolerances(modelId) : null, [modelId]);
  const run = useAnalysis<Procurement>(experimentId, "procurement");
  const [slots, setSlots] = useState<Slot[]>([{ name: "part", options: [{ name: "Option 1", cost: 1, changes: [] }, { name: "Option 2", cost: 2, changes: [] }] }]);
  const [constraint, setConstraint] = useState("");
  const [minPass, setMinPass] = useState(0.95);
  const [confidence, setConfidence] = useState(0.95);
  const [samples, setSamples] = useState(200);
  const [seed, setSeed] = useState(0);
  const [budget, setBudget] = useState<number>(NaN);
  const [currency, setCurrency] = useState("cost units");
  const [synthetic, setSynthetic] = useState<boolean | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const [lostBatches, setLostBatches] = useState<string[]>([]);
  // show the catalogue of the last run until the form is edited (batch files are not kept)
  useEffect(() => {
    const c = run.result?.status === "completed" ? run.result : null;
    if (!c?.config || touched) return;
    setSlots(Object.entries(c.config.slots).map(([name, opts]) => ({ name, options: opts.map((o) => ({ name: o.name, cost: o.cost, drive: driveKind(o.drives), drives: o.drives, changes: [
      ...Object.entries(o.scales).map(([t, k]) => scale(t, k)),
      ...Object.entries(o.distributions).filter(([, d]) => d.type === "uniform").map(([t, d]) => uniform(t, d.low ?? 0, d.high ?? 0))] })) })));
    setConstraint(c.target.constraint); setMinPass(c.target.min_pass); setConfidence(c.target.confidence);
    setLostBatches(Object.entries(c.config.slots).flatMap(([slot, opts]) => opts.filter((o) => o.measurements).map((o) => `${slot}/${o.name}`)));
    setSamples(c.config.samples); setSeed(c.config.seed); setBudget(c.budget ?? NaN); setCurrency(c.currency); setSynthetic(c.costs_are_synthetic);
  }, [run.result]); // eslint-disable-line react-hooks/exhaustive-deps
  const ids = useMemo(() => (tols.data?.tolerances ?? []).map((t) => t.id), [tols.data]);
  const cons = exp.data?.manifest.config.constraints ?? [];
  const target = constraint || cons[0]?.name || "all";
  const exampleFits = ids.length > 0 && EXAMPLE_TOLS.every((t) => ids.includes(t));
  if (!experimentId) return <NoExperiment />;

  const edit = (si: number, f: (s: Slot) => Slot) => { setTouched(true); setSlots(slots.map((s, i) => (i === si ? f(s) : s))); };
  const editOpt = (si: number, oi: number, f: (o: Opt) => Opt) => edit(si, (s) => ({ ...s, options: s.options.map((o, i) => (i === oi ? f(o) : o)) }));
  const combos = slots.reduce((n, s) => n * s.options.length, 1);
  const names = slots.flatMap((s) => [s.name, ...s.options.map((o) => `${s.name}/${o.name}`)]);
  const problem = synthetic === null ? "State whether the costs are synthetic or real quotes."
    : slots.some((s) => !s.name.trim() || s.options.some((o) => !o.name.trim())) ? "Every slot and option needs a name."
      : new Set(names).size !== names.length ? "Slot names, and option names within a slot, must be unique."
        : slots.some((s) => s.options.some((o) => o.changes.some((c) => !c.tol || (c.mode === "uniform" ? !(c.low < c.high) : !(c.scale > 0)))))
          ? "Every tolerance change needs a tolerance and a valid value (scale above 0, low below high)." : null;

  const start = () => {
    void run.start({
      procurement: { name: exp.data?.name ?? "Parts choice", costs_are_synthetic: synthetic, currency,
        budget: Number.isFinite(budget) ? budget : null, samples, seed,
        target: { constraint: target, min_pass: minPass, confidence }, slots: toConfig(slots, joints) },
      batches: Object.fromEntries(slots.flatMap((s) => s.options.filter((o) => o.batch).map((o) => [`${s.name.trim()}/${o.name.trim()}`, o.batch!.text]))),
    });
    setPick(null);
  };
  const loadExample = () => {
    setTouched(true); setSlots(EXAMPLE); setBudget(55); setSamples(300); setSeed(7); setSynthetic(true); setCurrency("synthetic cost units");
    setMinPass(0.95); setConfidence(0.95);
    if (cons.some((c) => c.name === "bidirectional_positioning")) setConstraint("bidirectional_positioning");
  };
  const readBatch = (si: number, oi: number, file: File | undefined) => {
    if (file) void file.text().then((text) => editOpt(si, oi, (o) => ({ ...o, batch: { file: file.name, text } })));
  };

  const r = run.result;
  const done = r && r.status !== "cancelled" ? r : null;
  const label = (x: ProcurementRow) => Object.values(x.parts).join(" + ");
  const rows = done ? [...done.options].sort((a, b) => a.cost - b.cost) : [];
  const rec = done?.recommended ? rows.find((x) => JSON.stringify(x.parts) === JSON.stringify(done.recommended)) : undefined;
  const sel = rows.find((x) => label(x) === pick) ?? rec;
  const from = done ? barFrom(done.options, done.target.min_pass) : 0;
  // one axis for every slot, a round 10 % below the lowest mean, so differences are visible
  const effFrom = done ? Math.max(0, Math.floor(Math.min(1, ...Object.values(done.slot_effects).flatMap((e) =>
    Object.values(e.mean_pass_rate).filter((v): v is number => v !== null))) * 10) * 10 - 10) : 0;
  const unit = done ? `${done.currency}${done.costs_are_synthetic ? " (synthetic)" : ""}` : "";

  return (
    <div className="page">
      <div className="page-head"><h1>Parts choice</h1><span className="sub">{exp.data?.name} · cheapest parts that still meet the motion target, or none</span></div>
      <div className="split two" style={{ gridTemplateColumns: "minmax(400px, 460px) minmax(0, 1fr)" }}>
        <div className="col">
          <Panel title="Target" actions={exampleFits ? <button className="btn small" onClick={loadExample} title="Bearings and gearbox options of docs/parts-choice.md, synthetic costs"><Sparkles />Load elbow example</button> : undefined}>
            <div className="form">
              <Field label="Constraint that must pass" wide>
                <select value={target} onChange={(e) => setConstraint(e.target.value)} aria-label="Target constraint">
                  {cons.map((c) => <option key={c.name} value={c.name}>{c.name.replace(/_/g, " ")}</option>)}
                  <option value="all">all constraints</option></select></Field>
              <Field label="Minimum pass rate"><Num value={minPass} min={0.5} max={0.999} onChange={setMinPass} /></Field>
              <Field label="Confidence"><Num value={confidence} min={0.51} max={0.999} onChange={setConfidence} /></Field>
              <Field label="Scenarios per option"><Num value={samples} min={10} max={5000} step={10} onChange={setSamples} /></Field>
              <Field label="Seed"><Num value={seed} min={0} step={1} onChange={setSeed} /></Field>
              <Field label="Budget per assembly" hint="blank: no limit"><Num value={budget} min={0} onChange={setBudget} ariaLabel="Budget per assembly" /></Field>
              <Field label="Currency"><input className="input" value={currency} onChange={(e) => setCurrency(e.target.value)} aria-label="Currency" /></Field>
              <Field label="Costs are" wide>
                <div className="seg" role="radiogroup" aria-label="Cost basis">
                  <button role="radio" aria-checked={synthetic === true} className={synthetic === true ? "on" : ""} onClick={() => setSynthetic(true)}>Synthetic</button>
                  <button role="radio" aria-checked={synthetic === false} className={synthetic === false ? "on" : ""} onClick={() => setSynthetic(false)}>Real quotes</button>
                </div></Field>
            </div>
          </Panel>
          <Panel title="Catalogue" actions={<button className="btn small" onClick={() => setSlots([...slots, { name: `slot ${slots.length + 1}`, options: [{ name: "Option 1", cost: 1, changes: [] }] }])}><Plus />Slot</button>}
            foot={<>Each option replaces a tolerance with a uniform range it delivers, or scales its spread about the centre (below 1 tightens), and can change the drive (an output encoder, or a stepper instead of the servo). A measured batch CSV (<code>part_id,tolerance,value,unit</code>) replaces the assumption for the tolerances it measured.</>}>
            <datalist id="tol-ids">{ids.map((t) => <option key={t} value={t} />)}</datalist>
            {slots.map((s, si) => (
              <div key={si} className="slot">
                <div className="row center">
                  <input className="input slot-name" value={s.name} onChange={(e) => edit(si, (x) => ({ ...x, name: e.target.value }))} aria-label={`Slot ${si + 1} name`} />
                  <span className="spacer" />
                  <button className="btn ghost small" onClick={() => edit(si, (x) => ({ ...x, options: [...x.options, { name: `Option ${x.options.length + 1}`, cost: 1, changes: [] }] }))}><Plus />Option</button>
                  {slots.length > 1 && <button className="btn ghost small" onClick={() => setSlots(slots.filter((_, i) => i !== si))} aria-label={`Remove slot ${s.name}`}><Trash2 /></button>}
                </div>
                {s.options.map((o, oi) => (
                  <div key={oi} className="opt">
                    <div className="row center">
                      <input className="input" value={o.name} onChange={(e) => editOpt(si, oi, (x) => ({ ...x, name: e.target.value }))} aria-label={`${s.name} option ${oi + 1} name`} />
                      <div style={{ width: 92 }}><Num value={o.cost} min={0} onChange={(v) => editOpt(si, oi, (x) => ({ ...x, cost: v }))} ariaLabel={`Cost of ${o.name}`} /></div>
                      {s.options.length > 1 && <button className="btn ghost small" onClick={() => edit(si, (x) => ({ ...x, options: x.options.filter((_, i) => i !== oi) }))} aria-label={`Remove ${o.name}`}><X /></button>}
                    </div>
                    {o.changes.map((c, ci) => {
                      const set = (p: Partial<Change>) => editOpt(si, oi, (x) => ({ ...x, changes: x.changes.map((y, i) => (i === ci ? { ...y, ...p } : y)) }));
                      return (
                        <div key={ci} className={`change ${c.mode}`}>
                          <input className="input" list="tol-ids" value={c.tol} placeholder="tolerance id" onChange={(e) => set({ tol: e.target.value })} aria-label="Tolerance" />
                          <select value={c.mode} onChange={(e) => set({ mode: e.target.value as Change["mode"] })} aria-label="Change kind">
                            <option value="uniform">delivers</option><option value="scale">scale ×</option></select>
                          {c.mode === "scale" ? <Num value={c.scale} min={0.01} onChange={(v) => set({ scale: v })} ariaLabel="Scale" />
                            : <><Num value={c.low} onChange={(v) => set({ low: v })} ariaLabel="Low" /><Num value={c.high} onChange={(v) => set({ high: v })} ariaLabel="High" /></>}
                          <button className="btn ghost small" onClick={() => editOpt(si, oi, (x) => ({ ...x, changes: x.changes.filter((_, i) => i !== ci) }))} aria-label="Remove change"><X /></button>
                        </div>);
                    })}
                    <div className="row center small">
                      <button className="btn ghost small" onClick={() => editOpt(si, oi, (x) => ({ ...x, changes: [...x.changes, uniform("", 0, 0)] }))}><Plus />Tolerance change</button>
                      <select className="drive-pick" value={o.drive ?? "none"} disabled={joints.length === 0} aria-label={`Drive change of ${o.name}`}
                        title={`Drive change, applied to ${joints.join(", ") || "no joint"}: an output encoder closes the loop around backlash (dual loop); a stepper runs open loop and can lose steps`}
                        onChange={(e) => editOpt(si, oi, (x) => ({ ...x, drive: e.target.value as DriveChange }))}>
                        {(["none", "output_encoder", "stepper", ...(o.drive === "custom" ? ["custom"] : [])] as DriveChange[]).map((k) => <option key={k} value={k}>{DRIVE_LABEL[k]}</option>)}
                      </select>
                      {o.batch ? <Badge kind="info" title="Measured batch: replaces the assumed distributions it covers">{o.batch.file}
                        <button className="chip-x" onClick={() => editOpt(si, oi, (x) => ({ ...x, batch: undefined }))} aria-label="Remove batch"><X /></button></Badge>
                        : <label className="btn ghost small"><FileUp />Batch CSV<input type="file" accept=".csv,text/csv" hidden onChange={(e) => readBatch(si, oi, e.target.files?.[0])} /></label>}
                    </div>
                  </div>))}
              </div>))}
            {!touched && lostBatches.length > 0 && <Alert kind="info">The last run used a measured batch for {lostBatches.join(", ")}. Attach the CSV again to rerun it the same way.</Alert>}
            {problem && <Alert kind="warn">{problem}</Alert>}
            <div className="row center" style={{ marginTop: 10 }}>
              <span className="muted small">{combos} combination{combos === 1 ? "" : "s"} × {samples} scenarios</span>
              <span className="spacer" /><JobLine job={run.job} onCancel={run.cancel} />
              <button className="btn primary" disabled={run.busy || !!problem} onClick={start}><Play />Run parts choice</button>
            </div>
          </Panel>
        </div>
        {!r ? <Panel><Empty title="No parts choice has been run">List the part options you could buy, with a cost each and what each delivers. Every combination is simulated on the same seeded assemblies; the cheapest one whose pass-rate interval clears the target is recommended, or none.</Empty></Panel>
          : !done ? <Panel><Alert kind="info">The run was cancelled.</Alert></Panel> : (
          <div className="col">
            <div className={`verdict-hero ${rec ? "ok" : "bad"}`}>
              <div className="verdict-kicker">{rec ? "Recommended" : "No option qualifies"}</div>
              <div className="verdict-title">{rec ? label(rec) : "No option meets the target in simulation"}</div>
              <div className="verdict-sub">{rec ? <>{fmt(rec.cost)} {unit} per assembly · pass rate {pct(rec.pass_rate)} ({pct(rec.interval![0])} to {pct(rec.interval![1])})</> : done.decision.replace("No option meets the target in simulation.", "").trim() || "Nothing is recommended in its place."}</div>
              <div className="verdict-foot">Target: {done.target.constraint.replace(/_/g, " ")} passes in at least {pct(done.target.min_pass, 0)} of assemblies, judged on the lower end of a {pct(done.target.confidence, 0)} interval. Simulation result, not a hardware test.</div>
            </div>
            <div className="grid4">
              <Panel><Stat label="Combinations" value={rows.length} sub={`${rows.filter((x) => x.verdict === "OVER BUDGET").length} over budget, not simulated`} /></Panel>
              <Panel><Stat label="Qualify" value={rows.filter((x) => x.verdict === "QUALIFIES").length} tone="pos" /></Panel>
              <Panel><Stat label="Undecided" value={rows.filter((x) => x.verdict === "UNDECIDED").length} sub="need more scenarios" /></Panel>
              <Panel><Stat label="Fail" value={rows.filter((x) => x.verdict === "FAILS").length} tone="neg" /></Panel>
            </div>
            <Panel title="Every combination" flush foot={<>Star: recommended. Bar: {pct(done.target.confidence, 0)} interval of the pass rate (dot: observed). Line: target. QUALIFIES when the whole bar is right of the line, FAILS when it is left of it, UNDECIDED otherwise. Costs: {unit}.</>}>
              <table className="grid"><thead><tr>{Object.keys(rows[0]?.parts ?? {}).map((k) => <th key={k}>{k}</th>)}<th className="num">Cost</th><th className="num">Pass rate</th><th style={{ width: "24%" }}>Interval against target <span className="muted">({pct(from, 0)} to 100%)</span></th><th>Verdict</th></tr></thead><tbody>
                {rows.map((x) => (<tr key={label(x)} className={`click ${sel && label(sel) === label(x) ? "selected" : ""}`} onClick={() => setPick(label(x))}>
                  {Object.values(x.parts).map((p, i) => <td key={i}>{p}</td>)}<td className="num">{fmt(x.cost)}</td><td className="num">{x.pass_rate !== undefined ? pct(x.pass_rate) : "–"}</td>
                  <td><IntervalBar row={x} target={done.target.min_pass} from={from} /></td>
                  <td className="nowrap"><Badge kind={VERDICT[x.verdict]}>{x.verdict.toLowerCase()}</Badge>{rec && label(rec) === label(x) && <Star className="rec-star" aria-label="recommended" />}</td></tr>))}
              </tbody></table>
            </Panel>
            <div className="grid2">
              <Panel title="Cost against pass rate" foot="Green diamond: recommended. Red: does not qualify. Dashed line: target.">
                <Points points={rows.filter((x) => x.pass_rate !== undefined).map((x) => ({ x: x.cost, y: x.pass_rate! * 100, ok: x.verdict === "QUALIFIES", label: label(x), mark: !!rec && label(rec) === label(x) }))}
                  xLabel={`cost (${done.currency})`} yLabel="pass rate %" yLimit={done.target.min_pass * 100} height={230} onPick={setPick} />
              </Panel>
              <Panel title="Which slot moves the result" foot={`Mean pass rate of each option over the partner parts every option of that slot was simulated with (paired). Axis from ${effFrom} %.`}>
                {Object.entries(done.slot_effects).map(([slot, e]) => (
                  <div key={slot}><h3 className="small" style={{ margin: "6px 0 0" }}>{slot} <span className="muted">· spread {pct(e.spread)}{e.compared_over === 0 ? " · no paired comparison" : ""}</span></h3>
                    <HBars rows={Object.entries(e.mean_pass_rate).filter(([, v]) => v !== null).map(([name, v]) => ({ name, value: (v as number) * 100 }))} domain={[effFrom, 100]} label="%" /></div>))}
              </Panel>
            </div>
            {sel && sel.metric && <Panel title={label(sel)}>
              <div className="grid4">
                <Stat label="Pass rate" value={pct(sel.pass_rate)} sub={`${sel.passed} of ${sel.scenarios}; ${sel.invalid} incomplete`} />
                <Stat label={`Mean ${sel.metric.name.replace(/_/g, " ")}`} value={fmt(sel.metric.mean)} />
                <Stat label="95% quantile" value={fmt(sel.metric.p95)} />
                <Stat label="Worst" value={fmt(sel.metric.max)} />
              </div>
              {sel.constraint_pass_rate && <p className="small muted">Per constraint: {Object.entries(sel.constraint_pass_rate).map(([k, v]) => `${k.replace(/_/g, " ")} ${pct(v)}`).join(" · ")}</p>}
            </Panel>}
            <p className="small muted">{done.method}. MotionProof {done.reproduce.motionproof}, seed {done.reproduce.seed}, {done.reproduce.scenarios} scenarios, model SHA-256 {done.reproduce.model_sha256.slice(0, 12)}…</p>
          </div>)}
      </div>
    </div>
  );
}
