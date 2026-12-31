// How the machine does near its limits, over its travel, over its life, and how far each method can be trusted.
import { Fragment, useEffect, useMemo, useState } from "react";
import { adv, api, type AnyJson } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useArtifactJob } from "../hooks/useArtifactJob";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, plainName, unitText, words } from "../lib/names";
import { Coming } from "../components/Sketch";
import { Alert, Badge, Empty, Field, Load, MetricNum, NeedSelection, Num, Panel, Screen, Stat, cap, fmt, metricFmt, metricLabel, metricUnit, pct, signed } from "../components/ui";
import { HBars, Lines, Points } from "../components/charts";
import { EarlierRuns } from "../components/EarlierRuns";
import { PoseFields, TaskEditor, restPose, taskMetrics } from "../components/TaskEditor";
import { useTask } from "../hooks/useTask";
import { drivenJoints, jointOf, sweepRange, unitsOf, type Joint } from "../lib/joints";
import { RunFoot } from "./analysis";
import { ScenarioReplay } from "./robustness";

const label = (m: string) => cap(metricLabel(m)) as string;
/** Three digits are all a projection is good for. */
const rounded = (n: number) => whole(Number(n.toPrecision(3)));
const whole = (n: number) => Math.round(n).toLocaleString("en-GB");
const sign = (op: string) => (op === "<=" ? "≤" : "≥");
const share = (v: number) => (v > 0 && v < 5e-4 ? `${fmt(100 * v, 1)}\u202f%` : pct(v));
const mm = (v: number | null | undefined) => `${fmt(v == null ? v : v * 1000, 3)} mm`;

// ================================================================ adaptive

