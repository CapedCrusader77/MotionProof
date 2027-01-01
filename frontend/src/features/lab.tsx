// The bench: parts from a process, a joint on a rig, a specification that has to earn its cost, and
// the evidence behind every number.
import { useEffect, useMemo, useState } from "react";
import { Download, Trash2 } from "lucide-react";
import { adv, type AnyJson } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useArtifactJob } from "../hooks/useArtifactJob";
import { useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, plainName, unitText, words } from "../lib/names";
import { Coming } from "../components/Sketch";
import { Alert, Badge, Empty, Field, Load, MetricNum, NeedSelection, Num, Panel, Screen, Spinner, Stat, Tabs, cap, fmt, metricFmt, metricLabel, metricUnit, pct, signed } from "../components/ui";
import { Histogram, Lines, Points, Rate } from "../components/charts";
import { EarlierRuns } from "../components/EarlierRuns";
import { TASK_LABEL, TaskEditor, taskMetrics } from "../components/TaskEditor";
import { useTask } from "../hooks/useTask";
import { drivenJoints } from "../lib/joints";
import type { Tolerance } from "../lib/types";
import { Picks, RunFoot } from "./analysis";

const label = (m: string) => cap(metricLabel(m)) as string;
const whole = (n: number) => n.toLocaleString("en-GB");

// ================================================================ process batches

interface SourceRow { level: string; std: number; shared_group: string; enabled: boolean; basis: string }
interface FeatureRow { feature: string; process: string; target: number; lower: number; upper: number; unit: string; sources: SourceRow[]; drift: number }

export function ProcessScreen() {
  const { modelId } = useApp();
  const model = useModel();
  const [features, setFeatures] = useState<FeatureRow[]>([]);
  const [plan, setPlan] = useState({ batches: 4, setups_per_batch: 5, parts_per_setup: 20, tool_life_parts: 0, seed: 1 });
  const job = useArtifactJob("batch");
  const tols = model.data?.spec.tolerances ?? [];
  if (!modelId) return <NeedSelection what="model" />;
  const add = (t: Tolerance) => setFeatures([...features, { feature: t.id, process: "", target: (t.nominal + t.lower + t.nominal + t.upper) / 2,
    lower: t.nominal + t.lower, upper: t.nominal + t.upper, unit: t.unit, drift: 0,
    sources: [{ level: "part", std: NaN, shared_group: "", enabled: true, basis: "assumed" }] }]);
  const upd = (i: number, p: Partial<FeatureRow>) => setFeatures(features.map((f, j) => (j === i ? { ...f, ...p } : f)));
  const valid = features.length > 0 && features.every((f) => f.process.trim() && f.sources.every((s) => Number.isFinite(s.std) && s.std >= 0));
  const run = () => job.start(() => adv.batch({ model_id: modelId, name: "virtual batch", plan: { ...plan, tool_life_parts: plan.tool_life_parts || null },
    process: { name: "process model", features: features.map((f) => ({ feature: f.feature, process: f.process, target: f.target, unit: f.unit,
      lower_limit: f.lower, upper_limit: f.upper, drift: f.drift ? { kind: "linear", rate: f.drift, basis: "assumed" } : { kind: "none" },
      sources: f.sources.map((s) => ({ level: s.level, std: s.std, enabled: s.enabled, basis: s.basis, shared_group: s.shared_group || null })) })) } }));
  const r = job.result;
  const worst = r ? Object.entries(r.summary as Record<string, AnyJson>).sort((a, b) => b[1].out_of_spec_fraction - a[1].out_of_spec_fraction)[0] : null;
  const parts = plan.batches * plan.setups_per_batch * plan.parts_per_setup;
  return (
    <Screen title={!worst ? "What a process makes of the tolerances" : worst[1].out_of_spec ? `${pct(worst[1].out_of_spec_fraction, 1)} of the parts miss the limits of the ${plainName(worst[0])}` : `All ${whole(r!.parts)} parts are within their limits`}
      about="Draws parts batch by batch, setup by setup and tool by tool from the scatter that you state for each. It is statistics, not a simulation of machining, and nothing is filled in for you."
      leftWidth={400} left={<>
        <Panel title="Dimensions made" actions={<select style={{ width: 190 }} value="" aria-label="Add feature" onChange={(e) => { const t = tols.find((x) => x.id === e.target.value); if (t) add(t); }}>
          <option value="">Add a dimension…</option>{tols.filter((t) => !features.some((f) => f.feature === t.id)).map((t) => <option key={t.id} value={t.id}>{nameOf(t.id)}</option>)}</select>}>
          {features.length === 0 ? <p className="muted">None yet. Add the dimensions that this process produces.</p> : <div className="col" style={{ gap: 24 }}>{features.map((f, i) => (
            <div key={f.feature}>
              <div className="row center" style={{ marginBottom: 6 }}><h3 className="grow" title={f.feature}>{nameOf(f.feature)}</h3><button className="btn ghost small" onClick={() => setFeatures(features.filter((_, j) => j !== i))}>Remove</button></div>
              <div className="form">
                <Field label="Process"><input className="input" value={f.process} placeholder="turned, ground…" onChange={(e) => upd(i, { process: e.target.value })} /></Field>
                <Field label={`Target${unitText(f.unit) ? ` (${unitText(f.unit)})` : ""}`}><Num value={f.target} onChange={(v) => upd(i, { target: v })} /></Field>
                <Field label="Lower limit"><Num value={f.lower} onChange={(v) => upd(i, { lower: v })} /></Field>
                <Field label="Upper limit"><Num value={f.upper} onChange={(v) => upd(i, { upper: v })} /></Field></div>
              <h4 style={{ margin: "14px 0 6px" }}>Scatter{unitText(f.unit) && <span className="muted"> ({unitText(f.unit)}, one standard deviation)</span>}</h4>
              <div className="col" style={{ gap: 8 }}>{f.sources.map((s, k) => { const us = (p: Partial<SourceRow>) => upd(i, { sources: f.sources.map((x, m) => (m === k ? { ...x, ...p } : x)) }); return (
                <div key={k} className="source-row">
                  <input type="checkbox" checked={s.enabled} onChange={(e) => us({ enabled: e.target.checked })} aria-label="Enabled" title="Switch this source off to see what it does" />
                  <select value={s.level} onChange={(e) => us({ level: e.target.value })} aria-label="Level">{["batch", "setup", "tool", "part", "measurement"].map((l) => <option key={l} value={l}>per {l}</option>)}</select>
                  <Num value={s.std} min={0} onChange={(v) => us({ std: v })} ariaLabel="Standard deviation" />
                  <select value={s.basis} onChange={(e) => us({ basis: e.target.value })} aria-label="Basis">{["measured", "specified", "assumed"].map((l) => <option key={l}>{l}</option>)}</select>
                  <button className="btn ghost small" onClick={() => upd(i, { sources: f.sources.filter((_, m) => m !== k) })} aria-label="Remove source" disabled={f.sources.length === 1}><Trash2 /></button>
                  {s.level !== "part" && s.level !== "measurement" && <input className="input shared" value={s.shared_group} placeholder="shared with (a name)" title="Sources with the same name are drawn together and move their dimensions together" aria-label="Shared group" onChange={(e) => us({ shared_group: e.target.value })} />}</div>); })}</div>
              <div className="row center" style={{ marginTop: 8 }}><button className="btn small" onClick={() => upd(i, { sources: [...f.sources, { level: "setup", std: NaN, shared_group: "", enabled: true, basis: "assumed" }] })}>Add source</button><span className="spacer" />
                <label className="row center muted small" style={{ gap: 8 }}>Tool wear per part<div style={{ width: 90 }}><Num value={f.drift} onChange={(v) => upd(i, { drift: v })} ariaLabel="Drift per part" /></div></label></div>
            </div>))}</div>}
        </Panel>
        <Panel title="How many"><div className="form">
          <Field label="Batches"><Num value={plan.batches} min={1} step={1} onChange={(v) => setPlan({ ...plan, batches: v })} /></Field>
          <Field label="Setups per batch"><Num value={plan.setups_per_batch} min={1} step={1} onChange={(v) => setPlan({ ...plan, setups_per_batch: v })} /></Field>
          <Field label="Parts per setup"><Num value={plan.parts_per_setup} min={1} step={1} onChange={(v) => setPlan({ ...plan, parts_per_setup: v })} /></Field>
          <Field label="Parts per tool" hint="0: one tool lasts"><Num value={plan.tool_life_parts} min={0} step={1} onChange={(v) => setPlan({ ...plan, tool_life_parts: v })} /></Field>
          <Field label="Seed"><Num value={plan.seed} step={1} onChange={(v) => setPlan({ ...plan, seed: v })} /></Field></div>
          {!valid && features.length > 0 && <p className="note">Every dimension needs the name of its process, and every source a standard deviation.</p>}</Panel>
        <EarlierRuns kind="batch" modelId={modelId} current={job.artifactId} onPick={job.load} title="Earlier batches" /></>}
      leftFoot={<RunFoot a={{ job: job.job, busy: job.busy }} text="Generate" disabled={!valid} onRun={run}>{Number.isFinite(parts) && <span className="small muted">{whole(parts)} parts</span>}</RunFoot>}>
      {r ? <BatchResult r={r} tols={tols} /> : !job.busy && <Coming title="No batch yet" kind="batches" sees="the parts in the order they are made: batch by batch, with the drift of the tool">Add on the left the dimensions that the process makes, and how far batches, setups and tools scatter.</Coming>}
    </Screen>
  );
}

