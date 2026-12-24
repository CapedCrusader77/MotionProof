import { useEffect, useRef, useState } from "react";
import { Download, Play, Save, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useModel } from "../hooks/useModel";
import { useAsync } from "../hooks/useAsync";
import { useTask } from "../hooks/useTask";
import { driveSlides, effectTargets, jointOf, outputRatio, shown, unitsOf } from "../lib/joints";
import { useApp } from "../stores/app";
import type { Drive, ModelDetail, SimResult, Task } from "../lib/types";
import type { Controller } from "../lib/types";
import { Alert, Badge, Empty, Field, Load, NeedSelection, Num, Panel, Spinner, Stat, Tabs, cap, fmt, metricFmt, metricLabel, pct } from "../components/ui";
import { Lines, traceRows } from "../components/charts";
import { TaskEditor } from "../components/TaskEditor";
import { MechanismBuilder, MechanismSummary, NoDynamics } from "./mechanism";

const FIDELITY: Record<string, string> = {
  F1_geometry_kinematics: "Fidelity 1 — geometry and kinematics: transforms, dimensional variation, clearance, interference.",
  F2_reduced_order_dynamics: "Fidelity 2 — reduced-order dynamics: rigid bodies, motor limits, effective gearbox with backlash, stiffness and friction. No tooth contact, no structural or thermal effects.",
};

/** Bode plot of a stepped-sine run: gain in dB and phase in degrees against log frequency. */
export function BodeCharts({ r, prev }: { r: SimResult; prev?: SimResult | null }) {
  const f = r.trace.frf_frequency ?? [];
  const same = !!prev?.trace.frf_frequency && prev.trace.frf_frequency.join() === f.join();
  const rows = f.map((x, i) => ({ f: x, gain: 20 * Math.log10(r.trace.frf_gain[i]), phase: (r.trace.frf_phase[i] * 180) / Math.PI, ref: -3,
    ...(same && prev ? { gain_prev: 20 * Math.log10(prev.trace.frf_gain[i]), phase_prev: (prev.trace.frf_phase[i] * 180) / Math.PI } : {}) }));
  const prevSeries = (key: string) => (same ? [{ key, name: "previous run", dashed: true, color: "var(--data-2)" }] : []);
  return (
    <div className="grid2" style={{ marginBottom: 12 }}>
      <div><div className="chart-title">Closed-loop gain, output / command (dB)</div>
        <Lines data={rows} x="f" xLabel="frequency Hz" logX dots series={[{ key: "gain", name: "gain" }, ...prevSeries("gain_prev"), { key: "ref", name: "−3 dB", dashed: true, color: "var(--faint)" }]} /></div>
      <div><div className="chart-title">Phase (deg; negative = output lags)</div>
        <Lines data={rows} x="f" xLabel="frequency Hz" logX dots series={[{ key: "phase", name: "phase" }, ...prevSeries("phase_prev")]} /></div>
    </div>);
}

export function TraceCharts({ r, prev }: { r: SimResult; prev?: SimResult | null }) {
  const names = Object.keys(r.joints ?? {});
  const [chosen, setChosen] = useState<string | null>(null);
  if (!r.trace.t || r.trace.t.length === 0) return <Empty title="No trace recorded" />;
  const joint = chosen && names.includes(chosen) ? chosen : r.focus ?? names[0] ?? "";
  const u = unitsOf(r.joints?.[joint] === "prismatic");
  const [pos, posUnit] = u.position, [small, smallUnit] = u.small;
  const DEG = 180 / Math.PI;
  // with several driven joints every one has its own columns ("q_out@elbow")
  const col = (key: string) => (names.length > 1 && r.trace[`${key}@${joint}`] ? `${key}@${joint}` : key);
  const load = r.trace[col("load_angle")];
  // overlay the previous run when it sampled the same time grid (same task)
  const same = !!prev?.valid && prev.trace.t?.length === r.trace.t.length && prev.trace.t[prev.trace.t.length - 1] === r.trace.t[r.trace.t.length - 1];
  const withPrev = (rows: Record<string, number>[], key: string, mult: number) =>
    same && prev ? rows.map((row, i) => ({ ...row, [`${key}_prev`]: (prev.trace[key]?.[i] ?? NaN) * mult })) : rows;
  const prevLine = (key: string) => (same ? [{ key: `${key}_prev`, name: "previous run", dashed: true, color: "var(--data-2)" }] : []);
  return (<>
    {r.trace.frf_frequency && r.trace.frf_frequency.length > 1 && <BodeCharts r={r} prev={prev} />}
    {names.length > 1 && <div className="row center wrap" style={{ marginBottom: 8, gap: 6 }}><span className="small muted">Joint shown</span>
      <Tabs tabs={names.map((n) => [n, n])} value={joint} onChange={setChosen} /></div>}
    <div className="grid2">
      <div><div className="chart-title">{posUnit === "°" ? "Joint angle (deg)" : "Joint position (mm)"}</div>
        <Lines data={withPrev(traceRows(r.trace, { [col("q_cmd")]: pos, [col("q_motor")]: pos, [col("q_out")]: pos }), col("q_out"), pos)} x="t" xLabel="time s"
          series={[{ key: col("q_cmd"), name: "command", dashed: true, color: "var(--faint)" }, { key: col("q_motor"), name: posUnit === "°" ? "motor (÷ ratio)" : "motor (× travel per turn)" }, { key: col("q_out"), name: "output", color: "var(--bad)" }, ...prevLine(col("q_out"))]} /></div>
      <div><div className="chart-title">Output tracking error ({smallUnit})</div>
        <Lines data={withPrev(traceRows(r.trace, { [col("tracking_error")]: small }), col("tracking_error"), small)} x="t" xLabel="time s" series={[{ key: col("tracking_error"), name: "command − output" }, ...prevLine(col("tracking_error"))]} /></div>
      <div><div className="chart-title">Motor torque vs. available (N·m at the shaft)</div>
        <Lines data={traceRows(r.trace, { [col("tau_motor")]: 1, [col("tau_available")]: 1 })} x="t" xLabel="time s"
          series={[{ key: col("tau_motor"), name: "demand" }, { key: col("tau_available"), name: "available", dashed: true, color: "var(--bad)" }]} /></div>
      <div><div className="chart-title">End-effector position error (mm)</div>
        <Lines data={traceRows(r.trace, { ee_error: 1e3 })} x="t" xLabel="time s" series={[{ key: "ee_error", name: "|actual − nominal|" }]} /></div>
      {load && load.length > 0 && (
        <div><div className="chart-title">Stepper load angle (electrical deg; ±90° is pull-out)</div>
          <Lines data={traceRows(r.trace, { [col("load_angle")]: DEG })} x="t" xLabel="time s" series={[{ key: col("load_angle"), name: "field − rotor" }]} /></div>)}
    </div></>
  );
}