export function AdaptiveScreen() {
  const { modelId, go } = useApp();
  const model = useModel();
  const { joints, task, setTask } = useTask(model.data);
  const [metric, setMetric] = useState("");
  const [op, setOp] = useState<"<=" | ">=">("<=");
  const [limit, setLimit] = useState(NaN);
  const [cfg, setCfg] = useState({ initial: 30, budget: 120, population: 5000, seed: 0 });
  const [payload, setPayload] = useState<[number, number] | null>(null);
  const job = useArtifactJob("adaptive");
  const offered = task ? taskMetrics(task, joints) : [];
  // a task of another type, or on a joint that slides instead of turning, reports other metrics
  useEffect(() => { if (offered.length && !offered.includes(metric)) setMetric(offered[0]); }, [offered.join()]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!modelId) return <NeedSelection what="model" />;
  const run = () => task && job.start(() => adv.adaptive({ model_id: modelId, ...cfg, config: {
    name: `${metricLabel(metric)} ${sign(op)} ${metricFmt(metric, limit)}`, task, constraints: [{ name: metric, metric, op, limit }],
    operating: payload ? { payload_mass: { type: "uniform", low: payload[0], high: payload[1] } } : {} } }));
  const r = job.result;
  const live = job.job?.progress as AnyJson | undefined;
  const varies = !!task && (model.data?.spec.tolerances.length ?? 0) > 0;
  const [, unit] = metricUnit(metric);
  const first = r ? r.variables[r.surrogate_inputs[0]] : "";
  const unitOf = (id: string) => (id === "op.payload_mass" ? "kg" : unitText(model.data?.spec.tolerances.find((t) => t.id === id)?.unit));
  return (
    <Screen title={!r ? "Find rare failures with few simulations" : r.surrogate.leave_one_out_q2 < 0.5 ? `${r.simulations.failures_simulated} of ${r.simulations.total} simulated assemblies fail; how many of all would is still open` : `About ${share(r.surrogate.predicted_failure_fraction)} would fail, predicted from ${r.simulations.total} simulations`}
      about="Puts the simulations where passing turns into failing. A statistical stand-in (a Gaussian process) chooses the next assembly and predicts the share that fails; what was really simulated is always listed apart from what is predicted."
      leftWidth={344} left={<>
        <Panel title="What the machine does">
          {model.data && !varies && <Alert kind="warn">{task ? <>This model has no tolerances, so nothing varies. <button className="linkish" onClick={() => go("tolerances")}>Define them</button></> : <>No joint is driven. <button className="linkish" onClick={() => go("mechanics")}>Add a drive</button></>}</Alert>}
          {task && <TaskEditor task={task} joints={joints} onChange={setTask} />}
          <label className="check" style={{ marginTop: 12 }}><input type="checkbox" checked={!!payload} onChange={(e) => setPayload(e.target.checked ? [0, 0.5] : null)} /><span>Payload varies from 0 to 0.5 kg</span></label></Panel>
        <Panel title="What it has to achieve"><div className="form">
          <Field label="Limit-state metric" wide><select value={metric} onChange={(e) => setMetric(e.target.value)}>{offered.concat("min_mesh_backlash_mm").map((m) => <option key={m} value={m}>{label(m)}</option>)}</select></Field>
          <Field label="Operator"><select value={op} onChange={(e) => setOp(e.target.value as "<=" | ">=")}><option value="<=">at most</option><option value=">=">at least</option></select></Field>
          <Field label={`Limit${unit ? ` (${unit})` : ""}`}><MetricNum metric={metric} value={limit} onChange={setLimit} /></Field></div></Panel>
        <Panel title="Effort"><div className="form">
          <Field label="Simulation budget"><Num value={cfg.budget} min={4} step={1} onChange={(v) => setCfg({ ...cfg, budget: v })} /></Field>
          <Field label="Initial simulations"><Num value={cfg.initial} min={4} step={1} onChange={(v) => setCfg({ ...cfg, initial: v })} /></Field>
          <Field label="Assemblies predicted"><Num value={cfg.population} min={100} step={1} onChange={(v) => setCfg({ ...cfg, population: v })} /></Field>
          <Field label="Seed"><Num value={cfg.seed} step={1} onChange={(v) => setCfg({ ...cfg, seed: v })} /></Field></div></Panel>
        <EarlierRuns kind="adaptive" modelId={modelId} current={job.artifactId} onPick={job.load} /></>}
      leftFoot={<RunFoot a={job} text="Run" disabled={!task || !varies || !Number.isFinite(limit)} onRun={run} />}>
      {job.busy && <Panel title="Running"><div className="grid4">
        <Stat label="True simulations" value={`${live?.done ?? 0} of ${live?.total ?? cfg.budget}`} /><Stat label="Simulated failures" value={live?.simulated_failures ?? "–"} />
        <Stat label="Predicted share that fails" value={live?.predicted_failure_fraction == null ? "–" : pct(live.predicted_failure_fraction)} /><Stat label="Still undecided" value={live?.uncertain_population_points ?? "–"} sub="predicted assemblies near the limit" /></div></Panel>}
      {!r ? !job.busy && <Coming title="No run yet" kind="boundary" sees="every simulation as a mark, crowded where passing turns into failing">Give a limit on the left and start. A pass rate of 99 % and more takes far fewer simulations this way than by drawing at random.</Coming> : (<>
        <div className="grid4">
          <Stat label="True simulations" value={r.simulations.total} sub={`${r.simulations.initial} spread out, ${r.simulations.adaptive} chosen`} />
          <Stat label="Simulated failures" value={r.simulations.failures_simulated} tone={r.simulations.failures_simulated ? "neg" : undefined} sub="each confirmed by a simulation" />
          <Stat label="Surrogate PREDICTION" value={share(r.surrogate.predicted_failure_fraction)} sub={r.surrogate.leave_one_out_q2 < 0.5 ? "would fail, but do not rely on it" : `would fail, of ${whole(r.surrogate.population)} assemblies`} />
          <Stat label="Trust in the prediction (Q²)" value={fmt(r.surrogate.leave_one_out_q2, 2)} tone={r.surrogate.leave_one_out_q2 < 0.5 ? "neg" : undefined} sub={`1 is perfect; ${r.surrogate_inputs.length} of ${r.dimensions} dimensions used`} />
        </div>
        {r.surrogate.leave_one_out_q2 < 0.5 && <Alert kind="warn">The stand-in explains too little of what the simulations did to say how many would fail. The simulated failures are real; for the share, give it a larger budget or run a Monte Carlo experiment.</Alert>}
        <div className="grid2">
          <Panel title="Every simulated assembly, by distance to the limit">
            <Points points={r.simulated.map((s: AnyJson, i: number) => ({ x: s.values[first], y: s.margin, ok: s.passed, mark: r.points.kind[i] === "adaptive" }))} xLabel={`${nameOf(first)}${unitOf(first) ? `, ${unitOf(first)}` : ""}`} yLabel="Margin as a share of the limit" yLimit={0} failBelow height={330} />
            <p className="note">Diamonds were chosen by the method: they crowd at the limit. Red marks fail.</p></Panel>
          <Panel title="How the prediction settled">
            <Lines data={r.history.map((h: AnyJson) => ({ n: h.simulations, pf: 100 * h.predicted_failure_fraction }))} x="n" xLabel="Simulations" yLabel="Predicted share that fails, %" series={[{ key: "pf", name: "predicted share that fails" }]} height={330} />
            <p className="note">Stopped: {(r.stopping_reason as string).split(";")[0]}.{r.surrogate_inputs.length < r.dimensions && ` The stand-in looks at the ${r.surrogate_inputs.length} dimensions that matter most; what the others do counts as scatter.`}</p></Panel>
        </div>
      </>)}
    </Screen>
  );
}

