import { useEffect, useMemo, useState } from "react";
import { Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Constraint, Distribution, ExperimentConfig, PopulationColumns, Progress } from "../lib/types";
import { Alert, Basis, Empty, Field, Load, MetricNum, NeedSelection, Num, Panel, Screen, Stat, cap, fmt, metricFmt, metricLabel, metricUnit, pct } from "../components/ui";
import { Population } from "../components/charts";
import { TASK_LABEL, TaskEditor, taskMetrics } from "../components/TaskEditor";
import { useTask } from "../hooks/useTask";
import { nameOf, plainName, words } from "../lib/names";
import { nextName } from "../lib/rerun";
import { wilson } from "../lib/stats";
import { statusBadge } from "./projects";

const SAMPLING: Record<string, { name: string; about: string }> = {
  monte_carlo: { name: "Monte Carlo", about: "Independent random assemblies. The pass rate comes with a confidence interval." },
  latin_hypercube: { name: "Latin hypercube", about: "Covers every zone evenly. The rows depend on each other, so an interval needs at least two replicates." },
  sobol: { name: "Sobol sequence", about: "Covers the zones evenly with a scrambled sequence. An interval needs at least two replicates." },
  boundary: { name: "One dimension at its limit", about: "The nominal machine, and every dimension at both its limits in turn. A probe, not a pass rate." },
  corners: { name: "Every dimension at a limit", about: "Random combinations of limits. A probe for the worst, not a pass rate." },
};
const whole = (n: number) => n.toLocaleString("en-GB");
const duration = (s: number) => (s < 90 ? `${Math.max(1, Math.round(s))} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${fmt(s / 3600, 2)} h`);

type Range = [number, number];
/** A condition of use that varies between two values, or stays as the task says. */
function Varies({ label, unit, range, onChange, start, min, children }: { label: string; unit?: string; range: Range | null; onChange: (r: Range | null) => void; start: Range; min?: number; children?: React.ReactNode }) {
  return (
    <div className="varies"><label className="check"><input type="checkbox" checked={!!range} onChange={(e) => onChange(e.target.checked ? start : null)} /><span>{label}</span></label>
      {range && <div className="row center" style={{ gap: 8 }}><span className="muted">from</span><div style={{ width: 84 }}><Num ariaLabel={`${label}, from`} value={range[0]} min={min} onChange={(v) => onChange([v, range[1]])} /></div><span className="muted">to</span>
        <div style={{ width: 84 }}><Num ariaLabel={`${label}, to`} value={range[1]} min={min} onChange={(v) => onChange([range[0], v])} /></div>{unit && <span className="muted">{unit}</span>}</div>}
      {range && children}</div>);
}

// ---------------------------------------------------------------- builder