/** Save a run's time series (every trace column sampled on its time grid) as CSV. */
function downloadTrace(r: SimResult, name: string) {
  const t = r.trace.t ?? [];
  const cols = Object.keys(r.trace).filter((k) => r.trace[k].length === t.length);
  const lines = [cols.join(","), ...t.map((_, i) => cols.map((k) => r.trace[k][i]).join(","))];
  const frf = r.trace.frf_frequency;
  if (frf && frf.length) lines.push("", "frf_frequency,frf_gain,frf_phase", ...frf.map((f, i) => `${f},${r.trace.frf_gain[i]},${r.trace.frf_phase[i]}`));
  const url = URL.createObjectURL(new Blob([lines.join("\n") + "\n"], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: `${name}.csv` });
  document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
}

/** One-line description of a drive, used to label runs. */
export function describeDrive(d: Drive): string {
  const c = d.controller;
  const parts = [c.kind === "stepper" ? "stepper" : c.feedback === "output" ? "servo, output encoder" : "servo, motor encoder",
    d.gearbox.travel_per_rev ? `${fmt(d.gearbox.travel_per_rev * 1e3)} mm/turn` : `${fmt(d.gearbox.ratio)}:1`, d.static_friction != null && d.static_friction > d.friction ? "breakaway friction" : null,
    d.limits ? "end stops" : null];
  return parts.filter(Boolean).join(", ");
}

/** A number input that may be left empty (``null`` = not given). */
function OptNum({ label, hint, value, onChange }: { label: string; hint?: string; value: number | null | undefined; onChange: (v: number | null) => void }) {
  return (
    <Field label={label} hint={hint}>
      <input className="input num" type="number" min={0} step="any" value={value ?? ""} placeholder="not given"
        onChange={(e) => onChange(e.target.value !== "" && Number(e.target.value) > 0 ? Number(e.target.value) : null)} /></Field>);
}

/** The drive train as a chain of blocks, with what each block contributes to lost motion. */
export function DriveChain({ drive }: { drive: Drive }) {
  const c = drive.controller;
  const stepper = c.kind === "stepper";
  const out = c.feedback === "output" && !stepper;
  const fs = drive.static_friction ?? drive.friction;
  const u = unitsOf(driveSlides(drive));
  const travel = drive.gearbox.travel_per_rev;
  const blocks: { title: string; lines: string[]; tone?: string }[] = [
    { title: stepper ? "Stepper (open loop)" : out ? "Servo, dual loop" : "Servo, motor encoder",
      lines: stepper ? [`pull-out ${fmt(drive.motor.peak_torque * outputRatio(drive))} ${u.load} at output`,
          `${c.pole_pairs ?? 50} pole pairs${c.microsteps ? `, ${c.microsteps} microsteps` : ""}`]
        : [`bandwidth ${fmt(c.bandwidth)} rad/s`, c.encoder_counts ? `${c.encoder_counts} counts/${out && travel ? "m" : "rev"}` : "ideal sensor"], tone: stepper ? "warn" : "info" },
    { title: "Motor", lines: [`peak ${fmt(drive.motor.peak_torque)} N·m`, `rotor ${fmt(drive.motor.rotor_inertia)} kg·m²`,
      ...(drive.motor.torque_constant && drive.motor.winding_resistance ? [`kt ${fmt(drive.motor.torque_constant)} N·m/A, R ${fmt(drive.motor.winding_resistance)} Ω${drive.motor.supply_voltage ? `, ${fmt(drive.motor.supply_voltage)} V` : ""}`] : [])] },
    { title: travel ? `Screw or belt, ${fmt(travel * 1e3)} mm per turn` : `Gearbox ${fmt(drive.gearbox.ratio)}:1`, lines: [...(travel && drive.gearbox.ratio !== 1 ? [`behind a ${fmt(drive.gearbox.ratio)}:1 gearbox`] : []),
      `η ${fmt(drive.gearbox.efficiency)}`, travel ? `k ${fmt(drive.gearbox.stiffness * 1e-6)} N/µm` : `k ${fmt(drive.gearbox.stiffness)} N·m/rad`, `+${fmt(drive.gearbox.backlash * u.small[0])} ${u.small[1]} backlash`] },
    { title: travel ? "Carriage" : "Output", lines: [fs > drive.friction ? `friction ${fmt(drive.friction)} → breakaway ${fmt(fs)} ${u.load}` : `friction ${fmt(drive.friction)} ${u.load}`,
      ...(drive.bearing_friction_arm ? [travel ? `+ guide ${fmt(drive.bearing_friction_arm)} × load across it` : `+ bearing ${fmt(drive.bearing_friction_arm * 1e3)} mm × radial load`] : []),
      drive.limits ? `stops ${fmt(drive.limits[0] * u.position[0])}${u.position[1]} … ${fmt(drive.limits[1] * u.position[0])}${u.position[1]}` : "no end stops"], tone: out ? "ok" : undefined },
  ];
  return (
    <div className="chain" role="figure" aria-label="Drive-train chain">
      {blocks.map((b, i) => (
        <div key={b.title} className="chain-step">
          <div className={`chain-block ${b.tone ?? ""}`}><b>{b.title}</b>{b.lines.map((l) => <span key={l}>{l}</span>)}</div>
          {i < blocks.length - 1 && <span className="chain-arrow" aria-hidden>→</span>}
        </div>))}
      {out && <div className="chain-loop small muted">Output encoder: the outer loop trims the motor set point, so backlash and windup are corrected at rest.</div>}
    </div>
  );
}

