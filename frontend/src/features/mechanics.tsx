import { useEffect, useRef, useState } from "react";
import { Download, Play, Save } from "lucide-react";
import { api } from "../lib/api";
import { useModel } from "../hooks/useModel";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../stores/app";
import type { Drive, SimResult, Task } from "../lib/types";
import type { Controller } from "../lib/types";
import { Alert, Badge, Empty, Field, Load, NeedSelection, Num, Panel, Stat, cap, fmt, metricFmt, metricLabel, pct } from "../components/ui";
import { Lines, traceRows } from "../components/charts";
import { TaskEditor, defaultTask } from "../components/TaskEditor";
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
  if (!r.trace.t || r.trace.t.length === 0) return <Empty title="No trace recorded" />;
  const DEG = 180 / Math.PI;
  // overlay the previous run when it sampled the same time grid (same task)
  const same = !!prev?.valid && prev.trace.t?.length === r.trace.t.length && prev.trace.t[prev.trace.t.length - 1] === r.trace.t[r.trace.t.length - 1];
  const withPrev = (rows: Record<string, number>[], key: string, mult: number) =>
    same && prev ? rows.map((row, i) => ({ ...row, [`${key}_prev`]: (prev.trace[key]?.[i] ?? NaN) * mult })) : rows;
  const prevLine = (key: string) => (same ? [{ key: `${key}_prev`, name: "previous run", dashed: true, color: "var(--data-2)" }] : []);
  return (<>
    {r.trace.frf_frequency && r.trace.frf_frequency.length > 1 && <BodeCharts r={r} prev={prev} />}
    <div className="grid2">
      <div><div className="chart-title">Joint angle (deg)</div>
        <Lines data={withPrev(traceRows(r.trace, { q_cmd: DEG, q_motor: DEG, q_out: DEG }), "q_out", DEG)} x="t" xLabel="time s"
          series={[{ key: "q_cmd", name: "command", dashed: true, color: "var(--faint)" }, { key: "q_motor", name: "motor (÷ ratio)" }, { key: "q_out", name: "output", color: "var(--bad)" }, ...prevLine("q_out")]} /></div>
      <div><div className="chart-title">Output tracking error (mrad)</div>
        <Lines data={withPrev(traceRows(r.trace, { tracking_error: 1e3 }), "tracking_error", 1e3)} x="t" xLabel="time s" series={[{ key: "tracking_error", name: "command − output" }, ...prevLine("tracking_error")]} /></div>
      <div><div className="chart-title">Motor torque vs. available (N·m at the shaft)</div>
        <Lines data={traceRows(r.trace, { tau_motor: 1, tau_available: 1 })} x="t" xLabel="time s"
          series={[{ key: "tau_motor", name: "demand" }, { key: "tau_available", name: "available", dashed: true, color: "var(--bad)" }]} /></div>
      <div><div className="chart-title">End-effector position error (mm)</div>
        <Lines data={traceRows(r.trace, { ee_error: 1e3 })} x="t" xLabel="time s" series={[{ key: "ee_error", name: "|actual − nominal|" }]} /></div>
      {r.trace.load_angle && r.trace.load_angle.length > 0 && (
        <div><div className="chart-title">Stepper load angle (electrical deg; ±90° is pull-out)</div>
          <Lines data={traceRows(r.trace, { load_angle: DEG })} x="t" xLabel="time s" series={[{ key: "load_angle", name: "field − rotor" }]} /></div>)}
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
    `${fmt(d.gearbox.ratio)}:1`, d.static_friction != null && d.static_friction > d.friction ? "breakaway friction" : null,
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
  const blocks: { title: string; lines: string[]; tone?: string }[] = [
    { title: stepper ? "Stepper (open loop)" : out ? "Servo, dual loop" : "Servo, motor encoder",
      lines: stepper ? [`pull-out ${fmt(drive.motor.peak_torque * drive.gearbox.ratio)} N·m at output`,
          `${c.pole_pairs ?? 50} pole pairs${c.microsteps ? `, ${c.microsteps} microsteps` : ""}`]
        : [`bandwidth ${fmt(c.bandwidth)} rad/s`, c.encoder_counts ? `${c.encoder_counts} counts/rev` : "ideal sensor"], tone: stepper ? "warn" : "info" },
    { title: "Motor", lines: [`peak ${fmt(drive.motor.peak_torque)} N·m`, `rotor ${fmt(drive.motor.rotor_inertia)} kg·m²`,
      ...(drive.motor.torque_constant && drive.motor.winding_resistance ? [`kt ${fmt(drive.motor.torque_constant)} N·m/A, R ${fmt(drive.motor.winding_resistance)} Ω${drive.motor.supply_voltage ? `, ${fmt(drive.motor.supply_voltage)} V` : ""}`] : [])] },
    { title: `Gearbox ${fmt(drive.gearbox.ratio)}:1`, lines: [`η ${fmt(drive.gearbox.efficiency)}`, `k ${fmt(drive.gearbox.stiffness)} N·m/rad`, `+${fmt(drive.gearbox.backlash * 1e3)} mrad backlash`] },
    { title: "Output", lines: [fs > drive.friction ? `friction ${fmt(drive.friction)} → breakaway ${fmt(fs)} N·m` : `friction ${fmt(drive.friction)} N·m`,
      ...(drive.bearing_friction_arm ? [`+ bearing ${fmt(drive.bearing_friction_arm * 1e3)} mm × radial load`] : []),
      drive.limits ? `stops ${fmt((drive.limits[0] * 180) / Math.PI)}° … ${fmt((drive.limits[1] * 180) / Math.PI)}°` : "no end stops"], tone: out ? "ok" : undefined },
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

export function MechanicsScreen() {
  const { modelId, go, notify } = useApp();
  const model = useModel();
  const [joint, setJoint] = useState<string | null>(null);
  const [drive, setDrive] = useState<Drive | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [result, setResult] = useState<SimResult | null>(null);
  // readiness of the saved drives: settings the simulation ignores or clamps are named there
  const readiness = useAsync(modelId ? () => api.validateModel(modelId) : null, [modelId, model.data?.fingerprint]);
  const [runLabel, setRunLabel] = useState("");
  const lastType = useRef<string>("");
  const [previous, setPrevious] = useState<{ result: SimResult; label: string; type: string } | null>(null);
  const [running, setRunning] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  useEffect(() => { setRebuilding(false); }, [modelId]);
  const spec = model.data?.spec;
  const driven = Object.keys(spec?.drives ?? {});
  const active = joint ?? driven[0] ?? null;
  useEffect(() => {
    if (spec && active && spec.drives[active]) setDrive(structuredClone(spec.drives[active]));
    else setDrive(null);
  }, [spec, active]);
  useEffect(() => { if (driven.length && !task) setTask(defaultTask("reversal", driven[0])); }, [driven, task]);
  if (!modelId) return <NeedSelection what="model" action={<button className="btn primary" onClick={() => go("projects")}>Open projects</button>} />;

  const save = async () => {
    if (!spec || !active || !drive) return;
    try {
      await api.configureMechanics({ model_id: modelId, drives: { ...spec.drives, [active]: drive } });
      notify("ok", "Drive-train parameters saved"); model.reload();
    } catch (e) { notify("error", (e as Error).message); }
  };
  const addDrive = async (j: string) => {
    if (!spec) return;
    // a new drive starts with clearly labelled placeholder values that the engineer must replace
    const d: Drive = {
      motor: { model: null, continuous_torque: 1, peak_torque: 1, max_speed: 100, torque_speed: [], rotor_inertia: 1e-5, friction_torque: 0, source: "placeholder - replace with datasheet values", confidence: "assumed" },
      gearbox: { ratio: 1, efficiency: 1, backlash: 0, stiffness: 1000, damping_ratio: 0.1, source: "placeholder - replace with gearbox data", confidence: "assumed" },
      controller: { bandwidth: 40 }, friction: 0, damping: 0 };
    const body: Record<string, unknown> = { model_id: modelId, drives: { ...spec.drives, [j]: d } };
    if (!spec.end_effector) {
      const b = model.data?.components.find((c) => c.body !== "world")?.body ?? model.data?.components[0]?.body;
      if (b) body.end_effector = { body: b, offset: [0, 0, 0] };
    }
    try { await api.configureMechanics({ model_id: modelId, ...body } as { model_id: string }); notify("info", `Drive added to ${j} with placeholder values marked as assumed`); setJoint(j); model.reload(); }
    catch (e) { notify("error", (e as Error).message); }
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
  const DEG = 180 / Math.PI;

  return (
    <div className="page">
      <Load state={model}>{(md) => {
        const undriven = md.joints.filter((j) => !driven.includes(j) && !(j in md.spec.held_joints));
        const stages = md.spec.gear_stages.filter((s) => s.joint === active).sort((a, b) => a.order - b.order);
        return (<>
          <div className="page-head"><h1>Mechanical model</h1><span className="sub">{md.name}</span><Badge kind="info">{md.spec.fidelity.replace(/_/g, " ")}</Badge><span className="spacer" />
            {driven.length > 1 && <select style={{ width: 160 }} value={active ?? ""} onChange={(e) => setJoint(e.target.value)} aria-label="Driven joint">{driven.map((j) => <option key={j}>{j}</option>)}</select>}
            {dirty && <Badge kind="warn" title="Task runs try these edits without saving them; save to keep them and use them in experiments">unsaved changes</Badge>}
            <button className="btn primary" disabled={!drive} onClick={save}><Save />Save parameters</button></div>
          <Alert kind="info">{FIDELITY[md.spec.fidelity] ?? md.spec.fidelity}</Alert>
          {rebuilding ? <MechanismBuilder key={md.fingerprint} model={md} onBuilt={() => { setRebuilding(false); setResult(null); model.reload(); }} onCancel={() => setRebuilding(false)} />
            : <MechanismSummary model={md} onEdit={() => setRebuilding(true)} />}
          {!md.has_dynamics ? <NoDynamics key={md.id} model={md} onBuilt={model.reload} />
            : !drive ? <Panel title="No drive configured"><Empty title="No driven joint" action={<div className="row">{undriven.map((j) => <button key={j} className="btn" onClick={() => addDrive(j)}>Add drive to {j}</button>)}</div>}>
              Add a motor and gearbox to a joint. New drives start with placeholder values marked as assumed.</Empty></Panel> : (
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
                <Panel title="Gearbox" foot={<>Source: {drive.gearbox.source} <Badge kind={drive.gearbox.confidence === "assumed" ? "warn" : "ok"}>{drive.gearbox.confidence}</Badge></>}>
                  <div className="form">
                    <Field label="Ratio"><Num value={drive.gearbox.ratio} min={1e-6} onChange={(v) => g({ ratio: v })} /></Field>
                    <Field label="Efficiency (0–1)"><Num value={drive.gearbox.efficiency} min={0.01} max={1} onChange={(v) => g({ efficiency: v })} /></Field>
                    <Field label="Additional backlash (rad)" hint="Added to the backlash derived from the gear stages"><Num value={drive.gearbox.backlash} min={0} onChange={(v) => g({ backlash: v })} /></Field>
                    <Field label="Torsional stiffness (N·m/rad)"><Num value={drive.gearbox.stiffness} min={1e-6} onChange={(v) => g({ stiffness: v })} /></Field>
                    <Field label="Damping ratio"><Num value={drive.gearbox.damping_ratio} min={0} onChange={(v) => g({ damping_ratio: v })} /></Field>
                    <Field label="Data confidence"><select value={drive.gearbox.confidence} onChange={(e) => g({ confidence: e.target.value })}>{["specified", "measured", "estimated", "assumed"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                    <Field label="Output Coulomb friction (N·m)"><Num value={drive.friction} min={0} onChange={(v) => setDrive({ ...drive, friction: v })} /></Field>
                    <Field label="Output viscous damping (N·m·s/rad)"><Num value={drive.damping} min={0} onChange={(v) => setDrive({ ...drive, damping: v })} /></Field>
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
                    {md.spec.effects.filter((e) => e.joint === active).map((e, i) => <tr key={i}><td>{e.tolerance}</td><td className="muted">→ {e.target.replace(/_/g, " ")}</td><td>{e.mode}</td></tr>)}
                    {md.spec.joint_axes.filter((a) => a.joint === active).map((a) => <tr key={a.joint}><td>{[...a.seats, ...a.journals].join(", ")}</td><td className="muted">→ joint axis</td><td>real features</td></tr>)}
                    {md.spec.radial_supports.filter((r) => r.joint === active).map((r, i) => <tr key={`r${i}`}><td>bearing fits and clearance</td><td className="muted">→ radial play, tilt</td><td>span {fmt(r.bearing_span * 1000)} mm</td></tr>)}
                  </tbody></table>
                  <div className="tree-group">Held joints (ideal servo)</div>
                  {Object.keys(md.spec.held_joints).length === 0 ? <div className="list-item dim"><span className="name">none</span></div>
                    : Object.entries(md.spec.held_joints).map(([j, v]) => <div key={j} className="list-item"><span className="name">{j}</span><span className="mono">{fmt((v * 180) / Math.PI)}°</span></div>)}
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
                      <option value="motor">Motor encoder</option><option value="output">Motor + output encoder (dual loop)</option></select></Field>
                  <Field label="Loop bandwidth (rad/s)"><Num value={drive.controller.bandwidth} min={1e-3} onChange={(v) => c({ bandwidth: v })} /></Field>
                  <Field label="Encoder counts per revolution" hint="Of the sensed shaft. Empty = ideal sensor">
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
                  <Field label="Pull-out torque at the output" hint="Peak motor torque × ratio, at standstill"><input className="input num" readOnly value={`${fmt(drive.motor.peak_torque * drive.gearbox.ratio)} N·m`} /></Field>
                </>)}
                <Field label="Breakaway friction (N·m)" hint="Empty = same as Coulomb friction (no Stribeck effect)">
                  <input className="input num" type="number" min={0} step="any" value={drive.static_friction ?? ""}
                    onChange={(e) => setDrive({ ...drive, static_friction: e.target.value === "" ? null : Math.max(0, Number(e.target.value)) })} /></Field>
                <Field label="Bearing friction arm (mm)" hint="Friction coefficient × bore radius: friction grows with the joint's radial load">
                  <Num value={(drive.bearing_friction_arm ?? 0) * 1e3} min={0} onChange={(v) => setDrive({ ...drive, bearing_friction_arm: v / 1e3 })} /></Field>
                <Field label="Stribeck velocity (rad/s)"><Num value={drive.stribeck_velocity ?? 0.01} min={1e-6} onChange={(v) => setDrive({ ...drive, stribeck_velocity: v })} /></Field>
                <Field label="End stops" hint="Mechanical limits of the output, degrees">
                  <div className="row" style={{ gap: 6 }}>
                    <input type="checkbox" aria-label="End stops enabled" checked={!!drive.limits}
                      onChange={(e) => setDrive({ ...drive, limits: e.target.checked ? [-Math.PI / 2, Math.PI / 2] : null })} />
                    {drive.limits && <>
                      <Num ariaLabel="Lower stop (deg)" value={drive.limits[0] * DEG} onChange={(v) => setDrive({ ...drive, limits: [v / DEG, drive.limits![1]] })} />
                      <Num ariaLabel="Upper stop (deg)" value={drive.limits[1] * DEG} onChange={(v) => setDrive({ ...drive, limits: [drive.limits![0], v / DEG] })} /></>}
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
                <div className="task-run-editor"><TaskEditor task={task} joints={driven} onChange={setTask} /></div>
                <div className="task-run-result">
                  {!result ? <Empty title="Not simulated yet">Run the task to see joint motion, torque demand and positioning error of the nominal design.</Empty>
                    : !result.valid ? <Alert kind="bad">The simulation is invalid: {result.message}</Alert> : (<>
                      {result.message && <Alert kind="info">{cap(result.message) as string}.</Alert>}
                      <div className="grid4" style={{ marginBottom: 8 }}>
                        {["backlash", "ee_error_max", "lost_motion", "frf_bandwidth", "frf_peak_frequency", "frf_gain_peak", "torque_utilisation_peak", "steps_lost", "stepper_load_angle_peak", "end_stop_hits", "current_peak", "copper_loss_mean", "winding_temperature_rise", "bearing_radial_load_max"].filter((k) => k in result.metrics).map((k) => (
                          <Stat key={k} label={metricLabel(k)} value={metricFmt(k, result.metrics[k])}
                            sub={prev && k in prev.result.metrics ? `previous ${metricFmt(k, prev.result.metrics[k])}` : undefined} />))}
                      </div>
                      {task.type === "frequency_response" && (result.trace.frf_gain?.[0] ?? 1) < 0.5 && (
                        <Alert kind="warn">At the lowest frequency the output moves only {pct(result.trace.frf_gain[0])} of the command: the amplitude is probably inside the backlash dead band (no load holds a flank in contact). Increase the amplitude, or test at a pose where gravity preloads the gearbox.</Alert>)}
                      {task.type === "frequency_response" && (result.metrics.frf_distortion_max ?? 0) > 0.1 && (result.trace.frf_gain?.[0] ?? 1) >= 0.5 && (
                        <Alert kind="warn">The output is not a clean sine (distortion up to {pct(result.metrics.frf_distortion_max, 0)} of the response): backlash, friction or saturation make it nonlinear, so gain and phase describe only the fundamental at this amplitude.</Alert>)}
                      {task.type === "frequency_response" && (result.metrics.saturated_fraction ?? 0) > 0 && (
                        <Alert kind="warn">The motor reached its torque limit during {metricFmt("saturated_fraction", result.metrics.saturated_fraction)} of the run, so the response is not linear at this amplitude. Reduce the amplitude or the highest frequency.</Alert>)}
                      {runLabel && <p className="small muted" style={{ margin: "0 0 8px" }}>
                        <button className="btn ghost small" style={{ float: "right" }} onClick={() => downloadTrace(result, `${md.name.replace(/[^\w-]+/g, "_")}_${task.type}`)}><Download />Trace CSV</button>
                        This run: {runLabel}.{prev ? <> Dashed lines and “previous” values: {prev.label}. <button className="btn ghost small" onClick={() => setPrevious(null)}>Clear comparison</button></> : " Run again after changing a parameter to compare."}</p>}
                      <TraceCharts r={result} prev={prev?.result} /></>)}
                </div>
              </div>
            </Panel>)}
        </>);
      }}</Load>
    </div>
  );
}