function BatchResult({ r, tols }: { r: AnyJson; tols: Tolerance[] }) {
  const feats = Object.keys(r.summary);
  const [f, setF] = useState(feats[0]);
  const at = feats.includes(f) ? f : feats[0];
  const s = r.summary[at], vc = r.variance_components[at], ch = r.control_charts[at], unit = unitText(s.unit), t = tols.find((x) => x.id === at);
  const hist = useMemo(() => { const v: number[] = r.samples[at] ?? []; const lo = Math.min(...v), hi = Math.max(...v), n = 30, w = (hi - lo) / n || 1e-12;
    const c = new Array(n).fill(0); v.forEach((x) => { c[Math.min(n - 1, Math.floor((x - lo) / w))] += 1; }); return { x: c.map((_, i) => lo + (i + 0.5) * w), count: c, width: w }; }, [r, at]);
  const total = vc.error ? 0 : vc.batch_std ** 2 + vc.setup_std ** 2 + vc.part_std ** 2;
  const cor = r.correlation, i = cor.features.indexOf(at), linked = cor.features.map((x: string, k: number) => ({ x, v: cor.matrix[i]?.[k] ?? 0 })).filter((q: AnyJson) => q.x !== at && Math.abs(q.v) > 0.2);
  return (<>
    {feats.length > 1 && <Tabs tabs={feats.map((x) => [x, nameOf(x)] as [string, string])} value={at} onChange={setF} />}
    <div className="grid4">
      <Stat label="Out of specification" value={pct(s.out_of_spec_fraction, 2)} tone={s.out_of_spec ? "neg" : undefined} sub={`${s.out_of_spec} of ${whole(r.parts)} parts`} /><Stat label="Mean" value={`${fmt(s.mean, 7)} ${unit}`} /><Stat label="Standard deviation" value={`${fmt(s.std, 3)} ${unit}`} />
      <Stat label="Cp, Cpk" value={`${fmt(s.cp, 3)}, ${fmt(s.cpk, 3)}`} sub={s.note} /></div>
    <div className="grid2">
      <Panel title={`${nameOf(at)} of the parts`}><Histogram hist={hist} unit={unit} height={250} count="parts" name={nameOf(at)} zone={t ? [t.nominal + t.lower, t.nominal + t.upper] : undefined} />
        {linked.length > 0 && <p className="note">{`Moves together with ${linked.map((q: AnyJson) => `${plainName(q.x)} (correlation ${signed(q.v, 2)})`).join(", ")}.`}</p>}</Panel>
      <Panel title="Mean of every setup, on a control chart">{ch.error ? <p className="muted">{cap(ch.error)}.</p> : (<>
        <Lines data={ch.xbar.map((v: number, k: number) => ({ i: k + 1, mean: v, ucl: ch.ucl, lcl: ch.lcl, centre: ch.centre }))} x="i" xLabel="Setup" yLabel={unit} dots
          series={[{ key: "mean", name: "mean" }, { key: "ucl", name: "control limits", dashed: true, color: "var(--fail)" }, { key: "lcl", name: "", dashed: true, color: "var(--fail)" }, { key: "centre", name: "centre", dashed: true, color: "var(--faint)" }].filter((q) => q.name || q.key === "lcl")} height={250} />
        <p className="note">{cap(ch.statement)}{ch.signals.length ? `: ${ch.signals.join("; ")}` : ""}.</p></>)}</Panel>
    </div>
    <div className="grid2">
      <Panel title="Where the scatter comes from">{vc.error ? <p className="muted">{cap(vc.error)}.</p> : (<>
        <table className="grid"><tbody>{([["From batch to batch", vc.batch_std], ["From setup to setup", vc.setup_std], ["From part to part", vc.part_std]] as [string, number][]).map(([n, v]) => <tr key={n}><td>{n}</td><td className="num">{fmt(v, 3)} {unit}</td><td className="mid" style={{ width: "36%" }}><Rate value={total ? v ** 2 / total : 0} /></td><td className="num" style={{ width: 60 }}>{pct(total ? v ** 2 / total : 0, 0)}</td></tr>)}</tbody></table>
        <p className="note">Recovered from the parts alone, as shares of the variance. {vc.notes.map((n: string) => `${cap(n) as string}.`).join(" ")}</p></>)}</Panel>
      <Panel title="What it does to the fits">
        <table className="grid"><thead><tr><th>Fit</th><th className="num">Clearance</th><th className="num">Scatter</th><th className="num">Interference</th></tr></thead><tbody>
          {Object.entries(r.assemblies.fits as Record<string, AnyJson>).map(([k, v]) => <tr key={k}><td>{nameOf(k)}</td><td className="num">{fmt(v.mean * 1000, 4)} µm</td><td className="num">{fmt(v.std * 1000, 3)} µm</td><td className="num">{pct(v.interference_fraction)}</td></tr>)}</tbody></table>
        <p className="note">{whole(r.assemblies.evaluated)} assemblies. {Object.keys(r.assemblies.violations).length ? `Do not go together: ${Object.entries(r.assemblies.violations).map(([k, v]) => `${words(k).toLowerCase()} ${v}`).join(", ")}.` : "All of them go together."}</p></Panel>
    </div>
  </>);
}