type Spec = ModelDetail["spec"];
/** Saves a change worked out from the model as the server has it: the screen may lag behind. */
type Change = (body: (now: Spec) => Record<string, unknown>, done: string) => Promise<void>;
const without = (o: Record<string, unknown>, ...gone: string[]) => Object.fromEntries(Object.entries(o).filter(([k]) => !gone.includes(k)));

/** Every joint of the model: driven, held in place, or free; and the point whose error is reported. */
function JointsPanel({ md, active, onPick, onAdd, onChange, busy }: { md: ModelDetail; active: string | null; onPick: (j: string) => void; onAdd: (joints: string[]) => void;
  onChange: Change; busy: boolean }) {
  const { drives, held_joints: held, end_effector: ee } = md.spec;
  const [tip, setTip] = useState(ee ?? null);
  useEffect(() => { setTip(ee ?? null); }, [md.fingerprint]); // eslint-disable-line react-hooks/exhaustive-deps
  const bodies = [...new Set(md.components.map((c) => c.body))].filter((b) => b !== "world");
  const used = (j: string) => [...md.spec.effects, ...md.spec.gear_stages, ...md.spec.radial_supports].some((e) => e.joint === j);
  const moved = JSON.stringify(tip) !== JSON.stringify(ee ?? null);
  // the others follow a driven one: a mimic joint, the passive joints of a linkage
  const free = md.free_joints;
  const rest = (j: string) => { const r = jointOf(md, j).range; return Math.min(Math.max(0, r?.[0] ?? 0), r?.[1] ?? 0); };
  return (
    <Panel title="Joints and the reported point" flush actions={free.length > 1 && <>
      <button className="btn small" disabled={busy} onClick={() => onAdd(free)}>Drive all {free.length} free joints</button>
      <button className="btn ghost small" disabled={busy} onClick={() => void onChange((now) => ({ held_joints: { ...now.held_joints, ...Object.fromEntries(free.map((j) => [j, rest(j)])) } }), `${free.length} joints are held in place`)}>Hold them</button></>}>
      <div className="table-wrap"><table className="grid"><thead><tr><th>Joint</th><th>Motion</th><th>Travel</th><th>State</th><th /></tr></thead><tbody>
        {md.joints.map((j) => { const q = jointOf(md, j); const [k, u] = unitsOf(q.slides).position; return (
          <tr key={j} className={j === active ? "selected" : ""}><td>{j}</td><td className="muted">{q.slides ? "slides" : "turns"}</td>
            <td className="mono">{q.range ? `${fmt(q.range[0] * k)} … ${fmt(q.range[1] * k)} ${u}` : "–"}</td>
            <td>{j in drives ? <Badge kind="ok">driven</Badge> : j in held ? <span className="row center" style={{ gap: 6 }}><Badge kind="info">held at</Badge>
              <span style={{ width: 90 }}><input className="input num" type="number" step="any" key={held[j]} aria-label={`${j} held at`} defaultValue={shown(held[j], k)}
                onBlur={(e) => { const v = Number(e.target.value) / k; if (e.target.value !== "" && Math.abs(v - held[j]) > 1e-12) void onChange((now) => ({ held_joints: { ...now.held_joints, [j]: v } }), `${j} is held at ${e.target.value}${u === "°" ? "" : " "}${u}`); }} /></span>{u}</span>
              : free.includes(j) ? <Badge kind="warn" title="Nothing drives or holds this joint: it swings or slides freely in every simulation">free</Badge>
                : <Badge title="The model file ties this joint to others: it moves with them, and their drives carry it">follows</Badge>}</td>
            <td><div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
              {j in drives ? <>
                {j !== active && <button className="btn small" onClick={() => onPick(j)}>Show drive</button>}
                <button className="btn ghost small" disabled={busy || used(j)} title={used(j) ? "Tolerances or gear stages act on this drive" : undefined} aria-label={`Remove the drive of ${j}`} onClick={() => void onChange((now) => ({ drives: without(now.drives, j) }), `Drive of ${j} removed`)}><Trash2 /></button></>
                : (j in held || free.includes(j)) && <><button className="btn small" disabled={busy} onClick={() => onAdd([j])}>Add drive to {j}</button>
                  {j in held ? <button className="btn ghost small" disabled={busy} onClick={() => void onChange((now) => ({ held_joints: without(now.held_joints, j) }), `${j} is free`)}>Release {j}</button>
                    : <button className="btn ghost small" disabled={busy} onClick={() => void onChange((now) => ({ held_joints: { ...now.held_joints, [j]: rest(j) } }), `${j} is held in place`)}>Hold {j}</button>}</>}
            </div></td></tr>); })}
      </tbody></table></div>
      {bodies.length > 0 && <div className="row center wrap" style={{ gap: 10, padding: "10px 12px" }}>
        <Field label="Position errors are reported for a point on"><select value={tip?.body ?? ""} onChange={(e) => setTip({ body: e.target.value, offset: tip?.offset ?? [0, 0, 0] })}>
          {!tip && <option value="">not chosen</option>}{bodies.map((b) => <option key={b} value={b}>{md.components.find((c) => c.body === b && c.name !== c.id && c.name === b)?.name ?? b}</option>)}</select></Field>
        {tip && ["X", "Y", "Z"].map((a, i) => <Field key={a} label={`${a} (mm)`}><div style={{ width: 96 }}><Num ariaLabel={`Reported point ${a}`} value={shown(tip.offset[i], 1e3)} onChange={(v) => setTip({ ...tip, offset: tip.offset.map((o, n) => (n === i ? v / 1e3 : o)) })} /></div></Field>)}
        <button className="btn small" style={{ alignSelf: "flex-end" }} disabled={busy || !moved || !tip || !tip.offset.every(Number.isFinite)} onClick={() => tip && void onChange(() => ({ end_effector: tip }), "Reported point saved")}>Set point</button>
        <span className="small muted">{md.spec.mechanism ? "Assembly coordinates." : `In the frame of ${tip?.body ?? "that body"}.`} Every position error refers to this point.</span>
      </div>}
    </Panel>);
}