export function BuilderScreen() {
  const { modelId, projectId, go, notify, setExperiment, template, setTemplate } = useApp();
  const model = useModel();
  const others = useAsync(projectId ? () => api.experiments(projectId) : null, [projectId]);
  const [name, setName] = useState("");
  const { joints, task, setTask } = useTask(model.data);
  const [method, setMethod] = useState("monte_carlo");
  const [samples, setSamples] = useState(200);
  const [seed, setSeed] = useState(42);
  const [replicates, setReplicates] = useState(1);
  const [payload, setPayload] = useState<Range | null>(null);
  const [speed, setSpeed] = useState<Range | null>(null);
  const [volt, setVolt] = useState<Range | null>(null);
  const [warm, setWarm] = useState<Range | null>(null);
  const [constraints, setConstraints] = useState<Constraint[]>([]);
  const [fixed, setFixed] = useState<Record<string, number>>({});
  const [probe, setProbe] = useState<{ metrics: Record<string, number>; seconds: number } | null>(null);
  const [probing, setProbing] = useState(false);
  const [busy, setBusy] = useState(false);
  const driven = Object.keys(model.data?.spec.drives ?? {});
  // the set-up of another experiment, to change what is to be different this time
  useEffect(() => {
    if (!template || !model.data || !others.data) return;
    let live = true;
    api.experiment(template).then((e) => {
      if (!live) return;
      const c = e.manifest.config, s = c.sampling, has = new Set(joints.map((j) => j.name));
      const named = [...("joint" in c.task && c.task.joint ? [c.task.joint] : []), ...("target" in c.task ? Object.keys(c.task.target) : []), ...("pose" in c.task ? Object.keys(c.task.pose) : [])];
      if (named.every((j) => has.has(j))) setTask(c.task); else notify("info", "This model has other joints, so the task was left as it is.");
      setMethod(s.method); setSamples(s.samples); setSeed(s.seed); setReplicates(s.replicates);
      const span = (k: string): Range | null => { const d = c.operating[k] as { type?: string; low?: number; high?: number } | undefined; return d && d.type === "uniform" ? [d.low!, d.high!] : null; };
      setPayload(span("payload_mass")); setSpeed(span("speed_scale")); setVolt(span("supply_voltage_scale")); setWarm(span("temperature_change"));
      const lost = Object.entries(c.operating).filter(([k]) => !span(k)).map(([k]) => plainName(k));
      if (lost.length) notify("info", `Set ${lost.join(" and ")} yourself: here it varies evenly between two values, in that experiment it does not.`);
      const held = Object.entries(c.fixed ?? {}).filter(([t]) => model.data!.spec.tolerances.some((x) => x.id === t));
      setFixed(Object.fromEntries(held));
      if (s.replicates > 1 && !["latin_hypercube", "sobol"].includes(s.method)) notify("info", `That experiment has ${s.replicates} replicates of ${s.samples} assemblies; this one has one.`);
      setConstraints(c.constraints); setName(nextName(e.name, (others.data ?? []).map((x) => x.name))); setTemplate(null);
    }, (e: Error) => { if (live) { notify("error", e.message); setTemplate(null); } });
    return () => { live = false; };
  }, [template, model.data, others.data]); // eslint-disable-line react-hooks/exhaustive-deps
  // one nominal run supplies the available metrics, their nominal values and a time estimate
  useEffect(() => {
    if (!modelId || !task) return;
    let live = true;
    const t0 = performance.now();
    setProbing(true);
    api.runTask(modelId, task).then((r) => { if (live) { setProbe(r.valid ? { metrics: r.metrics, seconds: (performance.now() - t0) / 1000 } : null); setProbing(false); } },
      () => { if (live) { setProbe(null); setProbing(false); } });
    return () => { live = false; };
  }, [modelId, JSON.stringify(task)]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!projectId) return <NeedSelection what="project" />;
  if (!modelId) return <NeedSelection what="model" />;

  const tols = model.data?.spec.tolerances ?? [];
  const spread = ["latin_hypercube", "sobol"].includes(method);
  const operating: Record<string, Distribution> = {};
  const uniform = (r: Range): Distribution => ({ type: "uniform", low: r[0], high: r[1] });
  if (payload) operating.payload_mass = uniform(payload);
  if (speed) operating.speed_scale = uniform(speed);
  if (volt) operating.supply_voltage_scale = uniform(volt);
  if (warm) operating.temperature_change = uniform(warm);
  const dims = tols.length + Object.keys(operating).length;
  const scenarios = method === "boundary" ? 2 * dims + 1 : samples * (spread ? replicates : 1);
  const metrics = probe ? Object.keys(probe.metrics).sort() : [];
  const problems: string[] = [];
  if (!name.trim()) problems.push("Give the experiment a name.");
  if (model.data && driven.length === 0) problems.push("No joint is driven: add a drive under Mechanical model.");
  if (model.data && tols.length === 0) problems.push("The model has no tolerance, so every assembly would be the same.");
  if (constraints.length === 0) problems.push("Say what the machine has to achieve: add at least one requirement.");
  if (constraints.some((c) => !c.name.trim() || !Number.isFinite(c.limit))) problems.push("Every requirement needs a name and a limit.");
  if (new Set(constraints.map((c) => c.name)).size !== constraints.length) problems.push("Two requirements have the same name.");
  if (!(samples >= 1 && samples <= 100000)) problems.push("The number of assemblies must be between 1 and 100,000.");
  if (payload && !(payload[1] > payload[0] && payload[0] >= 0)) problems.push("The payload must go from 0 or more to a larger value.");
  if (speed && !(speed[1] > speed[0] && speed[0] > 0)) problems.push("The speed must go from above 0 to a larger value.");
  if (volt && !(volt[1] > volt[0] && volt[0] > 0)) problems.push("The supply voltage must go from above 0 to a larger value.");
  if (warm && !(warm[1] > warm[0])) problems.push("The temperature must go to a larger value.");

  const config: ExperimentConfig | null = task ? {
    name: name.trim(), task, sampling: { method, samples, seed, replicates: spread ? replicates : 1 }, operating, constraints, ...(Object.keys(fixed).length ? { fixed } : {}) } : null;
  const launch = async () => {
    if (!config) return;
    setBusy(true);
    try {
      const exp = await api.createExperiment(modelId, config);
      await api.runExperiment(exp.id);
      setExperiment(exp.id);
      go("monitor");
    } catch (e) { notify("error", (e as Error).message); } finally { setBusy(false); }
  };
  const addConstraint = (metric: string) => {
    const base = probe?.metrics[metric] ?? 0;
    const atLeast = metric.startsWith("min_");
    // the limit starts at the nominal result, rounded so that the nominal machine meets it: the engineer sets the requirement
    const step = base === 0 ? 1 : 10 ** (Math.floor(Math.log10(Math.abs(base))) - 3);
    const limit = Number(((atLeast ? Math.floor(base / step + 1e-9) : Math.ceil(base / step - 1e-9)) * step).toPrecision(4));
    setConstraints([...constraints, { name: metric, metric, op: atLeast ? ">=" : "<=", limit }]);
  };
  const usual = (task ? [...taskMetrics(task, joints), "steps_lost", "end_stop_hits", "winding_temperature_rise"] : []).filter((k) => metrics.includes(k) && !constraints.some((c) => c.metric === k));
  const assumed = tols.filter((t) => t.confidence === "assumed").length;
  const half = (p: number) => { const [a, b] = wilson(Math.round(p * samples), samples); return ((b - a) / 2) * 100; };

  return (
    <Load state={model}>{(m) => (
      <Screen title="New experiment" about={`Builds virtual copies of ${m.name} from its tolerances, moves every one of them and counts how many do what they have to.`}
        actions={(others.data?.length ?? 0) > 0 && <select style={{ width: 250 }} value="" aria-label="Start from an experiment" onChange={(e) => { if (e.target.value) setTemplate(e.target.value); }}><option value="">Start from an experiment…</option>{others.data!.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}</select>}
        rightLabel="Summary" rightWidth={316}
        right={<>
          <Panel title="This experiment">
            <dl className="kv"><dt>Assemblies</dt><dd>{Number.isFinite(scenarios) ? whole(scenarios) : "–"}</dd><dt>What varies</dt><dd>{dims} {dims === 1 ? "value" : "values"}</dd><dt>Requirements</dt><dd>{constraints.length}</dd>
              <dt>Task</dt><dd>{task ? TASK_LABEL[task.type] : "none"}</dd><dt>Takes about</dt><dd>{probe && Number.isFinite(scenarios) ? duration(scenarios * probe.seconds) : probing ? "measuring…" : "–"}</dd></dl>
            {probe && <p className="small faint" style={{ marginTop: 6 }}>From one measured run; less when several processor cores share the work.</p>}</Panel>
          {problems.length > 0 && <Panel title="Still open"><ul className="notes">{problems.map((p) => <li key={p}>{p}</li>)}</ul></Panel>}
          <Panel title="Kept with it"><p className="small muted">The experiment stores this model and its tolerances as they are now. Later edits do not change it, and any assembly can be simulated again bit for bit.</p></Panel>
        </>}
        rightFoot={<button className="btn primary" disabled={busy || problems.length > 0} onClick={launch}>{busy ? "Starting…" : "Launch experiment"}</button>}>
        <div style={{ maxWidth: 520 }}><Field label="Experiment name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Reversal with 0 to 0.5 kg, first tolerances" /></Field></div>
        <Panel title="What the machine does">
          {task ? <div style={{ maxWidth: 640 }}><TaskEditor task={task} joints={joints} onChange={(t) => { setTask(t); if (t.type !== task.type) setConstraints([]); }} /></div>
            : <Empty title="No joint is driven" action={<button className="btn" onClick={() => go("mechanics")}>Open the mechanical model</button>}>Add a drive to a joint first.</Empty>}
        </Panel>
        {task && <Panel title="What it has to achieve">
          {constraints.length > 0 && <div className="table-wrap" style={{ marginBottom: 12 }}><table className="grid"><thead><tr><th>Name</th><th>Quantity</th><th><span className="sr-only">Details</span></th><th className="num">Limit</th><th><span className="sr-only">Details</span></th><th className="num">Nominal machine</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
            {constraints.map((c, i) => { const [, u] = metricUnit(c.metric); const nominal = probe?.metrics[c.metric]; const upd = (p: Partial<Constraint>) => setConstraints(constraints.map((x, j) => (j === i ? { ...x, ...p } : x)));
              const misses = nominal !== undefined && (c.op === "<=" ? nominal > c.limit : nominal < c.limit);
              return (<tr key={i}><td className="mid"><input className="input" value={c.name} onChange={(e) => upd({ name: e.target.value })} aria-label="Requirement name" /></td><td className="mid">{cap(metricLabel(c.metric)) as string}</td>
                <td className="mid" style={{ width: 64 }}><select value={c.op} onChange={(e) => upd({ op: e.target.value as Constraint["op"] })} aria-label="Operator"><option value="<=">≤</option><option value=">=">≥</option></select></td>
                <td className="mid" style={{ width: 120 }}><MetricNum metric={c.metric} value={c.limit} onChange={(v) => upd({ limit: v })} ariaLabel="Limit" /></td><td className="mid muted">{u}</td>
                <td className={`num mid ${misses ? "neg" : ""}`} title={misses ? "The nominal machine already misses this limit" : undefined}>{metricFmt(c.metric, nominal)}</td>
                <td className="mid"><button className="btn ghost small" onClick={() => setConstraints(constraints.filter((_, j) => j !== i))} aria-label={`Remove ${c.name}`}><Trash2 /></button></td></tr>); })}
          </tbody></table></div>}
          <div className="row center wrap" style={{ gap: 7 }}><span className="muted">{constraints.length ? "Also require" : "Require"}</span>
            {usual.map((k) => <button key={k} className="btn small" onClick={() => addConstraint(k)}>{cap(metricLabel(k)) as string}</button>)}
            <select style={{ width: 200, height: 27 }} value="" onChange={(e) => { if (e.target.value) addConstraint(e.target.value); }} aria-label="Another quantity">
              <option value="">{probing && !metrics.length ? "Running the nominal machine…" : "Another quantity…"}</option>{metrics.map((k) => <option key={k} value={k}>{cap(metricLabel(k)) as string}</option>)}</select></div>
          {constraints.length > 0 && <p className="small muted" style={{ marginTop: 8 }}>A new limit starts at what the nominal machine does. Set it to what you need.</p>}
        </Panel>}
        <Panel title="What varies">
          <p>{tols.length === 0 ? <>No tolerance is defined. <button className="linkish" onClick={() => go("tolerances")}>Define them</button></> : <>{tols.length} dimensions, as set under <button className="linkish" onClick={() => go("tolerances")}>Tolerances</button>{assumed > 0 && <span className="muted">; {assumed === tols.length ? "all of them" : assumed} <span style={{ display: "inline-flex", verticalAlign: "-2px" }}><Basis value="assumed" /></span></span>}.</>}</p>
          {Object.keys(fixed).length > 0 && <p style={{ marginTop: 6 }}>Held at one value: {Object.entries(fixed).map(([t, v], i) => <span key={t}>{i > 0 && ", "}{plainName(t)} at {fmt(v, 6)} <button className="linkish" onClick={() => setFixed(Object.fromEntries(Object.entries(fixed).filter(([k]) => k !== t)))}>let it vary</button></span>)}.</p>}
          <div className="col" style={{ gap: 8, marginTop: 12 }}>
            <Varies label="Payload" unit="kg" range={payload} onChange={setPayload} start={[0, 0.5]} min={0} />
            <Varies label="Speed of the move, as a factor" range={speed} onChange={setSpeed} start={[0.8, 1.2]} min={0.01} />
            <Varies label="Supply voltage, as a share of the rated one" range={volt} onChange={setVolt} start={[0.85, 1]} min={0.01}>
              {!Object.values(m.spec.drives).some((d) => d.motor.torque_constant && d.motor.winding_resistance && d.motor.supply_voltage) &&
                <Alert kind="warn">No motor states its torque constant, resistance and supply voltage, so this has no effect. Set them under Mechanical model.</Alert>}</Varies>
            {joints.some((j) => j.slides) && <Varies label="Temperature of screws and belts, above the reference" unit="K" range={warm} onChange={setWarm} start={[0, 10]}>
              {!Object.values(m.spec.drives).some((d) => d.gearbox.thermal_expansion) && <Alert kind="warn">No screw or belt states its thermal expansion, so this has no effect. Set it under Mechanical model.</Alert>}</Varies>}
          </div>
        </Panel>
        <Panel title="How many assemblies">
          <div className="form auto" style={{ maxWidth: 760 }}>
            <Field label="Samples" hint={method === "boundary" ? "Set by the number of dimensions" : undefined}><Num value={samples} min={1} max={100000} step={1} disabled={method === "boundary"} onChange={setSamples} /></Field>
            <Field label="How they are drawn"><select value={method} onChange={(e) => setMethod(e.target.value)}>{Object.entries(SAMPLING).map(([k, x]) => <option key={k} value={k}>{x.name}</option>)}</select></Field>
            {spread && <Field label="Replicates"><Num value={replicates} min={1} max={64} step={1} onChange={setReplicates} /></Field>}
            <Field label="Seed"><Num value={seed} step={1} onChange={setSeed} /></Field>
          </div>
          <p className="note" style={{ marginTop: 10 }}>{SAMPLING[method].about}{method === "monte_carlo" && samples >= 1 && samples <= 1e5 && ` With ${whole(samples)}, a pass rate near 80\u202f% is known to about ±${half(0.8).toFixed(half(0.8) < 2 ? 1 : 0)} points.`}</p>
        </Panel>
      </Screen>)}</Load>
  );
}

