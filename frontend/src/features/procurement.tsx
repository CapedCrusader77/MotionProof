import { useEffect, useMemo, useState } from "react";
import { FileUp, X } from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Procurement, ProcurementRow } from "../lib/types";
import { nameOf, plainName, words } from "../lib/names";
import { Coming } from "../components/Sketch";
import { Alert, Badge, Field, Num, Panel, Screen, Stat, cap, fmt, metricFmt, metricLabel, pct } from "../components/ui";
import { HBars, Points, Rate } from "../components/charts";
import { NoExperiment, RunFoot, useAnalysis } from "./analysis";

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
  none: "Same drive", output_encoder: "With output encoder", stepper: "Stepper instead", custom: "Own drive change" };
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

/** Left end of the interval marks: a round 5 % below the lowest bound or target, so close calls are visible. */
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
  const unit = done ? `${done.currency}${done.costs_are_synthetic && !/synthetic/i.test(done.currency) ? " (synthetic)" : ""}` : "";

  const goal = done ? (done.target.constraint === "all" ? "every requirement" : plainName(done.target.constraint)) : "";
  const verdict = (x: ProcurementRow) => ({ QUALIFIES: "meets the target", FAILS: "misses it", UNDECIDED: "not decided", "OVER BUDGET": "over budget" })[x.verdict];
  return (
    <Screen title={!done ? "The cheapest parts that still meet the target" : rec ? `Buy ${label(rec)}` : "None of these parts meets the target"}
      about={!done ? "Lists the parts you could buy, with what they cost and what they deliver, builds every combination from the same random assemblies and picks the cheapest one that surely meets the target. Or none."
        : rec ? <>{fmt(rec.cost)} {unit} per assembly. {pct(rec.pass_rate)} of the assemblies meet {goal}, {pct(rec.interval![0])} to {pct(rec.interval![1])}. A simulation, not a test on hardware.</>
          : <>{done.decision.replace("No option meets the target in simulation.", "").trim() || "Nothing is recommended in its place."} The target: {goal} in at least {pct(done.target.min_pass, 0)} of the assemblies.</>}
      actions={exampleFits && !done ? <button className="btn" onClick={loadExample} title="Bearings and gearbox options of docs/parts-choice.md, synthetic costs">Load elbow example</button> : undefined}
      leftWidth={400} left={<>
        <Panel title="Target" actions={exampleFits && done ? <button className="btn small" onClick={loadExample} title="Bearings and gearbox options of docs/parts-choice.md, synthetic costs">Load elbow example</button> : undefined}>
          <div className="form">
            <Field label="Requirement" wide><select value={target} onChange={(e) => setConstraint(e.target.value)} aria-label="Target constraint">{cons.map((c) => <option key={c.name} value={c.name}>{nameOf(c.name)}</option>)}<option value="all">All requirements</option></select></Field>
            <Field label="Must pass (%)"><Num value={Number((100 * minPass).toPrecision(6))} min={50} max={99.9} onChange={(v) => setMinPass(v / 100)} ariaLabel="Minimum pass rate" /></Field>
            <Field label="Confidence (%)"><Num value={Number((100 * confidence).toPrecision(6))} min={51} max={99.9} onChange={(v) => setConfidence(v / 100)} ariaLabel="Confidence" /></Field>
            <Field label="Budget per assembly"><Num value={budget} min={0} onChange={setBudget} ariaLabel="Budget per assembly" /></Field>
            <Field label="Currency"><input className="input" value={currency} onChange={(e) => setCurrency(e.target.value)} aria-label="Currency" /></Field>
            <div className="field wide"><span>The costs are</span><div className="seg" role="radiogroup" aria-label="Cost basis">
              <button role="radio" aria-checked={synthetic === true} className={synthetic === true ? "on" : ""} onClick={() => setSynthetic(true)}>Synthetic</button><button role="radio" aria-checked={synthetic === false} className={synthetic === false ? "on" : ""} onClick={() => setSynthetic(false)}>Real quotes</button></div></div>
          </div></Panel>
        <Panel title="What you could buy" actions={<button className="btn small" onClick={() => { setTouched(true); setSlots([...slots, { name: `slot ${slots.length + 1}`, options: [{ name: "Option 1", cost: 1, changes: [] }] }]); }}>Add a part</button>}>
          <datalist id="tol-ids">{ids.map((t) => <option key={t} value={t}>{nameOf(t)}</option>)}</datalist>
          {slots.map((s, si) => (
            <div key={si} className="slot">
              <div className="row center"><input className="input slot-name" value={s.name} onChange={(e) => edit(si, (x) => ({ ...x, name: e.target.value }))} aria-label={`Slot ${si + 1} name`} /><span className="spacer" />
                {slots.length > 1 && <button className="btn ghost small" onClick={() => { setTouched(true); setSlots(slots.filter((_, i) => i !== si)); }} aria-label={`Remove slot ${s.name}`}>Remove</button>}</div>
              {s.options.map((o, oi) => (
                <div key={oi} className="opt">
                  <div className="row center" style={{ gap: 6 }}><input className="input" value={o.name} onChange={(e) => editOpt(si, oi, (x) => ({ ...x, name: e.target.value }))} aria-label={`${s.name} option ${oi + 1} name`} />
                    <div style={{ width: 84, flex: "none" }}><Num value={o.cost} min={0} onChange={(v) => editOpt(si, oi, (x) => ({ ...x, cost: v }))} ariaLabel={`Cost of ${o.name}`} /></div>
                    <button className="btn ghost small" disabled={s.options.length === 1} onClick={() => edit(si, (x) => ({ ...x, options: x.options.filter((_, i) => i !== oi) }))} aria-label={`Remove ${o.name}`}><X /></button></div>
                  {o.changes.map((c, ci) => {
                    const set = (p: Partial<Change>) => editOpt(si, oi, (x) => ({ ...x, changes: x.changes.map((y, i) => (i === ci ? { ...y, ...p } : y)) }));
                    return (
                      <div key={ci} className={`change ${c.mode}`}>
                        <input className="input" list="tol-ids" value={c.tol} placeholder="tolerance" title={c.tol ? nameOf(c.tol) : undefined} onChange={(e) => set({ tol: e.target.value })} aria-label="Tolerance" />
                        <select value={c.mode} onChange={(e) => set({ mode: e.target.value as Change["mode"] })} aria-label="Change kind"><option value="uniform">delivers</option><option value="scale">scale ×</option></select>
                        {c.mode === "scale" ? <Num value={c.scale} min={0.01} onChange={(v) => set({ scale: v })} ariaLabel="Scale" /> : <><Num value={c.low} onChange={(v) => set({ low: v })} ariaLabel="Low" /><Num value={c.high} onChange={(v) => set({ high: v })} ariaLabel="High" /></>}
                        <button className="btn ghost small" onClick={() => editOpt(si, oi, (x) => ({ ...x, changes: x.changes.filter((_, i) => i !== ci) }))} aria-label="Remove change"><X /></button>
                      </div>);
                  })}
                  <div className="row center" style={{ gap: 6, marginTop: 6 }}><button className="btn ghost small" onClick={() => editOpt(si, oi, (x) => ({ ...x, changes: [...x.changes, uniform("", 0, 0)] }))}>Add what it delivers</button><span className="spacer" />
                    <select className="drive-pick" value={o.drive ?? "none"} disabled={joints.length === 0} aria-label={`Drive change of ${o.name}`} title={`For ${joints.join(", ") || "no joint"}. An output encoder closes the loop around the backlash; a stepper runs open loop and can lose steps.`}
                      onChange={(e) => editOpt(si, oi, (x) => ({ ...x, drive: e.target.value as DriveChange }))}>{(["none", "output_encoder", "stepper", ...(o.drive === "custom" ? ["custom"] : [])] as DriveChange[]).map((k) => <option key={k} value={k}>{DRIVE_LABEL[k]}</option>)}</select>
                    {o.batch ? <span className="row center small" title="Measured batch: replaces the distributions it covers" style={{ gap: 4 }}>{o.batch.file}<button className="chip-x" onClick={() => editOpt(si, oi, (x) => ({ ...x, batch: undefined }))} aria-label="Remove batch"><X /></button></span>
                      : <label className="btn ghost small" title="Measurements of parts from this supplier: part_id,tolerance,value,unit"><FileUp />Batch CSV<input type="file" accept=".csv,text/csv" hidden onChange={(e) => readBatch(si, oi, e.target.files?.[0])} /></label>}</div>
                </div>))}
              <button className="btn ghost small" style={{ marginTop: 6 }} onClick={() => edit(si, (x) => ({ ...x, options: [...x.options, { name: `Option ${x.options.length + 1}`, cost: 1, changes: [] }] }))}>Add an option</button>
            </div>))}
          <p className="note">An option can state the range that it delivers for a tolerance, or how much narrower it is, and can change the drive. Measurements of a real batch take the place of both.</p>
          {!touched && lostBatches.length > 0 && <Alert kind="info">The last run used measurements for {lostBatches.join(", ")}. Attach the files again to run it the same way.</Alert>}</Panel>
        <Panel title="Effort"><div className="form"><Field label="Assemblies each"><Num value={samples} min={10} max={5000} step={10} onChange={setSamples} ariaLabel="Scenarios per option" /></Field><Field label="Seed"><Num value={seed} min={0} step={1} onChange={setSeed} /></Field></div></Panel></>}
      leftFoot={<RunFoot a={run} text="Run parts choice" disabled={!!problem} onRun={start}><span className="small muted">{problem ?? `${combos} ${combos === 1 ? "combination" : "combinations"} of ${samples} assemblies`}</span></RunFoot>}>
      {!done ? !run.busy && <Coming title={r ? "The run was stopped" : "Nothing compared yet"} kind="cost" sees="the cost of every combination against its pass rate, and the cheapest that surely meets the target">{exampleFits ? "The elbow example fills in a catalogue of bearings and gearboxes with made-up costs." : "List the parts you could buy on the left, each with what it delivers and what it costs."}</Coming> : (<>
        <Panel title="Every combination">
          <div className="table-wrap"><table className="grid"><thead><tr>{Object.keys(rows[0]?.parts ?? {}).map((k) => <th key={k}>{cap(k)}</th>)}<th className="num">Cost</th><th className="num">Pass</th><th className="wide-only" style={{ width: "22%", minWidth: 130 }}>{pct(from, 0)} to 100 %, target dashed</th><th>Result</th></tr></thead><tbody>
            {rows.map((x) => (<tr key={label(x)} className={`click ${sel && label(sel) === label(x) ? "selected" : ""}`} tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter") setPick(label(x)); }} onClick={() => setPick(label(x))}>
              {Object.values(x.parts).map((p, i) => <td key={i}>{rec && label(rec) === label(x) ? <b style={{ fontWeight: 600 }}>{p}</b> : p}</td>)}<td className="num">{fmt(x.cost)}</td><td className="num">{x.pass_rate !== undefined ? pct(x.pass_rate) : "–"}</td>
              <td className="mid wide-only">{x.interval ? <Rate value={x.pass_rate ?? 0} interval={x.interval} target={done.target.min_pass} from={from} tone={x.verdict === "QUALIFIES" ? "ok" : x.verdict === "FAILS" ? "fails" : "open"} /> : <span className="faint">not simulated</span>}</td>
              <td className="nowrap"><Badge kind={VERDICT[x.verdict]}>{verdict(x)}</Badge>{rec && label(rec) === label(x) && <span className="muted">, recommended</span>}</td></tr>))}
          </tbody></table></div>
          <p className="note">It meets the target when its whole {pct(done.target.confidence, 0)} interval lies beyond it, and misses it when none of it does. Costs in {unit}.</p></Panel>
        <div className="grid2">
          <Panel title="What a better pass rate costs">
            <Points points={rows.filter((x) => x.pass_rate !== undefined).map((x) => ({ x: x.cost, y: x.pass_rate! * 100, ok: x.verdict === "QUALIFIES", label: label(x), mark: !!rec && label(rec) === label(x) }))} picked={sel ? label(sel) : null}
              xLabel={`Cost, ${done.currency}`} yLabel="Assemblies that pass, %" yLimit={done.target.min_pass * 100} failBelow height={290} onPick={setPick} /></Panel>
          <Panel title="Which part makes the difference">{Object.entries(done.slot_effects).map(([slot, e]) => (
            <div key={slot} style={{ marginBottom: 14 }}><h3>{cap(slot)} <span className="muted" style={{ fontWeight: 400 }}>{e.compared_over === 0 ? "no fair comparison" : `up to ${(100 * (e.spread ?? 0)).toFixed(1)} points`}</span></h3>
              <HBars rows={Object.entries(e.mean_pass_rate).filter(([, v]) => v !== null).map(([name, v]) => ({ name, value: (v as number) * 100 }))} domain={[effFrom, 100]} label="%" /></div>))}
            <p className="note">Mean pass rate of each option, over the same other parts. The axis starts at {effFrom} %.</p></Panel>
        </div>
        {sel && sel.metric && <Panel title={label(sel)}>
          <div className="grid4"><Stat label="Pass" value={pct(sel.pass_rate)} sub={`${sel.passed} of ${sel.scenarios}${sel.invalid ? `; ${sel.invalid} could not be simulated` : ""}`} />
            <Stat label={`${cap(metricLabel(sel.metric.name)) as string}, mean`} value={metricFmt(sel.metric.name, sel.metric.mean)} /><Stat label="95 % at or below" value={metricFmt(sel.metric.name, sel.metric.p95)} /><Stat label="Worst" value={metricFmt(sel.metric.name, sel.metric.max)} /></div>
          {sel.constraint_pass_rate && <p className="note">{Object.entries(sel.constraint_pass_rate).map(([k, v]) => `${nameOf(k)} ${pct(v)}`).join(", ")}.</p>}</Panel>}
        <p className="small faint">{words(done.method)}. MotionProof {done.reproduce.motionproof}, seed {done.reproduce.seed}, {done.reproduce.scenarios} scenarios, model SHA-256 {done.reproduce.model_sha256.slice(0, 12)}.</p>
      </>)}
    </Screen>
  );
}