/** Where the joints of this model are: values edited for another model do not count. */
const poseOf = (joints: Joint[], edited: Record<string, number>) =>
  Object.fromEntries(Object.entries(restPose(joints)).map(([j, v]) => [j, edited[j] ?? v]));

// ================================================================ workspace

const MAP_POSES = 400;
const MAPS: [string, string][] = [["error_rms", "Usual error"], ["error_max", "Largest error"], ["within_tolerance", "Within tolerance"], ["manipulability", "Manipulability"]];

export function WorkspaceScreen() {
  const { modelId } = useApp();
  const model = useModel();
  const joints = useMemo(() => [...Object.keys(model.data?.spec.drives ?? {}), ...Object.keys(model.data?.spec.held_joints ?? {})], [model.data]);
  const [grid, setGrid] = useState<Record<string, string>>({});
  const [source, setSource] = useState("virtual");
  const [samples, setSamples] = useState(30);
  const [tol, setTol] = useState(2.5);  // mm
  const [payload, setPayload] = useState(0);
  const [verify, setVerify] = useState(2);
  const [metricKey, setMetricKey] = useState("error_rms");
  const [cell, setCell] = useState<AnyJson | null>(null);
  const job = useArtifactJob("workspace");
  useEffect(() => {
    if (!joints.length || Object.keys(grid).length) return;
    let left = MAP_POSES;  // a grid grows with every joint: the first ones sweep, the others stay put
    setGrid(Object.fromEntries(joints.map((name, i) => {
      const j = jointOf(model.data, name); const [k] = unitsOf(j.slides).position; const [lo, hi] = sweepRange(j);
      const n = left >= 5 && i === 0 ? 5 : left >= 3 ? 3 : 1;
      left = Math.floor(left / n);
      const at = n === 1 ? [restPose([j])[name]] : Array.from({ length: n }, (_, q) => lo + ((hi - lo) * q) / (n - 1));
      return [name, at.map((v) => Number((v * k).toFixed(3))).join(", ")];
    })));
  }, [joints, grid]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!modelId) return <NeedSelection what="model" />;
  const parsed: Record<string, number[]> = {};
  for (const [k, v] of Object.entries(grid)) {
    const nums = v.split(/[,\s]+/).filter(Boolean).map(Number).filter(Number.isFinite);
    if (nums.length) parsed[k] = nums.map((v) => v / unitsOf(jointOf(model.data, k).slides).position[0]);
  }
  const size = Object.values(parsed).reduce((a, v) => a * v.length, 1);
  const shownAt = (name: string, v: number) => { const [k, u] = unitsOf(jointOf(model.data, name).slides).position; return `${fmt(v * k, 4)}${u === "°" ? "" : " "}${u}`; };
  const run = () => job.start(() => adv.workspace({ model_id: modelId, grid: parsed, source, samples, seed: 0, position_tolerance: tol / 1e3, payload_mass: payload, verify_poses: verify }));
  const r = job.result;
  const cells = (r?.cells ?? []) as AnyJson[];
  const reach = cells.filter((c) => c.reachable);
  const vals = reach.map((c) => (c[metricKey] ?? 0) as number);
  const hi = vals.length ? Math.max(...vals) : 1, lo = vals.length ? Math.min(...vals) : 0;
  const length = metricKey.startsWith("error"), show = (v: number) => (length ? mm(v) : metricKey === "within_tolerance" ? pct(v, 0) : fmt(v, 3));
  const worst = [...reach].sort((a, b) => b.error_rms - a.error_rms)[0];
  const good = reach.filter((c) => (c.within_tolerance ?? 0) >= 0.95).length;
  const where = (c: AnyJson) => Object.entries(c.pose as Record<string, number>).map(([k, v]) => `${plainName(k)} ${shownAt(k, v)}`).join(", ");
  return (
    <Screen title={r && worst ? (worst.within_tolerance !== undefined ? `At ${good} of ${reach.length} poses the tool stays within tolerance` : `The tool is least exact at ${where(worst)}`) : "How exact the tool is over its travel"}
      about={r && worst ? <>In at least 95 % of the assemblies, by the quick static method. The usual error is largest at {where(worst)}: {mm(worst.error_rms)}. {(r.beyond_linkage ?? 0) > 0 && `${r.beyond_linkage} poses that the linkage does not reach are left out.`}</> : "Puts the machine in one pose after another and works out where the tool of every assembly ends up. The worst poses are then checked with the full dynamic simulation."}
      leftWidth={316} left={<>
        <Panel title="Poses"><div className="col" style={{ gap: 14 }}>
          {joints.map((j) => <Field key={j} label={`${jointOf(model.data, j).slides ? "Positions" : "Angles"} · ${j} (${jointOf(model.data, j).slides ? "mm" : "deg"})`}><input className="input mono" value={grid[j] ?? ""} onChange={(e) => setGrid({ ...grid, [j]: e.target.value })} /></Field>)}
          {size > MAP_POSES && <Alert kind="warn">At most {MAP_POSES} poses: give some joints fewer values.</Alert>}</div></Panel>
        <Panel title="Machine"><div className="form">
          <Field label="Which one" wide><select value={source} onChange={(e) => setSource(e.target.value)}><option value="nominal">The nominal design</option><option value="virtual">Assemblies from the tolerances</option><option value="as_built">The measured parts</option></select></Field>
          <Field label="Assemblies"><Num value={samples} min={1} max={2000} step={1} onChange={setSamples} disabled={source !== "virtual"} /></Field>
          <Field label="Payload (kg)"><Num value={payload} min={0} onChange={setPayload} /></Field>
          <Field label="Tolerance (mm)"><Num value={tol} min={0} onChange={setTol} /></Field>
          <Field label="Poses to check fully"><Num value={verify} min={0} max={20} step={1} onChange={setVerify} /></Field></div>
          <p className="note">{size} poses{source === "virtual" && ` of ${samples} assemblies`}.</p></Panel>
        <EarlierRuns kind="workspace" modelId={modelId} current={job.artifactId} title="Earlier maps" onPick={(id) => { job.load(id); setCell(null); }} /></>}
      leftFoot={<RunFoot a={{ job: job.job, busy: job.busy }} text="Compute" disabled={size === 0 || size > MAP_POSES || !joints.length} onRun={run} />}>
      {!r ? !job.busy && <Coming title="No map yet" kind="map" sees="a field for every pose, coloured by the error that 95 % of the assemblies stay below">Say on the left which poses to try. The map is quasi-static and quick; its worst poses are simulated in full afterwards.</Coming> : (<>
        <Panel title="Where the tool goes" actions={<div className="seg" role="group" aria-label="What the colour shows">{MAPS.map(([k, t]) => <button key={k} className={metricKey === k ? "on" : ""} aria-pressed={metricKey === k} onClick={() => setMetricKey(k)}>{t}</button>)}</div>}>
          <Points height={420} equal r={8} name="Workspace map" xLabel="x of the tool, m" yLabel="z of the tool, m" tone={length ? "fail" : "data"}
            points={cells.map((c, i) => ({ x: c.position[0], y: c.position[2], label: String(i), shade: c.reachable ? ((c[metricKey] ?? 0) - lo) / (hi - lo || 1) : 0, ring: !!c.near_singular }))}
            describe={(p) => { const c = cells[Number(p.label)]; return <><b>{c.reachable ? show(c[metricKey] ?? 0) : "out of reach"}</b><br />{where(c)}</>; }} onPick={(l) => setCell(cells[Number(l)])} picked={cell ? String(cells.indexOf(cell)) : null} />
          <div className="keys"><span className="key"><i className="ramp" style={{ background: `linear-gradient(to right, var(--${length ? "fail" : "data"}-weak), var(--${length ? "fail" : "data"}))` }} />{show(lo)} to {show(hi)}</span>{cells.some((c) => c.near_singular) && <span className="key"><i className="dot" style={{ background: "none", border: "1.5px solid var(--text)" }} />near a singular pose</span>}<span>Choose a pose to see its numbers.</span></div>
        </Panel>
        <div className="grid2">
          <Panel title="The chosen pose">{!cell ? <p className="muted">None. Choose one in the map.</p> : (
            <dl className="kv">{Object.entries(cell.pose as Record<string, number>).map(([k, v]) => <Fragment key={k}><dt>{nameOf(k)}</dt><dd>{shownAt(k, v)}</dd></Fragment>)}
              {!cell.reachable ? <><dt>Reach</dt><dd>outside the joint range</dd></> : <><dt>Mean error</dt><dd>{mm(cell.error_mean)}</dd><dt>Usual error (RMS)</dt><dd>{mm(cell.error_rms)}</dd><dt>Largest error</dt><dd>{mm(cell.error_max)}</dd>
                {cell.within_tolerance !== undefined && <><dt>Within tolerance</dt><dd>{pct(cell.within_tolerance)}{cell.interval ? ` (${pct(cell.interval[0], 0)} to ${pct(cell.interval[1], 0)})` : ""}</dd></>}<dt>Manipulability</dt><dd>{fmt(cell.manipulability, 3)}</dd></>}{cell.note && <><dt>Note</dt><dd>{cell.note as string}</dd></>}</dl>)}</Panel>
          <Panel title="Level 2 check of the worst poses">{r.verification.length === 0 ? <p className="muted">{r.verification_note ?? "No pose was checked."}</p> : (<>
            <div className="table-wrap"><table className="grid"><thead><tr><th>Pose</th><th className="num">Quick method</th><th className="num">Full simulation</th></tr></thead><tbody>
              {r.verification.map((v: AnyJson, i: number) => <tr key={i}><td>{where(v)}</td><td className="num">{v.skipped ? "–" : mm(v.map_error_rms)}</td><td className="num">{v.skipped ? v.skipped : mm(v.error_rms)}</td></tr>)}</tbody></table></div>
            <p className="note">Usual error (RMS) of the same assemblies in both.</p></>)}</Panel>
        </div>
        <p className="small faint">{[r.collision, r.interval_method].filter(Boolean).map((t: string) => cap(t)).join(". ")}.</p>
      </>)}
    </Screen>
  );
}