// ================================================================ hardware

export function HardwareScreen() {
  const { modelId } = useApp();
  const model = useModel();
  const devices = useAsync(() => adv.devices(), []);
  // the rig protocol carries encoder angles: joints that slide are measured with other equipment
  const joints = drivenJoints(model.data);
  const driven = joints.filter((j) => !j.slides).map((j) => j.name);
  const [device, setDevice] = useState("simulated");
  const [test, setTest] = useState({ joint: "", kind: "reversal", centre: 1.5708, excursion: 0.15, move_time: 1.0, settle: 0.5, cycles: 1, load_mass: 0 });
  const [limits, setLimits] = useState({ travel_min: 1.2, travel_max: 1.95, max_speed: 0.8, max_duration: 20, watchdog_ms: 200, max_lost_packets: 20 });
  const [truth, setTruth] = useState(0.009);
  const [confirm, setConfirm] = useState(false);
  const job = useArtifactJob("session");
  const known = driven.includes(test.joint);
  useEffect(() => { if (!known && (driven[0] ?? "") !== test.joint) setTest((t) => ({ ...t, joint: driven[0] ?? "" })); }, [known, driven, test.joint]);
  if (!modelId) return <NeedSelection what="model" />;
  const simulated = device === "simulated";
  const peak = 1.875 * test.excursion / test.move_time;
  const lo = test.centre - (test.kind === "reversal" ? test.excursion : 0), hi = test.centre + test.excursion;
  const checks = [["Travel within the limits", lo >= limits.travel_min && hi <= limits.travel_max, `${fmt(lo)} to ${fmt(hi)} rad`],
    ["Peak speed within the limit", peak <= limits.max_speed, `${fmt(peak)} rad/s`]] as [string, boolean, string][];
  const run = () => { void job.start(() => adv.hardware({ model_id: modelId, device, test, limits, confirm_actuation: confirm,
    simulated_truth: simulated ? { backlash: truth } : {} })); setConfirm(false); };
  const r = job.result, out = r?.comparison?.signals?.output_angle;
  const deg = (v: number) => `${fmt((v * 180) / Math.PI, 3)}°`;
  return (
    <Screen title={!r ? "Move a joint on the rig" : out ? `The rig is within ${fmt(out.max_abs * 1000, 3)} mrad of the model` : `Session ${words(r.status).toLowerCase()}`}
      about={!r ? "Runs one move on a joint, records it and lays it beside what the model says. Nothing moves until you confirm that one run." : <>{r.source === "SIMULATED DEVICE" ? "SIMULATED DEVICE: this checks the way from the rig to the result, not the physics. " : `${r.device?.device ?? "Device"}, firmware ${r.device?.firmware ?? "unknown"}. `}{r.abort_reason ? `${cap(r.abort_reason) as string}.` : ""}</>}
      actions={r && <a className="btn" href={adv.hardwareCsv(r.id)} download><Download />Recording as CSV</a>}
      leftWidth={344} left={<>
        <Panel title="Device"><Load state={devices}>{(list) => (<>
          <select value={device} onChange={(e) => setDevice(e.target.value)} aria-label="Device">{list.map((d) => <option key={d.id} value={d.id} disabled={!d.available}>{d.id === "simulated" ? "Simulated device" : d.id}: {d.description}</option>)}</select>
          <p className="note">{simulated ? "Runs inside this program. No rig is needed and nothing moves." : "USB serial, JSON lines. Emergency stop is device flag bit 0; the hardware circuit is required."}</p></>)}</Load>
          {!simulated && <Alert kind="warn"><b>Software limits are not a safety system.</b> They do not replace a wired emergency stop, mechanical end stops or an electrical check of the rig.</Alert>}
          {joints.some((j) => j.slides) && <Alert kind="info">The rig measures angles. {joints.filter((j) => j.slides).map((j) => j.name).join(", ")} slides: record it with your own equipment and use Calibration.</Alert>}</Panel>
        <Panel title="Move"><div className="form">
          <Field label="Joint"><select value={test.joint} onChange={(e) => setTest({ ...test, joint: e.target.value })}>{driven.map((j) => <option key={j}>{j}</option>)}</select></Field>
          <Field label="Kind"><select value={test.kind} onChange={(e) => setTest({ ...test, kind: e.target.value })}><option value="reversal">Reversal</option><option value="cycles">Repeated cycles</option></select></Field>
          <Field label="Centre (rad)" hint={deg(test.centre)}><Num value={test.centre} onChange={(v) => setTest({ ...test, centre: v })} /></Field>
          <Field label="Excursion (rad)" hint={deg(test.excursion)}><Num value={test.excursion} min={0.001} onChange={(v) => setTest({ ...test, excursion: v })} /></Field>
          <Field label="Move time (s)"><Num value={test.move_time} min={0.05} onChange={(v) => setTest({ ...test, move_time: v })} /></Field>
          <Field label="Settle (s)"><Num value={test.settle} min={0.05} onChange={(v) => setTest({ ...test, settle: v })} /></Field>
          {test.kind === "cycles" && <Field label="Cycles"><Num value={test.cycles} min={1} max={100} step={1} onChange={(v) => setTest({ ...test, cycles: v })} /></Field>}
          <Field label="Load (kg)"><Num value={test.load_mass} min={0} onChange={(v) => setTest({ ...test, load_mass: v })} /></Field>
          {simulated && <Field label="Simulated rig backlash (rad)" wide hint="What the simulated rig really has. Calibration should find it."><Num value={truth} min={0} onChange={setTruth} /></Field>}</div></Panel>
        <Panel title="Stop the run if"><div className="form">
          <Field label="Below (rad)"><Num value={limits.travel_min} onChange={(v) => setLimits({ ...limits, travel_min: v })} /></Field>
          <Field label="Above (rad)"><Num value={limits.travel_max} onChange={(v) => setLimits({ ...limits, travel_max: v })} /></Field>
          <Field label="Faster than (rad/s)"><Num value={limits.max_speed} min={0.001} onChange={(v) => setLimits({ ...limits, max_speed: v })} /></Field>
          <Field label="Longer than (s)"><Num value={limits.max_duration} min={1} onChange={(v) => setLimits({ ...limits, max_duration: v })} /></Field>
          <Field label="Silent for (ms)"><Num value={limits.watchdog_ms} min={1} onChange={(v) => setLimits({ ...limits, watchdog_ms: v })} /></Field>
          <Field label="Packets lost"><Num value={limits.max_lost_packets} min={0} step={1} onChange={(v) => setLimits({ ...limits, max_lost_packets: v })} /></Field></div>
          <table className="grid" style={{ marginTop: 14 }}><tbody>{checks.map(([n, ok, d]) => <tr key={n}><td><Badge kind={ok ? "ok" : "bad"}>{n}</Badge></td><td className="num muted">{d}</td></tr>)}</tbody></table></Panel>
        <EarlierRuns kind="hardware" modelId={modelId} current={job.artifactId} onPick={job.load} title="Earlier sessions" /></>}
      leftFoot={<><label className="check"><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /><span>I have checked the rig, its stops and the emergency stop; start this one run.</span></label>
        {job.busy && <Spinner label="Running" />}<button className="btn primary" disabled={!confirm || job.busy || !test.joint || checks.some((c) => !c[1])} onClick={run}>Start test</button></>}>
      {!r ? !job.busy && <Coming title="No session yet" kind="recording" sees="the recorded motion on top of what the model predicts">Set the move and its limits on the left, confirm, and start. The simulated device lets you try it without a rig.</Coming> : (<>
        <div className="grid4"><Stat label="Source" value={r.source === "SIMULATED DEVICE" ? "Simulated device" : r.source} /><Stat label="Status" value={words(r.status)} tone={r.status === "completed" ? undefined : "neg"} />
          <Stat label="Samples" value={whole(r.samples)} sub={`${r.lost_packets} lost, ${r.malformed_messages} malformed`} />
          {r.comparison?.measured_lost_motion !== undefined && <Stat label="Lost motion" value={`${fmt(r.comparison.measured_lost_motion * 1000, 3)} mrad`} sub={`the model says ${fmt((r.comparison.predicted_lost_motion ?? NaN) * 1000, 3)} mrad`} />}</div>
        {out && (<>
          <Panel title="Output angle, measured and predicted">
            <Lines data={out.series.t.map((t: number, i: number) => ({ t, measured: out.series.measured[i], predicted: out.series.predicted[i] }))} x="t" xLabel="Time, s" yLabel="rad" series={[{ key: "predicted", name: "model" }, { key: "measured", name: "measured", color: "var(--data-2)" }]} height={270} /></Panel>
          <Panel title="Measured minus model">
            <Lines data={out.series.t.map((t: number, i: number) => ({ t, residual: out.series.residual[i] * 1000 }))} x="t" xLabel="Time, s" yLabel="mrad" series={[{ key: "residual", name: "measured minus model" }]} height={190} />
            <div className="table-wrap" style={{ marginTop: 14 }}><table className="grid" style={{ maxWidth: 640 }}><thead><tr><th>Signal</th><th className="num">RMS</th><th className="num">Mean</th><th className="num">Largest</th></tr></thead><tbody>
              {Object.entries(r.comparison.signals as Record<string, AnyJson>).map(([k, v]) => <tr key={k}><td>{words(k)}</td><td className="num">{fmt(v.rmse * 1000)} mrad</td><td className="num">{fmt(v.mae * 1000)} mrad</td><td className="num">{fmt(v.max_abs * 1000)} mrad</td></tr>)}</tbody></table></div>
            <p className="note">To fit the model to the rig, save the recording and use Calibration, with a second session to check the fit.</p></Panel>
        </>)}
      </>)}
    </Screen>
  );
}