export function MechanicsScreen() {
  const { modelId, go, notify } = useApp();
  const model = useModel();
  const [joint, setJoint] = useState<string | null>(null);
  const [drive, setDrive] = useState<Drive | null>(null);
  const { joints, task, setTask } = useTask(model.data);
  const [result, setResult] = useState<SimResult | null>(null);
  // readiness of the saved drives: settings the simulation ignores or clamps are named there
  const readiness = useAsync(modelId ? () => api.validateModel(modelId) : null, [modelId, model.data?.fingerprint]);
  const [runLabel, setRunLabel] = useState("");
  const lastType = useRef<string>("");
  const [previous, setPrevious] = useState<{ result: SimResult; label: string; type: string } | null>(null);
  const [running, setRunning] = useState(false);
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const [rebuilding, setRebuilding] = useState(false);
  useEffect(() => { setRebuilding(false); }, [modelId]);
  const spec = model.data?.spec;
  const driven = Object.keys(spec?.drives ?? {});
  const active = joint ?? driven[0] ?? null;
  const shownFrom = useRef("");
  useEffect(() => {
    const saved = spec && active ? spec.drives[active] : undefined;
    // the model is read again after every change; edits of this drive that are not saved yet stay
    const from = `${modelId} ${active} ${JSON.stringify(saved)}`;
    if (from === shownFrom.current) return;
    shownFrom.current = from;
    setDrive(saved ? structuredClone(saved) : null);
  }, [spec, active, modelId]);
  if (!modelId) return <NeedSelection what="model" action={<button className="btn primary" onClick={() => go("projects")}>Open projects</button>} />;

  const change = async (body: (now: Spec) => Record<string, unknown> | Promise<Record<string, unknown>>, done: string, { kind = "ok" as "ok" | "info", keep = false } = {}) => {
    if (saving.current) return;
    saving.current = true; setBusy(true);
    try {
      const now = await api.model(modelId);
      await api.configureMechanics({ model_id: modelId, ...await body(now.spec) });
      notify(kind, done); if (!keep) setResult(null); model.reload(); readiness.reload();
    } catch (e) { notify("error", (e as Error).message); } finally { saving.current = false; setBusy(false); }
  };
  const save = async () => {
    if (active && drive) await change((now) => ({ drives: { ...now.drives, [active]: drive } }), "Drive-train parameters saved", { keep: true });
  };
  const addDrives = async (names: string[]) => {
    // invented values, marked as assumed, sized for the joint so that a first run says something
    await change(async (now) => {
      const body: Record<string, unknown> = { drives: { ...now.drives, ...await api.suggestDrives(modelId, names) }, held_joints: without(now.held_joints, ...names) };
      // the end of the chain, not its first link, whose error would hide everything after it
      const moving = (model.data?.components ?? []).filter((c) => c.body !== "world");
      const last = moving[moving.length - 1]?.body;
      if (!now.end_effector && last) body.end_effector = { body: last, offset: [0, 0, 0] };
      return body;
    }, `${names.length === 1 ? `Drive added to ${names[0]}` : `${names.length} drives added`}: placeholder values sized for the joint${names.length > 1 ? "s" : ""}, marked as assumed`, { kind: "info" });
    setJoint(names[0]);
  };
  const run = async () => {
    if (!task) return;
    setRunning(true);
    // run the parameters on screen, saved or not; nothing is saved by running
    const drives = spec && active && drive ? { ...spec.drives, [active]: drive } : undefined;
    const label = drive ? `${describeDrive(drive)}${dirty ? " (unsaved)" : ""}` : "";
    try {
      const r = await api.runTask(modelId, task, {}, drives);
      setPrevious(result && result.valid ? { result, label: runLabel, type: lastType.current } : null);
      setResult(r); setRunLabel(label); lastType.current = task.type;
    } catch (e) { notify("error", (e as Error).message); } finally { setRunning(false); }
  };
  const g = (p: Partial<Drive["gearbox"]>) => drive && setDrive({ ...drive, gearbox: { ...drive.gearbox, ...p } });
  const m = (p: Partial<Drive["motor"]>) => drive && setDrive({ ...drive, motor: { ...drive.motor, ...p } });
  const prev = previous && task && previous.type === task.type ? previous : null;
  const dirty = !!(drive && spec && active && spec.drives[active] && JSON.stringify(drive) !== JSON.stringify(spec.drives[active]));
  const c = (p: Partial<Controller>) => drive && setDrive({ ...drive, controller: { ...drive.controller, ...p } });
  const slides = driveSlides(drive);
  const u = unitsOf(slides);
  const [pos, posUnit] = u.position;

  return (
    <div className="page">
      <Load state={model}>{(md) => {
        const stages = md.spec.gear_stages.filter((s) => s.joint === active).sort((a, b) => a.order - b.order);
        return (<>
          <div className="page-head"><h1>Mechanical model</h1><span className="sub">{md.name}</span><Badge kind="info">{md.spec.fidelity.replace(/_/g, " ")}</Badge><span className="spacer" />
            {driven.length > 1 && <select style={{ width: 160 }} value={active ?? ""} onChange={(e) => setJoint(e.target.value)} aria-label="Driven joint">{driven.map((j) => <option key={j}>{j}</option>)}</select>}
            {dirty && <Badge kind="warn" title="Task runs try these edits without saving them; save to keep them and use them in experiments">unsaved changes</Badge>}
            <button className="btn primary" disabled={!drive || busy} onClick={save}><Save />Save parameters</button></div>
          <Alert kind="info">{FIDELITY[md.spec.fidelity] ?? md.spec.fidelity}</Alert>
          {rebuilding ? <MechanismBuilder key={md.fingerprint} model={md} onBuilt={() => { setRebuilding(false); setResult(null); model.reload(); }} onCancel={() => setRebuilding(false)} />
            : <MechanismSummary model={md} onEdit={() => setRebuilding(true)} />}
          {md.has_dynamics && <JointsPanel md={md} active={active} onPick={setJoint} onAdd={(j) => void addDrives(j)} onChange={change} busy={busy} />}
          {(readiness.data?.checks ?? []).filter((k) => k.area === "dynamics" && k.status !== "ok" && md.has_dynamics && drive).map((k) => (
            <Alert key={k.message} kind={k.status === "error" ? "bad" : k.status === "warning" ? "warn" : "info"}>{cap(k.message) as string}.</Alert>))}
          {!md.has_dynamics ? <NoDynamics key={md.id} model={md} onBuilt={model.reload} />
            : !drive ? <Panel><Empty title="No driven joint">Add a drive to a joint above. New drives start with placeholder values marked as assumed.</Empty></Panel> : (
              <div className="grid3">
                <Panel title={`Motor — ${active}`} foot={<>Source: {drive.motor.source} <Badge kind={drive.motor.confidence === "assumed" ? "warn" : "ok"}>{drive.motor.confidence}</Badge></>}>
                  <div className="form">
                    <Field label="Model" wide><input className="input" value={drive.motor.model ?? ""} onChange={(e) => m({ model: e.target.value || null })} /></Field>
                    <Field label="Continuous torque (N·m)"><Num value={drive.motor.continuous_torque} min={1e-6} onChange={(v) => m({ continuous_torque: v })} /></Field>
                    <Field label="Peak torque (N·m)"><Num value={drive.motor.peak_torque} min={1e-6} onChange={(v) => m({ peak_torque: v })} /></Field>
                    <Field label="Maximum speed (rad/s)"><Num value={drive.motor.max_speed} min={1e-6} onChange={(v) => m({ max_speed: v })} /></Field>
                    <Field label="Rotor inertia (kg·m²)"><Num value={drive.motor.rotor_inertia} min={1e-12} onChange={(v) => m({ rotor_inertia: v })} /></Field>
                    <Field label="Friction torque (N·m)"><Num value={drive.motor.friction_torque} min={0} onChange={(v) => m({ friction_torque: v })} /></Field>
                    <Field label="Data confidence"><select value={drive.motor.confidence} onChange={(e) => m({ confidence: e.target.value })}>{["specified", "measured", "estimated", "assumed"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                    <Field label="Torque–speed curve" wide hint="speed rad/s : torque N·m pairs, comma-separated. Empty = peak torque up to maximum speed.">
                      <input className="input mono" key={active} defaultValue={drive.motor.torque_speed.map((p) => `${p[0]}:${p[1]}`).join(", ")}
                        onBlur={(e) => m({ torque_speed: e.target.value.split(",").map((s) => s.trim().split(":").map(Number)).filter((p) => p.length === 2 && p.every(Number.isFinite)) as [number, number][] })} /></Field>
                    <details className="wide fold" open={[drive.motor.torque_constant, drive.motor.winding_resistance, drive.motor.supply_voltage, drive.motor.winding_inductance, drive.motor.thermal_resistance].some((v) => v != null)}>
                      <summary>Electrical and thermal (optional)</summary>
                      <div className="form">
                      <OptNum label="Torque constant (N·m/A)" hint="Optional electrical model" value={drive.motor.torque_constant} onChange={(v) => m({ torque_constant: v })} />
                      <OptNum label="Winding resistance (Ω)" value={drive.motor.winding_resistance} onChange={(v) => m({ winding_resistance: v })} />
                      <OptNum label="Supply voltage (V)" hint="With kt and R: back-EMF limit kt(V − kt·ω)/R" value={drive.motor.supply_voltage} onChange={(v) => m({ supply_voltage: v })} />
                      <OptNum label="Winding inductance (H)" hint="Stepper: with R, torque falls as 1/√(1 + (p·ω·L/R)²)" value={drive.motor.winding_inductance} onChange={(v) => m({ winding_inductance: v })} />
                      <OptNum label="Thermal resistance (K/W)" hint="Winding to ambient: steady temperature rise if the task repeats" value={drive.motor.thermal_resistance} onChange={(v) => m({ thermal_resistance: v })} />
                      {drive.motor.torque_constant && drive.motor.winding_resistance ? (
                        <Field label="Stall current, no-load speed" hint="Peak torque / kt; V / kt">
                          <input className="input num" readOnly value={`${fmt(drive.motor.peak_torque / drive.motor.torque_constant)} A${drive.motor.supply_voltage ? `, ${fmt(drive.motor.supply_voltage / drive.motor.torque_constant)} rad/s` : ""}`} /></Field>) : null}
                      </div>
                    </details>
                    <Field label="Source" wide><input className="input" value={drive.motor.source} onChange={(e) => m({ source: e.target.value })} /></Field>
                  </div>
                </Panel>
                <Panel title={slides ? "Screw or belt" : "Gearbox"} foot={<>Source: {drive.gearbox.source} <Badge kind={drive.gearbox.confidence === "assumed" ? "warn" : "ok"}>{drive.gearbox.confidence}</Badge></>}>
                  <div className="form">
                    {slides && <Field label="Travel per turn (mm)" hint="The lead of a screw; for a belt, its pitch times the pulley's teeth"><Num value={shown(drive.gearbox.travel_per_rev ?? NaN, 1e3)} min={1e-3} onChange={(v) => g({ travel_per_rev: v / 1e3 })} /></Field>}
                    <Field label="Ratio" hint={slides ? "Motor turns per turn of the screw or pulley; 1 = direct" : undefined}><Num value={drive.gearbox.ratio} min={1e-6} onChange={(v) => g({ ratio: v })} /></Field>
                    <Field label="Efficiency (0–1)"><Num value={drive.gearbox.efficiency} min={0.01} max={1} onChange={(v) => g({ efficiency: v })} /></Field>
                    {slides ? <>
                      <Field label="Backlash (µm)" hint="Axial play of the nut, or lost motion of the belt"><Num value={shown(drive.gearbox.backlash, 1e6)} min={0} onChange={(v) => g({ backlash: v / 1e6 })} /></Field>
                      <Field label="Axial stiffness (N/µm)" hint="Screw, nut and support bearings in series"><Num value={shown(drive.gearbox.stiffness, 1e-6)} min={1e-9} onChange={(v) => g({ stiffness: v * 1e6 })} /></Field></> : <>
                    <Field label="Additional backlash (rad)" hint="Added to the backlash derived from the gear stages"><Num value={drive.gearbox.backlash} min={0} onChange={(v) => g({ backlash: v })} /></Field>
                    <Field label="Torsional stiffness (N·m/rad)"><Num value={drive.gearbox.stiffness} min={1e-6} onChange={(v) => g({ stiffness: v })} /></Field></>}
                    {slides && <OptNum label="Thermal expansion (µm/m per K)" hint="Of the screw or belt against the machine; steel 11.7. Used when an experiment varies the temperature" value={drive.gearbox.thermal_expansion == null ? null : shown(drive.gearbox.thermal_expansion, 1e6)} onChange={(v) => g({ thermal_expansion: v === null ? null : v / 1e6 })} />}
                    <Field label="Damping ratio"><Num value={drive.gearbox.damping_ratio} min={0} onChange={(v) => g({ damping_ratio: v })} /></Field>
                    <Field label="Data confidence"><select value={drive.gearbox.confidence} onChange={(e) => g({ confidence: e.target.value })}>{["specified", "measured", "estimated", "assumed"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                    <Field label={slides ? "Guide friction (N)" : "Output Coulomb friction (N·m)"}><Num value={drive.friction} min={0} onChange={(v) => setDrive({ ...drive, friction: v })} /></Field>
                    <Field label={`${slides ? "Guide" : "Output"} viscous damping (${u.damping})`}><Num value={drive.damping} min={0} onChange={(v) => setDrive({ ...drive, damping: v })} /></Field>
                    <Field label="Source" wide><input className="input" value={drive.gearbox.source} onChange={(e) => g({ source: e.target.value })} /></Field>
                  </div>
                </Panel>
                <Panel title="Mechanism overview" flush>
                  <div className="tree-group">Gear stages</div>
                  {stages.length === 0 ? <div className="list-item dim"><span className="name">No gear geometry mapped: backlash comes from the gearbox value and direct effects only.</span></div> : (
                    <table className="grid"><thead><tr><th>Stage</th><th className="num">Sun/Planet/Ring</th><th className="num">Ratio</th><th className="num">Module</th></tr></thead><tbody>
                      {stages.map((s) => <tr key={s.id}><td>{s.id}</td><td className="num">{s.sun_teeth}/{s.planet_teeth}/{s.ring_teeth}</td><td className="num">{fmt(1 + s.ring_teeth / s.sun_teeth)}</td><td className="num">{s.module} mm</td></tr>)}
                      <tr><td><b>Total</b></td><td /><td className="num"><b>{fmt(stages.reduce((a, s) => a * (1 + s.ring_teeth / s.sun_teeth), 1))}</b></td><td /></tr>
                    </tbody></table>)}
                  <div className="tree-group">What the tolerances act on</div>
                  <table className="grid"><tbody>
                    {md.spec.effects.filter((e) => e.joint === active).map((e, i) => <tr key={i}><td>{e.tolerance}</td><td className="muted">→ {(effectTargets(slides).find((t) => t.key === e.target)?.label ?? e.target.replace(/_/g, " ")).toLowerCase()}</td><td>{e.mode}</td></tr>)}
                    {md.spec.joint_axes.filter((a) => a.joint === active).map((a) => <tr key={a.joint}><td>{[...a.seats, ...a.journals].join(", ")}</td><td className="muted">→ joint axis</td><td>real features</td></tr>)}
                    {md.spec.radial_supports.filter((r) => r.joint === active).map((r, i) => <tr key={`r${i}`}><td>bearing fits and clearance</td><td className="muted">→ radial play, tilt</td><td>span {fmt(r.bearing_span * 1000)} mm</td></tr>)}
                  </tbody></table>
                  <div className="tree-group">Held joints (ideal servo)</div>
                  {Object.keys(md.spec.held_joints).length === 0 ? <div className="list-item dim"><span className="name">none</span></div>
                    : Object.entries(md.spec.held_joints).map(([j, v]) => <div key={j} className="list-item"><span className="name">{j}</span><span className="mono">{fmt(v * unitsOf(jointOf(md, j).slides).position[0])}{jointOf(md, j).slides ? " " : ""}{unitsOf(jointOf(md, j).slides).position[1]}</span></div>)}
                  <div className="tree-group">Assumptions</div>
                  <ul className="small muted" style={{ margin: "0 0 8px", paddingLeft: 26 }}>{md.spec.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
                </Panel>
              </div>)}
          {drive && md.has_dynamics && (
            <Panel title="Control, friction and end stops" actions={<Badge kind="info">optional physics</Badge>}>
              <DriveChain drive={drive} />
              <div className="form three" style={{ marginTop: 12 }}>
                <Field label="Drive type" hint="Stepper: open loop, can lose steps under overload">
                  <select value={drive.controller.kind ?? "servo"} onChange={(e) => c({ kind: e.target.value as Controller["kind"] })}>
                    <option value="servo">Servo (closed loop)</option><option value="stepper">Stepper (open loop)</option></select></Field>
                {(drive.controller.kind ?? "servo") === "servo" ? (<>
                  <Field label="Position sensor" hint="On the output, the loop closes around backlash">
                    <select value={drive.controller.feedback ?? "motor"} onChange={(e) => c({ feedback: e.target.value as Controller["feedback"] })}>
                      <option value="motor">Motor encoder</option><option value="output">{slides ? "Motor encoder + linear scale (dual loop)" : "Motor + output encoder (dual loop)"}</option></select></Field>
                  <Field label="Loop bandwidth (rad/s)"><Num value={drive.controller.bandwidth} min={1e-3} onChange={(v) => c({ bandwidth: v })} /></Field>
                  <Field label={slides && drive.controller.feedback === "output" ? "Linear scale counts per metre" : "Encoder counts per revolution"} hint={slides && drive.controller.feedback === "output" ? "1 000 000 = a 1 µm scale. Empty = ideal" : "Of the sensed shaft. Empty = ideal sensor"}>
                    <input className="input num" type="number" min={1} step={1} value={drive.controller.encoder_counts ?? ""}
                      onChange={(e) => c({ encoder_counts: e.target.value ? Math.max(1, Math.round(Number(e.target.value))) : null })} /></Field>
                  {drive.controller.feedback === "output" && (
                    <Field label="Output loop bandwidth (rad/s)" hint="Empty = loop bandwidth / 5">
                      <input className="input num" type="number" min={0} step="any" value={drive.controller.outer_bandwidth ?? ""}
                        onChange={(e) => c({ outer_bandwidth: e.target.value && Number(e.target.value) > 0 ? Number(e.target.value) : null })} /></Field>)}
                </>) : (<>
                  <Field label="Pole pairs" hint="50 for a 1.8° hybrid stepper, 100 for 0.9°"><Num value={drive.controller.pole_pairs ?? 50} min={1} step={1} onChange={(v) => c({ pole_pairs: Math.max(1, Math.round(v)) })} /></Field>
                  <Field label="Stepper damping ratio"><Num value={drive.controller.stepper_damping_ratio ?? 0.15} min={0} onChange={(v) => c({ stepper_damping_ratio: v })} /></Field>
                  <Field label="Microsteps per full step" hint="Driver resolution. Empty = ideal (continuous)">
                    <input className="input num" type="number" min={1} step={1} value={drive.controller.microsteps ?? ""}
                      onChange={(e) => c({ microsteps: e.target.value ? Math.max(1, Math.round(Number(e.target.value))) : null })} /></Field>
                  <Field label="Detent torque (N·m)" hint="Cogging at the motor shaft; pulls microsteps towards full steps"><Num value={drive.controller.detent_torque ?? 0} min={0} onChange={(v) => c({ detent_torque: v })} /></Field>
                  <Field label={slides ? "Pull-out force" : "Pull-out torque at the output"} hint={slides ? "Peak motor torque × 2π / travel per turn, at standstill" : "Peak motor torque × ratio, at standstill"}><input className="input num" readOnly value={`${fmt(drive.motor.peak_torque * outputRatio(drive))} ${u.load}`} /></Field>
                </>)}
                <Field label={`Breakaway friction (${u.load})`} hint="Empty = same as Coulomb friction (no Stribeck effect)">
                  <input className="input num" type="number" min={0} step="any" value={drive.static_friction ?? ""}
                    onChange={(e) => setDrive({ ...drive, static_friction: e.target.value === "" ? null : Math.max(0, Number(e.target.value)) })} /></Field>
                {slides ? <Field label="Guide friction coefficient" hint="Friction that grows with the load across the guide: about 0.003 for ball rails, 0.05 to 0.15 for plain bushings">
                  <Num value={drive.bearing_friction_arm ?? 0} min={0} onChange={(v) => setDrive({ ...drive, bearing_friction_arm: v })} /></Field>
                : <Field label="Bearing friction arm (mm)" hint="Friction coefficient × bore radius: friction grows with the joint's radial load">
                  <Num value={(drive.bearing_friction_arm ?? 0) * 1e3} min={0} onChange={(v) => setDrive({ ...drive, bearing_friction_arm: v / 1e3 })} /></Field>}
                <Field label={`Stribeck velocity (${u.siSpeed})`}><Num value={drive.stribeck_velocity ?? 0.01} min={1e-6} onChange={(v) => setDrive({ ...drive, stribeck_velocity: v })} /></Field>
                <Field label="End stops" hint={`Mechanical limits of the ${slides ? "carriage, mm" : "output, degrees"}`}>
                  <div className="row" style={{ gap: 6 }}>
                    <input type="checkbox" aria-label="End stops enabled" checked={!!drive.limits}
                      onChange={(e) => setDrive({ ...drive, limits: e.target.checked ? (jointOf(md, active ?? "").range ?? (slides ? [0, 0.2] : [-Math.PI / 2, Math.PI / 2])) : null })} />
                    {drive.limits && <>
                      <Num ariaLabel={`Lower stop (${posUnit === "°" ? "deg" : posUnit})`} value={shown(drive.limits[0], pos)} onChange={(v) => setDrive({ ...drive, limits: [v / pos, drive.limits![1]] })} />
                      <Num ariaLabel={`Upper stop (${posUnit === "°" ? "deg" : posUnit})`} value={shown(drive.limits[1], pos)} onChange={(v) => setDrive({ ...drive, limits: [drive.limits![0], v / pos] })} /></>}
                  </div></Field>
              </div>
              {drive.limits && drive.limits[0] >= drive.limits[1] && <Alert kind="bad">The lower end stop must be below the upper one.</Alert>}
              {drive.static_friction != null && drive.static_friction < drive.friction && <Alert kind="warn">Breakaway friction below Coulomb friction is raised to the Coulomb level in the simulation.</Alert>}
              {(readiness.data?.checks ?? []).filter((k) => k.area === "mechanics" && k.status !== "ok" && active && k.message.startsWith(`${active}:`)).map((k) => (
                <Alert key={k.message} kind={k.status === "warning" ? "warn" : "info"}>Saved model: {k.message.slice(active!.length + 2)}</Alert>))}
            </Panel>)}
          {drive && task && (
            <Panel title="Task simulation on the nominal assembly" actions={<>
              {dirty && <span className="small muted">Runs your unsaved edits (nothing is saved)</span>}
              <button className="btn primary small" disabled={running} onClick={run}><Play />{running ? "Simulating…" : "Run task"}</button></>}>
              <div className="task-run">
                <div className="task-run-editor"><TaskEditor task={task} joints={joints} onChange={setTask} /></div>
                <div className="task-run-result">
                  {!result ? <Empty title="Not simulated yet">Run the task to see joint motion, torque demand and positioning error of the nominal design.</Empty>
                    : !result.valid ? <Alert kind="bad">The simulation is invalid: {result.message}</Alert> : (<>
                      {result.message && <Alert kind="info">{cap(result.message) as string}.</Alert>}
                      <div className="grid4" style={{ marginBottom: 8 }}>
                        {["backlash", "travel_backlash", "ee_error_max", "ee_rotation_error_max", "lost_motion", "travel_lost_motion", "frf_bandwidth", "frf_peak_frequency", "frf_gain_peak", "torque_utilisation_peak", "steps_lost", "stepper_load_angle_peak", "end_stop_hits", "current_peak", "copper_loss_mean", "winding_temperature_rise", "bearing_radial_load_max"].filter((k) => k in result.metrics).map((k) => (
                          <Stat key={k} label={metricLabel(k)} value={metricFmt(k, result.metrics[k])}
                            sub={prev && k in prev.result.metrics ? `previous ${metricFmt(k, prev.result.metrics[k])}` : undefined} />))}
                      </div>
                      {task.type === "frequency_response" && (result.trace.frf_gain?.[0] ?? 1) < 0.5 && (
                        <Alert kind="warn">At the lowest frequency the output moves only {pct(result.trace.frf_gain[0])} of the command: the amplitude is probably inside the backlash dead band (no load holds a flank in contact). Increase the amplitude, or test at a pose where gravity preloads the gearbox.</Alert>)}
                      {task.type === "frequency_response" && (result.metrics.frf_distortion_max ?? 0) > 0.1 && (result.trace.frf_gain?.[0] ?? 1) >= 0.5 && (
                        <Alert kind="warn">The output is not a clean sine (distortion up to {pct(result.metrics.frf_distortion_max, 0)} of the response): backlash, friction or saturation make it nonlinear, so gain and phase describe only the fundamental at this amplitude.</Alert>)}
                      {task.type !== "frequency_response" && (result.metrics.saturated_fraction ?? 0) > 0.002 && (
                        <Alert kind="warn">{(result.metrics.motor_speed_ratio_peak ?? 0) >= 0.995
                          ? `The motor ran at its top speed and could not follow the command during ${metricFmt("saturated_fraction", result.metrics.saturated_fraction)} of the run. Allow more time, or use a faster motor or a ${slides ? "longer travel per turn" : "lower ratio"}.`
                          : `The motor was at its torque limit during ${metricFmt("saturated_fraction", result.metrics.saturated_fraction)} of the run.`}</Alert>)}
                      {task.type === "frequency_response" && (result.metrics.saturated_fraction ?? 0) > 0 && (
                        <Alert kind="warn">The motor reached its torque limit during {metricFmt("saturated_fraction", result.metrics.saturated_fraction)} of the run, so the response is not linear at this amplitude. Reduce the amplitude or the highest frequency.</Alert>)}
                      {runLabel && <p className="small muted" style={{ margin: "0 0 8px" }}>
                        <button className="btn ghost small" style={{ float: "right" }} onClick={() => downloadTrace(result, `${md.name.replace(/[^\w-]+/g, "_")}_${task.type}`)}><Download />Trace CSV</button>
                        This run: {runLabel}.{prev ? <> Dashed lines and “previous” values: {prev.label}. <button className="btn ghost small" onClick={() => setPrevious(null)}>Clear comparison</button></> : " Run again after changing a parameter to compare."}</p>}
                      <TraceCharts r={result} prev={prev?.result} /></>)}
                </div>
              </div>
            </Panel>)}
          {drive && task && spec && active && <LoadsPanel key={md.id} modelId={modelId} task={task} drives={{ ...spec.drives, [active]: drive }} active={active} onPick={setJoint} onRatio={(v) => g({ ratio: v })} />}
        </>);
      }}</Load>
    </div>
  );
}

const Share = ({ v }: { v: number | null }) => v === null ? <Badge kind="bad" title="The motor has no torque left at the speed the task asks for">too fast</Badge>
  : <Badge kind={v > 1 ? "bad" : v > 0.8 ? "warn" : "ok"}>{pct(v, 0)}</Badge>;

/** What the task asks of every joint, worked out without a simulation, and how much of it the motors have. */
function LoadsPanel({ modelId, task, drives, active, onPick, onRatio }: { modelId: string; task: Task; drives: Record<string, Drive>; active: string; onPick: (j: string) => void; onRatio: (v: number) => void }) {
  const key = JSON.stringify([task, drives]);
  const [asked, setAsked] = useState(key);
  useEffect(() => { const t = window.setTimeout(() => setAsked(key), 400); return () => window.clearTimeout(t); }, [key]);
  const state = useAsync(() => { const [t, d] = JSON.parse(asked) as [Task, Record<string, Drive>]; return api.taskLoads(modelId, t, d); }, [modelId, asked]);
  const own = state.data?.joints.find((r) => r.joint === active);
  const f3 = (v: number) => fmt(Math.abs(v) < 1e-9 ? 0 : v, 3); // rounding noise of a joint that carries nothing
  const range = (r: [number | null, number | null] | null | undefined) => !r ? "none" : r[0] === null ? (r[1] === null ? "any" : `up to ${fmt(r[1], 3)}`) : r[1] === null ? `from ${fmt(r[0], 3)}` : `${fmt(r[0], 3)} … ${fmt(r[1], 3)}`;
  return (
    <Panel title="What this task asks of the drives" flush foot="Rigid links that follow the command exactly, by inverse dynamics; friction and losses as in the simulation. Shares are of what the motor has: its torque at that speed, its continuous torque, its top speed.">
      {state.error ? <div style={{ padding: 12 }}><Alert kind="warn">The loads could not be worked out: {state.error}</Alert></div> : !state.data ? <div style={{ padding: 12 }}><Spinner label="Working out the loads" /></div> : <>
        <div className="table-wrap"><table className="grid"><thead><tr><th>Joint</th><th className="num">Peak load</th><th className="num">RMS load</th><th className="num">Peak speed</th><th className="num">Inertia at the joint</th>
          <th>Peak torque</th><th>Continuous</th><th>Speed</th><th className="num">Ratio</th><th>Ratios that do</th></tr></thead><tbody>
          {state.data.joints.map((r) => { const u = unitsOf(r.slides); return (
            <tr key={r.joint} className={r.joint === active ? "selected" : ""} onClick={() => onPick(r.joint)}><td>{r.joint}</td>
              <td className="num">{f3(r.load_peak)} {u.load}</td><td className="num">{f3(r.load_rms)}</td><td className="num">{fmt(r.speed_peak * u.speed[0], 3)} {u.speed[1]}</td>
              <td className="num">{fmt(r.inertia_max, 3)} {r.slides ? "kg" : "kg·m²"}</td>
              {r.drive && <><td><Share v={r.drive.torque_share} /></td><td><Share v={r.drive.continuous_share} /></td><td><Share v={r.drive.speed_share} /></td>
                <td className="num">{fmt(r.drive.ratio, 4)}</td><td className="mono">{range(r.drive.ratio_range)}</td></>}</tr>); })}
        </tbody></table></div>
        {own?.drive && Math.max(own.drive.torque_share ?? 9, own.drive.continuous_share, own.drive.speed_share) > 1 && <div style={{ padding: 12 }}>
          <Alert kind="warn">{active}: this motor cannot do the task with a ratio of {fmt(own.drive.ratio)}. {own.drive.ratio_best !== null
            ? <>With {fmt(own.drive.ratio_best, 3)} it can. <button className="btn small" onClick={() => onRatio(Number(own.drive!.ratio_best!.toPrecision(3)))}>Try {fmt(own.drive.ratio_best, 3)}</button></>
            : "No gear ratio changes that: it takes a stronger motor or a slower move."}</Alert></div>}
      </>}
    </Panel>);
}