// ================================================================ degradation

/** What a drive parameter is shown in: [multiplier, unit]. */
const stateUnit = (what: string, slides: boolean): [number, string] => ({ backlash: slides ? [1e6, "µm"] : [1e3, "mrad"], friction: [1, slides ? "N" : "N·m"], stiffness: [1, slides ? "N/m" : "N·m/rad"],
  radial_play: [1e6, "µm"], efficiency: [100, "%"], damping: [1, slides ? "N·s/m" : "N·m·s/rad"] } as Record<string, [number, string]>)[what] ?? [1, ""];
const WEARS = ["backlash", "friction", "stiffness", "radial_play", "efficiency", "damping"];

export function DegradationScreen() {
  const { modelId } = useApp();
  const model = useModel();
  const joints = useMemo(() => drivenJoints(model.data), [model.data]);
  const [mechs, setMechs] = useState<AnyJson[]>([]);
  const [cycles, setCycles] = useState("0, 100000, 250000, 500000, 750000, 1000000");
  const [edited, setPose] = useState<Record<string, number>>({});
  const [payload, setPayload] = useState(0);
  const [cons, setCons] = useState({ metric: "ee_error_final", limit: NaN });
  const [inspect, setInspect] = useState(100000);
  const job = useArtifactJob("degradation");
  if (!modelId) return <NeedSelection what="model" />;
  const joint = joints[0]?.name;
  const pose = poseOf(joints, edited);
  const actsOn = (m: AnyJson) => (joints.some((j) => j.name === m.joint) ? m.joint : joint) as string;
  const cyc = cycles.split(/[,\s]+/).filter(Boolean).map(Number);
  const ok = joint && mechs.length > 0 && mechs.every((m) => Number.isFinite(m.rate)) && Number.isFinite(cons.limit) && cyc.length >= 2 && cyc.every(Number.isFinite);
  const run = () => job.start(() => adv.degradation({ model_id: modelId, mechanisms: mechs.map((m) => ({ ...m, joint: actsOn(m), rate_std: Number.isFinite(m.rate_std) ? m.rate_std : null })),
    cycles: cyc, constraints: [{ name: cons.metric, metric: cons.metric, op: "<=", limit: cons.limit }], pose, payload_mass: payload, inspect_every: inspect || null }));
  const r = job.result;
  const series = ((r?.series ?? []) as AnyJson[]).filter((s) => s.valid);
  const keys = series.length ? Object.keys(series[0].state) : [];
  const c0 = r?.constraints[0], cross = r ? (Object.values(r.threshold_crossings as Record<string, AnyJson>)[0]) : null;
  const [ck, cu] = metricUnit(c0?.metric ?? "");
  const banded = series.some((s) => s.band);
  return (
    <Screen title={!r ? "What wear would do" : cross?.cycles == null ? `${label(c0.metric)} stays within its limit up to ${whole(series[series.length - 1]?.cycles ?? 0)} cycles` : `${label(c0.metric)} passes its limit after about ${rounded(cross.cycles)} cycles`}
      about={<>MODEL-BASED PROJECTION, not a prediction of service life: it carries the rates that you enter forward. There is no model of wear, lubrication, material or temperature behind it.</>}
      leftWidth={344} left={<>
        <Panel title="What changes with every cycle" actions={<select style={{ width: 116 }} value="" aria-label="Add mechanism" onChange={(e) => e.target.value && setMechs([...mechs, { parameter: e.target.value, kind: "linear", rate: NaN, rate_std: NaN, basis: "assumed", assumptions: "" }])}>
          <option value="">Add…</option>{WEARS.map((p) => <option key={p} value={p}>{words(p)}</option>)}</select>}>
          {mechs.length === 0 ? <p className="muted">Nothing yet. Add what changes, with a rate from your own data; a rate that is only assumed is marked as such.</p> : <div className="col" style={{ gap: 18 }}>{mechs.map((m, i) => {
            const upd = (p: AnyJson) => setMechs(mechs.map((x, j) => (j === i ? { ...x, ...p } : x)));
            return <div key={i}><div className="row center" style={{ marginBottom: 6 }}><h3 className="grow">{words(m.parameter)}</h3><button className="btn ghost small" onClick={() => setMechs(mechs.filter((_, j) => j !== i))}>Remove</button></div>
              <div className="form">
                {joints.length > 1 && <Field label="Joint" wide><select value={actsOn(m)} onChange={(e) => upd({ joint: e.target.value })}>{joints.map((j) => <option key={j.name}>{j.name}</option>)}</select></Field>}
                <Field label="Rate per cycle"><Num value={m.rate} onChange={(v) => upd({ rate: v })} /></Field>
                <Field label="Rate std (band)"><Num value={m.rate_std} min={0} onChange={(v) => upd({ rate_std: v })} /></Field>
                <Field label="Grows"><select value={m.kind} onChange={(e) => upd({ kind: e.target.value })}><option value="linear">evenly</option><option value="exponential">exponentially</option></select></Field>
                <Field label="Basis"><select value={m.basis} onChange={(e) => upd({ basis: e.target.value })}>{["measured", "fitted", "specified", "assumed"].map((b) => <option key={b}>{b}</option>)}</select></Field></div></div>; })}</div>}
        </Panel>
        <Panel title="Use"><div className="form">
          <Field label="Cycles" wide><input className="input mono" value={cycles} onChange={(e) => setCycles(e.target.value)} /></Field>
          <PoseFields joints={joints} value={pose} onChange={setPose} />
          <Field label="Payload (kg)"><Num value={payload} min={0} onChange={setPayload} /></Field>
          <Field label="Inspect every (cycles)" wide><Num value={inspect} min={0} onChange={setInspect} /></Field></div></Panel>
        <Panel title="What it has to keep"><div className="form">
          <Field label="Requirement"><select value={cons.metric} onChange={(e) => setCons({ ...cons, metric: e.target.value })}>{["ee_error_final", jointOf(model.data, joint ?? "").slides ? "travel_error_final" : "angle_error_final", "torque_utilisation_peak"].map((m) => <option key={m} value={m}>{label(m)}</option>)}</select></Field>
          <Field label={`≤ limit${metricUnit(cons.metric)[1] ? ` (${metricUnit(cons.metric)[1]})` : ""}`}><MetricNum metric={cons.metric} value={cons.limit} onChange={(v) => setCons({ ...cons, limit: v })} /></Field></div></Panel>
        <EarlierRuns kind="degradation" modelId={modelId} current={job.artifactId} onPick={job.load} title="Earlier projections" /></>}
      leftFoot={<RunFoot a={{ job: job.job, busy: job.busy }} text="Project" disabled={!ok} onRun={run} />}>
      {!r ? !job.busy && <Coming title="No projection yet" kind="wear" sees="the error over the cycles with its spread, and where it crosses the limit">Say on the left what changes with every cycle, and give a limit. MotionProof knows no wear rates; they are yours.</Coming> : (<>
        <Panel title={`${label(c0.metric)} over the cycles`}>
          <Lines data={series.map((s) => ({ n: s.cycles, value: s.metrics[c0.metric] * ck, lo: s.band ? s.band[c0.metric][0] * ck : NaN, hi: s.band ? s.band[c0.metric][1] * ck : NaN }))} x="n" xLabel="Cycles" yLabel={`${label(c0.metric)}${cu ? `, ${cu}` : ""}`}
            series={[{ key: "value", name: "projection" }]} band={banded ? ["lo", "hi"] : undefined} limit={{ value: c0.limit * ck }} dots height={320} />
          <p className="note">{banded && "Shaded: with the rates 1.96 standard deviations slower and faster. "}{Object.values((r.maintenance ?? {}) as Record<string, AnyJson>).filter((m) => m.last_inspection_before_crossing != null).map((m) => `With an inspection every ${whole(m.inspect_every)} cycles, the last one before the limit is at ${whole(m.last_inspection_before_crossing)}.`).join(" ")}</p></Panel>
        <div className="grid2">{keys.map((key) => { const [joint2, what] = key.includes(".") ? key.split(".") : [joint ?? "", key], [f, unit] = stateUnit(what, jointOf(model.data, joint2).slides); return (
          <Panel key={key} title={`${words(what)}${joints.length > 1 ? ` of ${joint2}` : ""}`}><Lines data={series.map((s) => ({ n: s.cycles, v: s.state[key] * f }))} x="n" xLabel="Cycles" yLabel={unit} series={[{ key: "v", name: words(what) }]} height={210} /></Panel>); })}
          <Panel title="Assumptions"><ul className="notes">{r.assumptions.map((a: string, i: number) => <li key={i}>{cap(a.replace(/^(\w+)\.(\w+)/, (_, j, w) => `${words(w)} of ${j}`))}</li>)}</ul></Panel></div>
      </>)}
    </Screen>
  );
}