// ================================================================ challenge

interface DecisionRow { tolerance: string; kind: "scale" | "shift"; lower: number; upper: number }
const candidate = (id: string) => (id === "baseline" ? "Today's specification" : words(id));

export function ChallengeScreen() {
  const { modelId, go } = useApp();
  const model = useModel();
  const { joints, task, setTask } = useTask(model.data);
  const [tab, setTab] = useState<"setup" | "result">("setup");
  const [cons, setCons] = useState<{ name: string; metric: string; op: "<=" | ">="; limit: number }[]>([]);
  const [vars, setVars] = useState<DecisionRow[]>([]);
  const [costs, setCosts] = useState<Record<string, number>>({});
  const [costSource, setCostSource] = useState("");
  const [rel, setRel] = useState({ target: 0.9, confidence: 0.9 });
  const [search, setSearch] = useState({ samples: 60, verify_samples: 200, screen: 8, refine_generations: 2, seed: 0 });
  const [payload, setPayload] = useState<[number, number] | null>(null);
  const job = useArtifactJob("challenge");
  const comp = useAsync(job.artifactId ? () => adv.artifact(job.artifactId as string, "comparison") : null, [job.artifactId]);
  if (!modelId) return <NeedSelection what="model" />;
  const tols = (model.data?.spec.tolerances ?? []).filter((t) => ["uniform", "normal", "truncated_normal"].includes(t.distribution.type));
  const priced = vars.some((v) => v.kind === "scale" && Number.isFinite(costs[v.tolerance]));
  const problems = [!task && "No joint is driven.", cons.length === 0 && "Add at least one requirement.", vars.length === 0 && "Choose at least one tolerance that may change.",
    vars.some((v) => !(v.upper > v.lower) || (v.kind === "scale" && v.lower <= 0)) && "Every change needs a lower and a larger upper value; a width must stay above 0.",
    cons.some((c) => !Number.isFinite(c.limit)) && "Every requirement needs a limit."].filter(Boolean) as string[];
  const config = task && {
    name: `challenge on ${model.data?.name}`, search_fidelity: "L2", ...search, reliability: rel, cost_source: priced ? costSource || "user cost model" : null,
    costs: Object.fromEntries(vars.filter((v) => v.kind === "scale" && Number.isFinite(costs[v.tolerance])).map((v) => [v.tolerance, { coefficient: costs[v.tolerance] }])),
    variables: vars, experiment: { name: "challenge task", task, constraints: cons, operating: payload ? { payload_mass: { type: "uniform", low: payload[0], high: payload[1] } } : {} } };
  const run = () => { if (config) { void job.start(() => adv.challenge(modelId, config)); setTab("result"); } };
  const r = job.result;
  const metrics = task ? [...new Set(taskMetrics(task, joints).concat(["min_mesh_backlash_mm", "torque_utilisation_peak"]))] : [];
  const need = Math.ceil(Math.log(1 - rel.confidence) / Math.log(rel.target));
  const effort = search.samples * search.screen * (1 + search.refine_generations) + 2 * search.verify_samples;
  return (
    <Screen title={tab === "result" && r ? (r.chosen ? `${candidate(r.chosen)} meets the requirements, checked with ${r.verification.find((v: AnyJson) => v.candidate === r.chosen)?.samples} fresh assemblies` : "No specification in these ranges meets the requirements") : "The cheapest specification that still does the job"}
      about={tab === "result" && r ? <>Wanted: the cheapest one of which at least {pct(r.reliability.target, 0)} pass, with {pct(r.reliability.confidence, 0)} confidence. {r.search.candidates} specifications were tried on {whole(r.search.scenario_evaluations)} simulated assemblies.</> : "Say what the machine must achieve and which tolerances may change. The search looks for the cheapest combination that meets the requirements with the confidence you ask for, and proves it on fresh assemblies."}
      rightLabel="Summary" rightWidth={300} right={<>
        {tab === "setup" && <Panel title="This search"><dl className="kv"><dt>Task</dt><dd>{task ? TASK_LABEL[task.type] : "none"}</dd><dt>Requirements</dt><dd>{cons.length}</dd><dt>Tolerances that may change</dt><dd>{vars.length}</dd><dt>Must pass</dt><dd>{pct(rel.target, 0)}</dd><dt>Confidence</dt><dd>{pct(rel.confidence, 0)}</dd>
          <dt>Simulations, about</dt><dd>{Number.isFinite(effort) ? whole(effort) : "–"}</dd><dt>Cost data</dt><dd>{priced ? "yours" : "none"}</dd></dl></Panel>}
        {tab === "setup" && problems.length > 0 && <Panel title="Still open"><ul className="notes">{problems.map((p) => <li key={p}>{p}</li>)}</ul></Panel>}
        <EarlierRuns kind="challenge" modelId={modelId} current={job.artifactId} title="Earlier searches" onPick={(id) => { job.load(id); setTab("result"); }} /></>}
      rightFoot={tab === "setup" || job.busy ? <RunFoot a={{ job: job.job, busy: job.busy }} noun="candidates" text="Run optimisation" disabled={problems.length > 0} onRun={run} /> : <button className="btn" onClick={() => setTab("setup")}>Set up a new search</button>}>
      {(r || job.busy) && <Tabs tabs={[["setup", "Set up"], ["result", "Result"]]} value={tab} onChange={setTab} />}
      {tab === "result" ? (r ? <ChallengeResult r={r} comparison={comp.data} /> : <Coming title={job.busy ? "Searching" : "Not run yet"} kind="cost" sees="the cost of every specification that was tried against its pass rate">{job.busy ? "Every candidate is simulated. This takes a while." : "Fill in the task, what it has to achieve and which tolerances may change."}</Coming>) : (<>
        <Panel title="What the machine does">{task ? <div style={{ maxWidth: 640 }}><TaskEditor task={task} joints={joints} onChange={setTask} />
          <label className="check" style={{ marginTop: 12 }}><input type="checkbox" checked={!!payload} onChange={(e) => setPayload(e.target.checked ? [0, 0.5] : null)} /><span>The payload varies</span></label>
          {payload && <div className="form" style={{ marginTop: 8 }}><Field label="From (kg)"><Num value={payload[0]} min={0} onChange={(v) => setPayload([v, payload[1]])} /></Field><Field label="To (kg)"><Num value={payload[1]} min={0} onChange={(v) => setPayload([payload[0], v])} /></Field></div>}</div>
          : <Empty title="No joint is driven" action={<button className="btn" onClick={() => go("mechanics")}>Open the mechanical model</button>} />}</Panel>
        <Panel title="What it has to achieve">
          {cons.length > 0 && <div className="table-wrap" style={{ marginBottom: 12 }}><table className="grid" style={{ maxWidth: 640 }}><tbody>{cons.map((c, i) => <tr key={c.metric}><td className="mid">{label(c.metric)}</td><td className="mid" style={{ width: 90 }}>{c.op === "<=" ? "at most" : "at least"}</td>
            <td className="mid" style={{ width: 130 }}><MetricNum metric={c.metric} value={c.limit} onChange={(v) => setCons(cons.map((x, j) => (j === i ? { ...x, limit: v } : x)))} ariaLabel="Limit" /></td><td className="mid muted" style={{ width: 60 }}>{metricUnit(c.metric)[1]}</td>
            <td className="mid" style={{ width: 40 }}><button className="btn ghost small" onClick={() => setCons(cons.filter((_, j) => j !== i))} aria-label="Remove"><Trash2 /></button></td></tr>)}</tbody></table></div>}
          <select style={{ width: 280 }} value="" onChange={(e) => e.target.value && setCons([...cons, { name: e.target.value, metric: e.target.value, op: e.target.value.startsWith("min_") ? ">=" : "<=", limit: NaN }])} aria-label="Add requirement">
            <option value="">Add requirement…</option>{metrics.filter((m) => !cons.some((c) => c.metric === m)).map((m) => <option key={m} value={m}>{label(m)}</option>)}</select>
          <div className="form three" style={{ marginTop: 18, maxWidth: 640 }}><Field label="Assemblies that must pass (%)"><Num value={Number((100 * rel.target).toPrecision(6))} min={1} max={99.99} onChange={(v) => setRel({ ...rel, target: v / 100 })} /></Field>
            <Field label="With a confidence of (%)"><Num value={Number((100 * rel.confidence).toPrecision(6))} min={51} max={99.9} onChange={(v) => setRel({ ...rel, confidence: v / 100 })} /></Field></div>
          {Number.isFinite(need) && <p className="note">Judged by the exact lower bound (Clopper-Pearson): even without a single failure that takes at least {whole(need)} fresh assemblies.</p>}</Panel>
        <Panel title="What may change">
          <div className="grid2" style={{ maxWidth: 980 }}>
            <Picks items={tols.map((t) => t.id)} value={vars.map((v) => v.tolerance)} name="Tolerances that may change" onChange={(ids) => setVars(ids.map((id) => vars.find((v) => v.tolerance === id) ?? { tolerance: id, kind: "scale", lower: 0.5, upper: 1.5 }))} />
            <div>{vars.length === 0 ? <p className="muted">Choose the tolerances you could buy tighter or looser.</p> : <div className="table-wrap"><table className="grid"><thead><tr><th>Tolerance</th><th>Changes</th><th className="num">From</th><th className="num">To</th><th className="num">Cost</th></tr></thead><tbody>
              {vars.map((v, i) => { const u = (p: Partial<DecisionRow>) => setVars(vars.map((x, j) => (j === i ? { ...x, ...p } : x))); return <tr key={v.tolerance}><td className="mid">{nameOf(v.tolerance)}</td>
                <td className="mid" style={{ width: 96 }}><select value={v.kind} aria-label="Kind of change" onChange={(e) => u({ kind: e.target.value as "scale" | "shift", lower: e.target.value === "scale" ? 0.5 : 0, upper: e.target.value === "scale" ? 1.5 : 0 })}><option value="scale">width ×</option><option value="shift">centre +</option></select></td>
                <td className="mid" style={{ width: 82 }}><Num value={v.lower} onChange={(x) => u({ lower: x })} ariaLabel="From" /></td><td className="mid" style={{ width: 82 }}><Num value={v.upper} onChange={(x) => u({ upper: x })} ariaLabel="To" /></td>
                <td className="mid" style={{ width: 82 }}>{v.kind === "scale" && <Num value={costs[v.tolerance] ?? NaN} min={0} onChange={(x) => setCosts({ ...costs, [v.tolerance]: x })} ariaLabel="Cost coefficient" />}</td></tr>; })}</tbody></table></div>}
              {vars.length > 0 && <p className="note">Cost = your number divided by the width. {priced ? "" : "Without numbers all count the same: the result is a comparison, not a price, and no saving is claimed."}</p>}
              {priced && <Field label="Source of the cost data"><input className="input" value={costSource} onChange={(e) => setCostSource(e.target.value)} /></Field>}</div></div></Panel>
        <Panel title="Effort"><div className="form three" style={{ maxWidth: 760 }}>
          <Field label="Assemblies per candidate"><Num value={search.samples} min={10} step={1} onChange={(v) => setSearch({ ...search, samples: v })} /></Field>
          <Field label="Fresh assemblies to prove it"><Num value={search.verify_samples} min={20} step={1} onChange={(v) => setSearch({ ...search, verify_samples: v })} /></Field>
          <Field label="First candidates"><Num value={search.screen} min={2} step={1} onChange={(v) => setSearch({ ...search, screen: v })} /></Field>
          <Field label="Rounds of refinement"><Num value={search.refine_generations} min={0} step={1} onChange={(v) => setSearch({ ...search, refine_generations: v })} /></Field>
          <Field label="Seed"><Num value={search.seed} step={1} onChange={(v) => setSearch({ ...search, seed: v })} /></Field></div></Panel>
      </>)}
    </Screen>
  );
}