// ---------------------------------------------------------------- monitor

export function MonitorScreen() {
  const { experimentId, go, notify, projectId, setExperiment, setModel } = useApp();
  const exp = useExperiment();
  const list = useAsync(projectId ? () => api.experiments(projectId) : null, [projectId, experimentId]);
  const [p, setP] = useState<Progress | null>(null);
  const [pop, setPop] = useState<PopulationColumns | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [kick, setKick] = useState(0);
  useEffect(() => {
    setPop(null); setP(null);
    if (!experimentId) return;
    let live = true, timer = 0, seen = -1;
    const poll = () => api.progress(experimentId).then(async (r) => {
      if (!live) return;
      setP(r);
      // the assemblies themselves, whenever new ones have come in
      if (r.done !== seen) { seen = r.done; await api.population(experimentId).then((q) => { if (live) setPop(q); }, () => undefined); }
      if (live && (r.status === "running" || r.status === "queued")) timer = window.setTimeout(poll, r.total > 2000 ? 1500 : 700);
      else if (live) { exp.reload(); list.reload(); }
    }, () => { if (live) timer = window.setTimeout(poll, 2000); });
    void poll();
    return () => { live = false; window.clearTimeout(timer); };
  }, [experimentId, kick]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => { if (!experimentId) return; try { await api.runExperiment(experimentId); setKick((k) => k + 1); } catch (e) { notify("error", (e as Error).message); } };
  const cancel = async () => { if (!experimentId) return; try { await api.cancelExperiment(experimentId); notify("info", "Stopping after the current assembly"); } catch (e) { notify("error", (e as Error).message); } };
  const running = p?.status === "running" || p?.status === "queued";
  const done = p?.done ?? 0, total = p?.total ?? 0;
  const elapsed = p?.job?.elapsed ?? 0, now = p?.progress ?? {};
  const rate = running && elapsed > 1 && typeof now.done === "number" && now.done > 0 ? done / elapsed : null;
  const passed = pop?.passed.filter(Boolean).length ?? 0, valid = pop?.valid.filter(Boolean).length ?? 0;
  const c = pop?.constraints.find((x) => x.name === shown) ?? pop?.constraints[0];
  const [k, u] = metricUnit(c?.metric ?? "");
  const items = useMemo(() => (c && pop ? pop.ids.flatMap((id, i) => { const v = pop.metrics[c.metric]?.[i]; return pop.valid[i] && v != null ? [{ id, v: v * k, other: !pop.passed[i] && (c.op === "<=" ? v <= c.limit : v >= c.limit) }] : []; }) : []), [pop, c, k]);
  if (!projectId) return <NeedSelection what="project" />;
  const title = !experimentId ? "Runs" : !p ? exp.data?.name ?? "…" : running ? `${whole(done)} of ${whole(total)} assemblies are simulated` : done >= total && total > 0 ? `All ${whole(total)} assemblies are simulated` : done === 0 ? "Not started yet" : `Stopped after ${whole(done)} of ${whole(total)} assemblies`;
  return (
    <Screen title={title} about={experimentId && exp.data ? <>{exp.data.name}. {running && rate ? `${fmt(rate, 2)} per second, about ${duration((total - done) / rate)} left.` : ""}</> : "Choose an experiment, or build a new one."}
      actions={experimentId && p && <>{running ? <button className="btn danger" onClick={cancel}>Stop</button> : done < total ? <button className={`btn ${done === 0 ? "primary" : ""}`} onClick={start}>{done > 0 ? "Resume" : "Run"}</button> : null}
        {done > 0 && !running && <button className="btn primary" onClick={() => go("robustness")}>See the results</button>}</>}
      leftLabel="Experiments" leftWidth={284} leftFlush leftFoot={<button className="btn" onClick={() => go("builder")}>New experiment</button>}
      left={<Load state={list}>{(rows) => rows.length === 0 ? <Empty title="No experiment yet">Build one to see how the assemblies do.</Empty> : (
        <div className="list" style={{ paddingTop: 10 }}>{rows.map((e) => { const status = e.id === experimentId && p ? p.status : e.status; return (
          <button key={e.id} className={`list-item ${e.id === experimentId ? "selected" : ""}`} aria-current={e.id === experimentId} onClick={() => { setExperiment(e.id); setModel(e.model_id); }}>
            <span className="name">{e.name}<small>{status === "completed" ? `${whole(e.summary?.scenarios.completed ?? 0)} assemblies, ${pct(e.summary?.all_constraints.pass_fraction, 0)} pass` : words(status)}</small></span>{status !== "completed" && statusBadge(status)}</button>); })}</div>)}</Load>}>
      {!experimentId ? null : (<>
        {p?.job?.error && <Alert kind="bad">The run failed: {p.job.error}</Alert>}
        {p?.status === "interrupted" && <Alert kind="warn">The server stopped while this experiment was running. {whole(done)} of {whole(total)} assemblies are stored; {done < total ? `Resume goes on with number ${done + 1}.` : "all of them finished."}</Alert>}
        <div>
          <div className="progress" role="progressbar" aria-label="Assemblies simulated" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}><div style={{ width: total ? `${(100 * done) / total}%` : "0%" }} /></div>
          <div className="grid4" style={{ marginTop: 14 }}>
            <Stat label="Pass so far" value={valid ? pct(passed / valid) : "–"} sub={valid && pop?.independent ? (([a, b]) => `${(100 * a).toFixed(0)} to ${(100 * b).toFixed(0)}\u202f%`)(wilson(passed, valid)) : undefined} />
            <Stat label="Pass" value={whole(passed)} /><Stat label="Fail" value={whole(valid - passed)} tone={valid - passed ? "neg" : undefined} />
            <Stat label="Could not be simulated" value={whole((pop?.ids.length ?? 0) - valid)} /><Stat label="Status" value={p ? words(p.status) : "…"} sub={elapsed ? `${duration(elapsed)} so far` : undefined} /></div></div>
        {c && items.length > 0 && <Panel title={`${cap(metricLabel(c.metric)) as string} of the assemblies so far`} actions={(pop?.constraints.length ?? 0) > 1 && <select style={{ width: 230 }} value={c.name} onChange={(e) => setShown(e.target.value)} aria-label="Requirement shown">{pop!.constraints.map((x) => <option key={x.name} value={x.name}>{nameOf(x.name)}</option>)}</select>}>
          <Population items={items} limit={c.limit * k} op={c.op} unit={u} label={cap(metricLabel(c.metric)) as string} height={236} /></Panel>}
        <Load state={exp}>{(e) => (
          <Panel title="Stored with this experiment">
            <div className="grid2" style={{ maxWidth: 900 }}>
              <dl className="kv"><dt>Model</dt><dd>{e.manifest.model.name}</dd><dt>Fingerprint</dt><dd className="mono">{e.manifest.model.fingerprint}</dd><dt>Created</dt><dd>{new Date(e.manifest.created).toLocaleString("en-GB")}</dd><dt>Physics</dt><dd>MuJoCo {e.manifest.versions.mujoco}</dd></dl>
              <dl className="kv"><dt>Task</dt><dd>{TASK_LABEL[e.manifest.config.task.type]}</dd><dt>Drawn by</dt><dd>{SAMPLING[e.manifest.config.sampling.method]?.name ?? e.manifest.config.sampling.method}, seed {e.manifest.config.sampling.seed}</dd><dt>What varies</dt><dd>{e.manifest.design.names.length} values</dd></dl>
            </div>
            {e.manifest.model.synthetic && <p className="small muted" style={{ marginTop: 10 }}>Synthetic reference design: the results describe the generated model, not a piece of hardware.</p>}
          </Panel>)}</Load>
      </>)}
    </Screen>
  );
}