// ================================================================ fidelity

const LEVELS: [string, string, string, boolean][] = [
  ["Level 1", "Quick and static", "One equilibrium per pose: kinematics, gravity, backlash and windup", true],
  ["Level 2", "Full dynamics", "The motion over time: also inertia, friction and the limits of the motor", true],
  ["Level 3", "Contact and stress", "Tooth contact and deformation of the parts. Not implemented", false],
  ["Level 4", "The machine itself", "Measurements on hardware, brought in under Evidence", true]];

export function FidelityScreen() {
  const { modelId } = useApp();
  const model = useModel();
  const joints = useMemo(() => drivenJoints(model.data), [model.data]);
  const [edited, setPose] = useState<Record<string, number>>({});
  const pose = poseOf(joints, edited);
  const [samples, setSamples] = useState(10);
  const job = useArtifactJob("fidelity");
  if (!modelId) return <NeedSelection what="model" />;
  const r = job.result;
  const rows = Object.entries((r?.metrics ?? {}) as Record<string, AnyJson>);
  const main = rows.find(([k]) => k.startsWith("ee_error")) ?? rows[0];
  return (
    <Screen title={main ? `The quick method is within ${metricFmt(main[0], main[1].p95_abs_difference)} of the full simulation` : "How far the quick method can be trusted"}
      about={main ? <>For the {metricLabel(main[0])}, in 95 % of {r!.variants} assemblies. Where a verdict lies closer to a limit than this, only the full simulation decides.</> : "Computes the same assemblies with the quick static method and with the full dynamic simulation, and shows how far apart they are."}
      leftWidth={284} left={<>
        <Panel title="Compare"><div className="form">
          <PoseFields joints={joints} value={pose} onChange={setPose} />
          <Field label="Variants"><Num value={samples} min={1} max={500} step={1} onChange={setSamples} /></Field></div></Panel>
        <EarlierRuns kind="fidelity" modelId={modelId} current={job.artifactId} onPick={job.load} title="Earlier comparisons" /></>}
      leftFoot={<RunFoot a={{ job: job.job, busy: job.busy }} text="Compare L1 and L2" disabled={!joints.length || !(samples >= 1)} onRun={() => job.start(() => adv.fidelity({ model_id: modelId, pose, samples }))} />}>
      {r ? <Panel title={`L1 versus L2 on ${r.variants} variants`}>
        <div className="table-wrap"><table className="grid"><thead><tr><th>Result</th><th className="num">Difference on average</th><th className="num">In 95 % at most</th><th className="num">At most</th><th className="num">In 95 %, of the value</th></tr></thead><tbody>
          {rows.map(([k, v]) => <tr key={k}><td>{label(k)}</td><td className="num">{metricFmt(k, v.mean_difference)}</td><td className="num">{metricFmt(k, v.p95_abs_difference)}</td><td className="num">{metricFmt(k, v.max_abs_difference)}</td><td className="num">{pct(v.p95_abs_relative)}</td></tr>)}</tbody></table></div>
        {r.note && <p className="note">{cap(r.note)}</p>}</Panel> : !job.busy && <Coming title="No comparison yet" kind="curves" sees="both models over the same assemblies, and how far they are apart">Choose a pose on the left. If the quick model agrees with the full one, a map or a search can use it.</Coming>}
      <Panel title="The four levels"><div className="table-wrap"><table className="grid"><tbody>
        {LEVELS.map(([l, n, about, there]) => <tr key={l} className={there ? "" : "faint"}><td style={{ width: 80 }}>{l}</td><td style={{ width: 170 }}><b style={{ fontWeight: 600 }}>{n}</b></td><td>{about}</td></tr>)}</tbody></table></div></Panel>
    </Screen>
  );
}