function ChallengeResult({ r, comparison }: { r: AnyJson; comparison: AnyJson | null }) {
  const [pick, setPick] = useState<string | null>(r.chosen);
  const sel = r.candidates.find((c: AnyJson) => c.id === pick) ?? r.candidates[0];
  const v = comparison?.verified;
  return (<>
    {(r.notes as string[]).filter((n) => r.chosen || !/^no candidate/i.test(n)).map((n, i) => <Alert key={i} kind="warn">{cap(n)}</Alert>)}
    {comparison?.available && <Panel title="Today and proposed">
      <div className="table-wrap"><table className="grid"><thead><tr><th><span className="sr-only">Details</span></th><th className="num">Today</th><th className="num">Proposed</th></tr></thead><tbody>
        <tr><td>Pass, of fresh assemblies</td><td className="num">{pct(v.original.pass_fraction)}</td><td className="num"><b>{pct(v.proposed.pass_fraction)}</b></td></tr>
        <tr><td>At least, with the confidence asked for</td><td className="num">{pct(v.original.lower_bound)}</td><td className="num">{pct(v.proposed.lower_bound)}</td></tr>
        <tr><td>{cap(r.cost_label)}</td><td className="num">{fmt(comparison.cost.original, 3)}</td><td className="num">{fmt(comparison.cost.proposed, 3)}</td></tr>
        {Object.keys(v.proposed.metrics).map((k) => <tr key={k}><td>{label(k)}, 95 % at or below</td><td className="num">{metricFmt(k, v.original.metrics[k]?.p95)}</td><td className="num">{metricFmt(k, v.proposed.metrics[k]?.p95)}</td></tr>)}
        {comparison.tolerances.map((t: AnyJson) => <tr key={t.tolerance}><td>{nameOf(t.tolerance)}</td><td className="num">{t.original_limits.map((x: number) => fmt(x, 6)).join(" to ")} {unitText(t.unit)}</td><td className="num">{t.proposed_limits.map((x: number) => fmt(x, 6)).join(" to ")} {unitText(t.unit)}</td></tr>)}</tbody></table></div>
      {comparison.cost.savings_claim && <p className="note">{cap(comparison.cost.savings_claim)}.</p>}</Panel>}
    <Panel title="Every candidate">
      <Points points={r.candidates.map((c: AnyJson) => ({ x: c.cost, y: 100 * c.lower_bound, ok: c.feasible, label: c.id, mark: r.pareto.includes(c.id) }))} picked={sel?.id} xLabel={cap(r.cost_label) as string} yLabel="At least so many pass, %" yLimit={100 * r.reliability.target} failBelow onPick={setPick} height={290} describe={(p) => <><b>{fmt(p.y, 3)} %</b> at least<br />cost {fmt(p.x)}<br />{candidate(p.label ?? "")}</>} />
      <p className="note">Diamonds: nothing else is both cheaper and better. Red marks do not meet the requirements.</p>
      <div className="table-wrap" tabIndex={0} role="group" aria-label="Candidates" style={{ maxHeight: 340, marginTop: 14 }}><table className="grid"><thead><tr><th>Candidate</th><th className="num">Cost</th><th className="num">Pass</th><th className="num">At least</th><th>Result</th></tr></thead><tbody>
        {[...r.candidates].sort((a: AnyJson, b: AnyJson) => a.cost - b.cost).map((c: AnyJson) => <tr key={c.id} className={`click ${sel?.id === c.id ? "selected" : ""}`} onClick={() => setPick(c.id)}>
          <td>{candidate(c.id)}{c.id === r.chosen && <> <Badge kind="ok">chosen</Badge></>}</td><td className="num">{fmt(c.cost)}</td><td className="num">{pct(c.pass_fraction)}</td><td className="num">{pct(c.lower_bound)}</td>
          <td>{c.feasible ? <Badge kind="ok">meets them</Badge> : c.physically_invalid ? <Badge kind="warn" title={c.physically_invalid.join("; ")}>cannot be built</Badge> : <Badge kind="bad">misses them</Badge>}</td></tr>)}</tbody></table></div></Panel>
    {sel && <Panel title={candidate(sel.id)}>
      {sel.physically_invalid && <Alert kind="warn">Not simulated: {sel.physically_invalid.join("; ")}.</Alert>}
      <div className="grid2"><table className="grid"><thead><tr><th>What changes</th><th className="num">By</th></tr></thead><tbody>{Object.entries(sel.decision as Record<string, number>).map(([k, x]) => <tr key={k}><td>{nameOf(k.replace(/:.*$/, ""))}{/shift/.test(k) ? ", centre" : ""}</td><td className="num">{fmt(x, 4)}</td></tr>)}</tbody></table>
        <table className="grid"><thead><tr><th>Requirement</th><th className="num">Meet it</th></tr></thead><tbody>{Object.entries(sel.constraint_pass_fraction as Record<string, number>).map(([k, x]) => <tr key={k}><td>{nameOf(k)}</td><td className="num">{pct(x)}</td></tr>)}
          {Object.entries(sel.metrics as Record<string, AnyJson>).map(([k, x]) => <tr key={k}><td className="muted">{label(k)}, 95 % at or below</td><td className="num muted">{metricFmt(k, x.p95)}</td></tr>)}</tbody></table></div>
      <p className="note">{sel.valid} assemblies, seed {sel.seed}.</p></Panel>}
  </>);
}

// ================================================================ trust panel

const STRENGTH = ["validated", "measured", "scan", "calibrated", "manufacturer", "specified", "estimated", "generated", "simulated", "assumed"];
const rank = (s: string) => { const i = STRENGTH.findIndex((k) => s.includes(k)); return i < 0 ? STRENGTH.length : i; };
const strong = (s: string) => rank(s) <= 5;
/** Solid where there is evidence, grey where there is some, and only hatched where a value is assumed. */
const fill = (s: string, i: number): string => (strong(s) ? "var(--data)" : s.includes("assumed") ? "repeating-linear-gradient(-45deg, transparent 0 4px, var(--muted) 4px 5px)" : `color-mix(in oklab, var(--text) ${Math.max(24, 66 - 16 * i)}%, var(--surface))`);

export function TrustScreen() {
  const { modelId } = useApp();
  const trust = useAsync(modelId ? () => adv.trust(modelId) : null, [modelId]);
  const [group, setGroup] = useState("all");
  const [status, setStatus] = useState<string | null>(null);
  if (!modelId) return <NeedSelection what="model" />;
  return (
    <Load state={trust} label="Collecting the evidence">{(t) => {
      const counts = Object.entries(t.counts as Record<string, number>).sort((a, b) => rank(a[0]) - rank(b[0])), total = counts.reduce((s, [, n]) => s + n, 0);
      const good = counts.filter(([k]) => strong(k)).reduce((s, [, n]) => s + n, 0), assumed = counts.filter(([k]) => k.includes("assumed")).reduce((s, [, n]) => s + n, 0);
      const groups = [...new Set((t.parameters as AnyJson[]).map((p) => p.group as string))];
      const rows = (t.parameters as AnyJson[]).filter((p) => (group === "all" || p.group === group) && (!status || p.status === status));
      return (
        <Screen title={good === 0 ? `Nothing here is measured or specified yet; ${assumed} of ${total} values are assumed` : `${good} of ${total} values ${good === 1 ? "is" : "are"} measured or specified`} about={cap(t.note)}>
          <div><div className="evidence" role="group" aria-label="Values by the evidence behind them">{counts.map(([k, n], i) => <button key={k} className={status === k ? "on" : ""} aria-pressed={status === k} title={`${words(k)}: ${n}`} onClick={() => setStatus(status === k ? null : k)}
            style={{ flexGrow: n, background: fill(k, i) }} />)}</div>
            <div className="keys" style={{ marginTop: 8 }}>{counts.map(([k, n], i) => <button key={k} className="linkish plain key" onClick={() => setStatus(status === k ? null : k)} aria-pressed={status === k}><i className="dot" style={{ borderRadius: 1, background: fill(k, i), ...(k.includes("assumed") ? { boxShadow: "inset 0 0 0 1px var(--muted)" } : {}) }} />{words(k)} <b>{n}</b></button>)}</div></div>
          <Panel title={status ? `${words(status)} values` : "Every value"} actions={groups.length > 1 && <Tabs tabs={[["all", "All"], ...groups.map((g) => [g, words(g)] as [string, string])]} value={group} onChange={setGroup} />}>
            {rows.length === 0 ? <Empty title="None" /> : <div className="table-wrap"><table className="grid"><thead><tr><th>Value of</th><th className="num">Value</th><th>Evidence</th><th>Source</th></tr></thead><tbody>
              {rows.map((p, i) => <tr key={i}><td title={p.parameter}>{nameOf(p.parameter)}</td><td className="num nowrap">{p.value == null ? "–" : `${fmt(p.value, 6)} ${unitText(p.unit)}`}</td><td className="nowrap">{words(p.status)}</td><td className="wrap muted">{cap(p.source)}</td></tr>)}</tbody></table></div>}</Panel>
        </Screen>); }}</Load>
  );
}