// ================================================================ failure investigation

export function InvestigationScreen() {
  const { experimentId, scenarioId, setScenario } = useApp();
  const exp = useExperiment();
  const failed = useAsync(experimentId ? () => api.results(experimentId, "failed", undefined, 200) : null, [experimentId]);
  const job = useArtifactJob("rootcause");
  const rows = failed.data?.results ?? [];
  // the assembly chosen on another screen, as long as it is one that fails here
  const scenario = rows.find((x) => x.id === scenarioId)?.id ?? rows[0]?.id ?? null;
  if (!experimentId) return <NeedSelection what="experiment" />;
  const r = job.result && job.result.scenario === scenario ? job.result : null;
  const found = ((r?.contributions ?? []) as AnyJson[]).filter((c) => c.counterfactual);
  const fixes = found.filter((c) => c.counterfactual.fixes_failure), top = found.find((c) => c.counterfactual.improvement > 0);
  const [k, u] = metricUnit(r?.metric ?? "");
  const value = (c: AnyJson, v: number) => `${fmt(v, 4)}${c.unit ? ` ${unitText(c.unit)}` : ""}`;
  return (
    <Screen title={!scenario ? "Why an assembly fails" : !r ? `Why ${scenario} fails` : fixes.length ? `With ${plainName(fixes[0].parameter)} as designed, ${scenario} would pass` : top ? `No single dimension makes ${scenario} fail` : `The cause of ${scenario} is not one dimension`}
      about={r ? <>{label(r.metric)} is {metricFmt(r.metric, r.value)}, the limit is {metricFmt(r.metric, r.limit)}. {fixes.length > 1 ? `The same holds for ${fixes.slice(1).map((c) => plainName(c.parameter)).join(", ")}, each on its own.` : fixes.length ? "None of the other dimensions does that on its own." : "Setting one dimension to its design value helps, but never enough: several act together."}</> : "Sets one dimension after another to its design value and simulates the assembly again. What makes it pass is a cause, at least in the model."}
      leftWidth={248} leftFlush leftLabel="Failed assemblies" left={<Load state={failed}>{(d) => d.results.length === 0 ? <Empty title="No assembly fails">Nothing to investigate in {exp.data?.name ?? "this experiment"}.</Empty> : (
        <Panel title={`${whole(d.total ?? d.results.length)} fail`} flush><div className="list">{d.results.map((s) => <button key={s.id} className={`list-item ${s.id === scenario ? "selected" : ""}`} aria-current={s.id === scenario} onClick={() => setScenario(s.id)}>
          <span className="name">{s.id}<small>{[...new Set(s.failures.map((f) => (f.name ? plainName(f.name) : words(f.category))))].join(", ")}</small></span></button>)}</div></Panel>)}</Load>}
      leftFoot={scenario && <RunFoot a={{ job: job.job, busy: job.busy }} text={`Investigate ${scenario}`} onRun={() => job.start(() => adv.rootcause(experimentId, scenario))} />}>
      {r && <Panel title={`${label(r.metric)} with one dimension as designed`}>
        <HBars rows={found.map((c) => ({ name: c.parameter, title: nameOf(c.parameter), value: c.counterfactual.metric_after * k }))} label={`${label(r.metric)}${u ? `, ${u}` : ""}; dashed: the limit`} target={r.limit * k} />
        <div className="table-wrap" style={{ marginTop: 18 }}><table className="grid"><thead><tr><th>Dimension</th><th className="num">In this assembly</th><th className="num">As designed</th><th>Then it</th><th className="num">Better by</th><th className="num" title="First-order change of the result caused by this deviation, from two small steps">Local effect</th><th className="num" title="Do failing and passing assemblies differ in it? Kolmogorov-Smirnov test; small means yes">Differs in failures (p)</th></tr></thead><tbody>
          {(r.contributions as AnyJson[]).map((c) => <tr key={c.parameter}><td title={c.parameter}>{nameOf(c.parameter)}</td><td className="num">{value(c, c.value)}</td><td className="num muted">{value(c, c.reference)}</td>
            <td>{!c.counterfactual ? <Badge kind="warn">cannot be simulated</Badge> : c.counterfactual.fixes_failure ? <Badge kind="ok">passes</Badge> : <Badge>still fails</Badge>}</td><td className="num">{c.counterfactual ? pct(c.counterfactual.relative_improvement, 0) : "–"}</td>
            <td className="num">{signed(c.local_first_order_effect * k, 2)} {u}</td><td className="num muted">{c.association ? fmt(c.association.p_value, 2) : "–"}</td></tr>)}</tbody></table></div>
        <p className="note">{r.simulations_run} simulations. A simulation with one value changed shows a cause within the model; the last column only shows that two things go together.</p></Panel>}
      {scenario && <ScenarioReplay key={scenario} experimentId={experimentId} scenario={scenario} constraints={exp.data?.manifest.config.constraints ?? []} />}
    </Screen>
  );
}