// ================================================================ benchmarks

export function BenchmarksScreen() {
  const list = useAsync(() => adv.benchmarks(), []);
  const job = useArtifactJob<AnyJson[]>("benchmarks", () => list.reload());
  const results: AnyJson[] | null = list.data?.latest ?? null;
  const [open, setOpen] = useState<string | null>(null);
  const names: AnyJson[] = list.data?.benchmarks ?? [];
  const rows: AnyJson[] = names.length ? names.map((b) => (results ?? []).find((r) => r.id === b.id) ?? { id: b.id, title: b.title }) : results ?? [];
  const ran = (results ?? []).filter((r) => r.status !== "NOT RUN"), good = ran.filter((r) => r.status === "PASS");
  return (
    <Screen title={!results ? "Reference problems" : good.length === ran.length ? ran.length < 2 ? "The reference problem that ran comes out right" : `All ${ran.length} reference problems that ran come out right` : `${ran.length - good.length} of ${ran.length} reference problems do not come out right`}
      about="Problems with a known answer, solved by this installation. They check the calculation. None of them is a measurement of a real machine."
      actions={<button className={`btn ${results ? "" : "primary"}`} disabled={job.busy} onClick={() => job.start(() => adv.runBenchmarks())}>{job.busy ? "Running…" : "Run all"}</button>}>
      {job.busy && <Spinner label="Solving the reference problems" />}
      {!results ? <Load state={list}>{(l) => <div className="table-wrap"><table className="grid"><thead><tr><th style={{ width: 40 }}><span className="sr-only">Details</span></th><th>Problem</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
        {l.benchmarks.map((b: AnyJson) => <tr key={b.id}><td className="muted">{b.id}</td><td>{b.title}</td><td className="num"><button className="btn ghost small" disabled={job.busy} onClick={() => void job.start(() => adv.runBenchmarks([b.id]))}>Run</button></td></tr>)}</tbody></table></div>}</Load> : (
        <div className="table-wrap"><table className="grid"><thead><tr><th style={{ width: 40 }}><span className="sr-only">Details</span></th><th>Problem</th><th>Result</th><th className="num">Checks</th><th className="num">Time</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
          {rows.map((r) => { const on = open === r.id; return [
            !r.checks ? <tr key={r.id}><td className="muted">{r.id}</td><td>{r.title}</td><td className="muted">Not run here</td><td /><td /><td className="num"><button className="btn ghost small" disabled={job.busy} onClick={() => void job.start(() => adv.runBenchmarks([r.id]))}>Run</button></td></tr> :
            <tr key={r.id} className={`click ${on ? "selected" : ""}`} tabIndex={0} aria-selected={on} onClick={() => setOpen(on ? null : r.id)} onKeyDown={(e) => { if (e.key === "Enter") setOpen(on ? null : r.id); }}>
              <td className="muted">{r.id}</td><td>{r.title}<small>{r.fidelity}</small></td><td><Badge kind={r.status === "PASS" ? "ok" : r.status === "NOT RUN" ? "warn" : "bad"}>{r.status === "PASS" ? "right" : r.status === "NOT RUN" ? "not run" : "wrong"}</Badge></td>
              <td className="num">{r.checks.filter((c: AnyJson) => c.passed).length} of {r.checks.length}</td><td className="num">{r.seconds} s</td>
              <td className="num"><button className="btn ghost small" disabled={job.busy} onClick={(e) => { e.stopPropagation(); void job.start(() => adv.runBenchmarks([r.id])); }}>Run again</button></td></tr>,
            on && <tr key={`${r.id}d`}><td /><td colSpan={5} style={{ paddingBottom: 22 }}><p style={{ maxWidth: 760 }}>{r.purpose}</p><p className="small muted" style={{ maxWidth: 760, margin: "4px 0 12px" }}>{r.formulation}</p>
              <table className="grid"><thead><tr><th>Quantity</th><th className="num">Known answer</th><th className="num">Calculated</th><th className="num">Error</th><th>Allowed</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
                {r.checks.map((c: AnyJson, i: number) => <tr key={i}><td className="wrap">{cap(c.quantity)}</td><td className="num">{c.expected == null ? "–" : fmt(c.expected, 6)}</td><td className={typeof c.actual === "number" ? "num" : "wrap small"}>{typeof c.actual === "number" ? fmt(c.actual, 6) : String(c.actual)}</td>
                  <td className="num">{c.error == null ? "–" : fmt(c.error, 3)}</td><td className="small muted">{c.criterion}</td><td><Badge kind={c.passed ? "ok" : "bad"}>{c.passed ? "right" : "wrong"}</Badge></td></tr>)}</tbody></table>
              {(r.notes ?? []).map((n: string, i: number) => <p key={i} className="note">{cap(n)}</p>)}</td></tr>]; })}</tbody></table></div>)}
    </Screen>
  );
}
