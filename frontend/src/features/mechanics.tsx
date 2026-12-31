import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useModel } from "../hooks/useModel";
import { useAsync } from "../hooks/useAsync";
import { useTask } from "../hooks/useTask";
import { driveSlides, effectTargets, jointOf, outputRatio, shown, unitsOf } from "../lib/joints";
import { useApp } from "../stores/app";
import type { Drive, ModelDetail, SimResult, Task } from "../lib/types";
import type { Controller } from "../lib/types";
import { History } from "../components/History";
import { Alert, Badge, Empty, Field, Load, NeedSelection, Num, Panel, Screen, Spinner, Stat, cap, fmt, metricFmt, metricLabel, pct } from "../components/ui";
import { MotionReplay } from "../components/MotionReplay";
import { TraceCharts } from "../components/TraceCharts";
import { nameOf, words } from "../lib/names";
import { TaskEditor } from "../components/TaskEditor";
import { HeatPanel } from "./heat";
import { MechanismBuilder, MechanismSummary, NoDynamics } from "./mechanism";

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

type Spec = ModelDetail["spec"];
/** Saves a change worked out from the model as the server has it: the screen may lag behind. */
type Change = (body: (now: Spec) => Record<string, unknown>, done: string) => Promise<void>;
const without = (o: Record<string, unknown>, ...gone: string[]) => Object.fromEntries(Object.entries(o).filter(([k]) => !gone.includes(k)));

/** Every joint of the model: driven, held in place, or free; and the point whose error is reported. */
function JointsPane({ md, active, onPick, onAdd, onChange, busy }: { md: ModelDetail; active: string | null; onPick: (j: string) => void; onAdd: (joints: string[]) => void;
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
  return (<>
    <Panel title="Joints">
      <ul className="joints">{md.joints.map((j) => { const q = jointOf(md, j); const [k, u] = unitsOf(q.slides).position; const on = j in drives, still = j in held, loose = free.includes(j); return (
        <li key={j} className={j === active ? "on" : ""}>
          <div className="row center" style={{ gap: 8 }}>
            {on ? <button className="linkish plain grow" style={{ fontWeight: 600 }} aria-pressed={j === active} onClick={() => onPick(j)}>{j}</button> : <span className="grow" style={{ fontWeight: 600 }}>{j}</span>}
            <span className="muted small">{on ? "driven" : still ? "held" : loose ? <span title="Nothing drives or holds this joint: it swings or slides freely in every simulation" className="neg">free</span> : <span title="The model file ties this joint to others: it moves with them, and their drives carry it">follows</span>}</span></div>
          <p className="small faint">{q.slides ? "Slides" : "Turns"}{q.range ? `, ${fmt(q.range[0] * k)} to ${fmt(q.range[1] * k)} ${u}` : ", no limit stated"}</p>
          {still && <label className="row center small" style={{ gap: 7, marginTop: 4 }}>Held at <span style={{ width: 80 }}><input className="input num" type="number" step="any" key={held[j]} aria-label={`${j} held at`} defaultValue={shown(held[j], k)}
            onBlur={(e) => { const v = Number(e.target.value) / k; if (e.target.value !== "" && Math.abs(v - held[j]) > 1e-12) void onChange((now) => ({ held_joints: { ...now.held_joints, [j]: v } }), `${j} is held at ${e.target.value}${u === "°" ? "" : " "}${u}`); }} /></span>{u}</label>}
          {(on || still || loose) && <div className="row wrap" style={{ gap: 6, marginTop: 5 }}>
            {on ? <button className="btn ghost small" disabled={busy || used(j)} title={used(j) ? "Tolerances or gear stages act on this drive" : undefined} aria-label={`Remove the drive of ${j}`} onClick={() => void onChange((now) => ({ drives: without(now.drives, j) }), `Drive of ${j} removed`)}>Remove drive</button>
              : <><button className="btn small" disabled={busy} onClick={() => onAdd([j])} aria-label={`Add drive to ${j}`}>Add drive</button>
                {still ? <button className="btn ghost small" disabled={busy} aria-label={`Release ${j}`} onClick={() => void onChange((now) => ({ held_joints: without(now.held_joints, j) }), `${j} is free`)}>Release</button>
                  : <button className="btn ghost small" disabled={busy} aria-label={`Hold ${j}`} onClick={() => void onChange((now) => ({ held_joints: { ...now.held_joints, [j]: rest(j) } }), `${j} is held in place`)}>Hold</button>}</>}</div>}
        </li>); })}</ul>
      {free.length > 1 && <div className="row wrap" style={{ gap: 6, marginTop: 12 }}><button className="btn small" disabled={busy} onClick={() => onAdd(free)}>Drive all {free.length} free joints</button>
        <button className="btn ghost small" disabled={busy} onClick={() => void onChange((now) => ({ held_joints: { ...now.held_joints, ...Object.fromEntries(free.map((j) => [j, rest(j)])) } }), `${free.length} joints are held in place`)}>Hold them</button></div>}
    </Panel>
    {bodies.length > 0 && <Panel title="Reported point">
      <div className="form three">
        <Field label="Position errors are reported for a point on" wide><select value={tip?.body ?? ""} onChange={(e) => setTip({ body: e.target.value, offset: tip?.offset ?? [0, 0, 0] })}>
          {!tip && <option value="">not chosen</option>}{bodies.map((b) => <option key={b} value={b}>{md.components.find((c) => c.body === b && c.name !== c.id && c.name === b)?.name ?? b}</option>)}</select></Field>
        {tip && ["X", "Y", "Z"].map((a, i) => <Field key={a} label={`${a} (mm)`}><Num ariaLabel={`Reported point ${a}`} value={shown(tip.offset[i], 1e3)} onChange={(v) => setTip({ ...tip, offset: tip.offset.map((o, n) => (n === i ? v / 1e3 : o)) })} /></Field>)}</div>
      <p className="small faint" style={{ margin: "8px 0" }}>{md.spec.mechanism ? "In coordinates of the assembly." : `In the frame of ${tip?.body ?? "that body"}.`}</p>
      <button className="btn small" disabled={busy || !moved || !tip || !tip.offset.every(Number.isFinite)} onClick={() => tip && void onChange(() => ({ end_effector: tip }), "Reported point saved")}>Set point</button>
    </Panel>}
  </>);
}

/** One element of the drive train, with its parameters under it. */
function Station({ title, note, children }: { title: string; note: string; children: React.ReactNode }) {
  return <section className="station" aria-label={title}><header><h3>{title}</h3><p>{note}</p></header><div className="form">{children}</div></section>;
}
const CONFIDENCE = ["specified", "measured", "estimated", "assumed"];

export function MechanicsScreen() {
  const { modelId, notify } = useApp();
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
  if (!modelId) return <NeedSelection what="model" />;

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
      const r = await api.runTask(modelId, task, {}, drives, true);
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

  const checks = (area: string) => (readiness.data?.checks ?? []).filter((k) => k.area === area && k.status !== "ok");
  const num = (value: string) => (value !== "" && Number(value) > 0 ? Number(value) : null);
  return (
    <Load state={model}>{(md) => {
      const stages = md.spec.gear_stages.filter((q) => q.joint === active).sort((x, y) => x.order - y.order);
      const stepper = drive?.controller.kind === "stepper", output = drive?.controller.feedback === "output" && !stepper;
      const acting = [...md.spec.effects.filter((e) => e.joint === active).map((e) => [nameOf(e.tolerance), (effectTargets(slides).find((t) => t.key === e.target)?.label ?? words(e.target)).toLowerCase()]),
        ...md.spec.joint_axes.filter((x) => x.joint === active).map((x) => [[...x.seats, ...x.journals].map(nameOf).join(", "), "joint axis, from the real features"]),
        ...md.spec.radial_supports.filter((r) => r.joint === active).map((r) => ["Bearing fits and clearance", `radial play and tilt, over a span of ${fmt(r.bearing_span * 1000)} mm`])];
      const building = !md.has_dynamics || rebuilding;
      return (
        <Screen title="Mechanical model" about={md.has_dynamics ? "What moves the joints. A run on this screen tries the values shown, saved or not; experiments use the saved ones." : "This model has geometry but nothing that moves yet."}
          actions={!building && drive && <><History modelId={modelId} onRestored={() => { setResult(null); model.reload(); readiness.reload(); }} />{dirty && <span className="muted">unsaved changes</span>}<button className={`btn ${dirty ? "primary" : ""}`} disabled={!dirty || busy} onClick={save}>Save parameters</button></>}
          leftLabel="Joints" leftWidth={268} left={md.has_dynamics && !rebuilding ? <JointsPane md={md} active={active} onPick={setJoint} onAdd={(j) => void addDrives(j)} onChange={change} busy={busy} /> : undefined}>
          {!md.has_dynamics ? <NoDynamics key={md.id} model={md} onBuilt={model.reload} />
            : rebuilding ? <MechanismBuilder key={md.fingerprint} model={md} onBuilt={() => { setRebuilding(false); setResult(null); model.reload(); }} onCancel={() => setRebuilding(false)} /> : (<>
            {checks("dynamics").map((k) => <Alert key={k.message} kind={k.status === "error" ? "bad" : k.status === "warning" ? "warn" : "info"}>{cap(k.message) as string}.</Alert>)}
            {!drive ? <Empty title="No joint is driven">Add a drive to a joint on the left. It starts with values sized for the joint and marked as assumed.</Empty> : (
              <Panel title={`Drive of ${active}`}>
                <div className="train">
                  <Station title={stepper ? "Stepper driver" : "Control"} note={stepper ? "Open loop: the rotor follows the field, or slips" : output ? "The loop is closed on the output: backlash and windup are corrected at rest" : "The loop is closed on the motor: what the gearbox loses stays"}>
                    <Field label="Drive type" wide><select value={drive.controller.kind ?? "servo"} onChange={(e) => c({ kind: e.target.value as Controller["kind"] })}>
                      <option value="servo">Servo (closed loop)</option><option value="stepper">Stepper (open loop)</option></select></Field>
                    {!stepper ? (<>
                      <Field label="Position sensor" wide><select value={drive.controller.feedback ?? "motor"} onChange={(e) => c({ feedback: e.target.value as Controller["feedback"] })}>
                        <option value="motor">Motor encoder</option><option value="output">{slides ? "Motor encoder and linear scale" : "Motor and output encoder"}</option></select></Field>
                      <Field label="Loop bandwidth (rad/s)"><Num value={drive.controller.bandwidth} min={1e-3} onChange={(v) => c({ bandwidth: v })} /></Field>
                      <Field label={slides && output ? "Counts per metre" : "Counts per turn"} hint="Empty: ideal">
                        <input className="input num" type="number" min={1} step={1} value={drive.controller.encoder_counts ?? ""} title={slides && output ? "Of the linear scale; 1 000 000 is a 1 µm scale" : "Of the encoder on the sensed shaft"}
                          onChange={(e) => c({ encoder_counts: e.target.value ? Math.max(1, Math.round(Number(e.target.value))) : null })} /></Field>
                      {output && <Field label="Output loop bandwidth (rad/s)" hint="Empty: a fifth of the loop" wide>
                        <input className="input num" type="number" min={0} step="any" value={drive.controller.outer_bandwidth ?? ""} onChange={(e) => c({ outer_bandwidth: num(e.target.value) })} /></Field>}
                    </>) : (<>
                      <Field label="Pole pairs" hint="50 for 1.8° per step"><Num value={drive.controller.pole_pairs ?? 50} min={1} step={1} onChange={(v) => c({ pole_pairs: Math.max(1, Math.round(v)) })} /></Field>
                      <Field label="Damping ratio"><Num value={drive.controller.stepper_damping_ratio ?? 0.15} min={0} onChange={(v) => c({ stepper_damping_ratio: v })} /></Field>
                      <Field label="Microsteps" hint="Empty: ideal"><input className="input num" type="number" min={1} step={1} value={drive.controller.microsteps ?? ""}
                        onChange={(e) => c({ microsteps: e.target.value ? Math.max(1, Math.round(Number(e.target.value))) : null })} /></Field>
                      <Field label="Detent torque (N·m)"><Num value={drive.controller.detent_torque ?? 0} min={0} onChange={(v) => c({ detent_torque: v })} /></Field>
                      <Field label={slides ? "Pull-out force" : "Pull-out torque at the output"} wide><input className="input num" readOnly value={`${fmt(drive.motor.peak_torque * outputRatio(drive))} ${u.load}`} /></Field>
                    </>)}
                  </Station>
                  <Station title="Motor" note={`${fmt(drive.motor.peak_torque)} N·m peak, up to ${fmt(drive.motor.max_speed)} rad/s`}>
                    <Field label="Model" wide><input className="input" value={drive.motor.model ?? ""} onChange={(e) => m({ model: e.target.value || null })} /></Field>
                    <Field label="Continuous (N·m)"><Num ariaLabel="Continuous torque" value={drive.motor.continuous_torque} min={1e-6} onChange={(v) => m({ continuous_torque: v })} /></Field>
                    <Field label="Peak (N·m)"><Num ariaLabel="Peak torque" value={drive.motor.peak_torque} min={1e-6} onChange={(v) => m({ peak_torque: v })} /></Field>
                    <Field label="Top speed (rad/s)"><Num value={drive.motor.max_speed} min={1e-6} onChange={(v) => m({ max_speed: v })} /></Field>
                    <Field label="Friction (N·m)"><Num ariaLabel="Motor friction torque" value={drive.motor.friction_torque} min={0} onChange={(v) => m({ friction_torque: v })} /></Field>
                    <Field label="Rotor inertia (kg·m²)" wide><Num value={drive.motor.rotor_inertia} min={1e-12} onChange={(v) => m({ rotor_inertia: v })} /></Field>
                    <Field label="Torque–speed curve" wide hint="rad/s : N·m, separated by commas. Empty: peak torque up to the top speed">
                      <input className="input" key={active} defaultValue={drive.motor.torque_speed.map((p) => `${p[0]}:${p[1]}`).join(", ")}
                        onBlur={(e) => m({ torque_speed: e.target.value.split(",").map((q) => q.trim().split(":").map(Number)).filter((p) => p.length === 2 && p.every(Number.isFinite)) as [number, number][] })} /></Field>
                    <details className="wide fold" open={[drive.motor.torque_constant, drive.motor.winding_resistance, drive.motor.supply_voltage, drive.motor.winding_inductance, drive.motor.thermal_resistance].some((v) => v != null)}>
                      <summary>Winding and heat</summary>
                      <div className="form">
                        <OptNum label="Torque constant (N·m/A)" value={drive.motor.torque_constant} onChange={(v) => m({ torque_constant: v })} />
                        <OptNum label="Resistance (Ω)" value={drive.motor.winding_resistance} onChange={(v) => m({ winding_resistance: v })} />
                        <OptNum label="Supply (V)" hint="With the two above: limits the torque at speed" value={drive.motor.supply_voltage} onChange={(v) => m({ supply_voltage: v })} />
                        <OptNum label="Inductance (H)" hint="Stepper: less torque at speed" value={drive.motor.winding_inductance} onChange={(v) => m({ winding_inductance: v })} />
                        <OptNum label="Thermal resistance (K/W)" hint="Winding to surroundings" value={drive.motor.thermal_resistance} onChange={(v) => m({ thermal_resistance: v })} />
                        <OptNum label="Time constant (s)" hint="Of the motor as a whole: shows how fast it warms up" value={drive.motor.thermal_time_constant} onChange={(v) => m({ thermal_time_constant: v })} />
                        <OptNum label="Winding to housing (K/W)" hint="Its part of the resistance above" value={drive.motor.winding_housing_resistance} onChange={(v) => m({ winding_housing_resistance: v })} />
                        <OptNum label="Winding time constant (s)" hint="With the one before: short peaks" value={drive.motor.winding_time_constant} onChange={(v) => m({ winding_time_constant: v })} />
                        <OptNum label="Winding up to (°C)" hint="Highest temperature it may reach" value={drive.motor.max_winding_temperature} onChange={(v) => m({ max_winding_temperature: v })} />
                        {drive.motor.torque_constant && drive.motor.winding_resistance ? <p className="small muted wide">Draws {fmt(drive.motor.peak_torque / drive.motor.torque_constant)} A at peak torque{drive.motor.supply_voltage ? ` and runs free at ${fmt(drive.motor.supply_voltage / drive.motor.torque_constant)} rad/s` : ""}.</p> : null}
                      </div></details>
                    <Field label="Source" wide><input className="input" value={drive.motor.source} onChange={(e) => m({ source: e.target.value })} /></Field>
                    <Field label="Values are" wide><select value={drive.motor.confidence} aria-label="Confidence in the motor data" onChange={(e) => m({ confidence: e.target.value })}>{CONFIDENCE.map((q) => <option key={q}>{q}</option>)}</select></Field>
                  </Station>
                  <Station title={slides ? "Screw or belt" : "Gearbox"}
                    note={slides ? `${fmt((drive.gearbox.travel_per_rev ?? 0) * 1e3)} mm per turn, ${fmt(drive.gearbox.stiffness * 1e-6)} N/µm` : `${fmt(drive.gearbox.ratio)} to 1, ${fmt(drive.gearbox.stiffness)} N·m/rad`}>
                    {slides && <Field label="Travel per turn (mm)" hint="Lead of a screw; pitch × teeth of a belt pulley" wide><Num ariaLabel="Travel per turn (mm)" value={shown(drive.gearbox.travel_per_rev ?? NaN, 1e3)} min={1e-3} onChange={(v) => g({ travel_per_rev: v / 1e3 })} /></Field>}
                    <Field label="Ratio" hint={slides ? "Of a gearbox before it" : undefined}><Num value={drive.gearbox.ratio} min={1e-6} onChange={(v) => g({ ratio: v })} /></Field>
                    <Field label="Efficiency" hint={slides ? "0 to 1" : undefined}><Num value={drive.gearbox.efficiency} min={0.01} max={1} onChange={(v) => g({ efficiency: v })} /></Field>
                    {slides ? <>
                      <Field label="Backlash (µm)"><Num value={shown(drive.gearbox.backlash, 1e6)} min={0} onChange={(v) => g({ backlash: v / 1e6 })} /></Field>
                      <Field label="Stiffness (N/µm)"><Num value={shown(drive.gearbox.stiffness, 1e-6)} min={1e-9} onChange={(v) => g({ stiffness: v * 1e6 })} /></Field></> : <>
                      <Field label="Stiffness (N·m/rad)"><Num value={drive.gearbox.stiffness} min={1e-6} onChange={(v) => g({ stiffness: v })} /></Field>
                      <Field label="Damping ratio"><Num value={drive.gearbox.damping_ratio} min={0} onChange={(v) => g({ damping_ratio: v })} /></Field>
                      <Field label="Backlash (mrad)" hint={stages.length ? "On top of what the gear stages have" : undefined} wide><Num value={shown(drive.gearbox.backlash, 1e3)} min={0} onChange={(v) => g({ backlash: v / 1e3 })} /></Field></>}
                    {slides && <><Field label="Damping ratio"><Num value={drive.gearbox.damping_ratio} min={0} onChange={(v) => g({ damping_ratio: v })} /></Field>
                      <OptNum label="Expansion (µm/m per K)" hint="Steel: 11.7" value={drive.gearbox.thermal_expansion == null ? null : shown(drive.gearbox.thermal_expansion, 1e6)} onChange={(v) => g({ thermal_expansion: v === null ? null : v / 1e6 })} /></>}
                    {stages.length > 0 && <table className="grid wide"><thead><tr><th>Stage</th><th className="num">Teeth</th><th className="num">Ratio</th></tr></thead><tbody>
                      {stages.map((q) => <tr key={q.id} title={`Module ${q.module} mm, ${q.planets} planets; sun, planet, ring`}><td>{nameOf(q.id)}</td><td className="num">{q.sun_teeth} · {q.planet_teeth} · {q.ring_teeth}</td><td className="num">{fmt(1 + q.ring_teeth / q.sun_teeth)}</td></tr>)}</tbody></table>}
                    <Field label="Source" wide><input className="input" value={drive.gearbox.source} onChange={(e) => g({ source: e.target.value })} /></Field>
                    <Field label="Values are" wide><select value={drive.gearbox.confidence} aria-label="Confidence in the gearbox data" onChange={(e) => g({ confidence: e.target.value })}>{CONFIDENCE.map((q) => <option key={q}>{q}</option>)}</select></Field>
                  </Station>
                  <Station title={slides ? "Carriage" : "Output"} note={drive.limits ? `Stops at ${fmt(drive.limits[0] * pos)} and ${fmt(drive.limits[1] * pos)}${posUnit === "°" ? "" : " "}${posUnit}` : "Friction, and what limits the travel"}>
                    <Field label={`Friction (${u.load})`} hint="While sliding"><Num ariaLabel={slides ? "Guide friction" : "Output friction"} value={drive.friction} min={0} onChange={(v) => setDrive({ ...drive, friction: v })} /></Field>
                    <Field label={`Breakaway (${u.load})`} hint="Empty: the same"><input className="input num" type="number" min={0} step="any" value={drive.static_friction ?? ""} aria-label="Breakaway friction"
                      onChange={(e) => setDrive({ ...drive, static_friction: e.target.value === "" ? null : Math.max(0, Number(e.target.value)) })} /></Field>
                    <Field label={`Viscous damping (${u.damping})`} wide><Num value={drive.damping} min={0} onChange={(v) => setDrive({ ...drive, damping: v })} /></Field>
                    {slides ? <Field label="Guide friction coefficient" hint="0.003 for ball rails, about 0.1 for plain bushings" wide><Num value={drive.bearing_friction_arm ?? 0} min={0} onChange={(v) => setDrive({ ...drive, bearing_friction_arm: v })} /></Field>
                      : <Field label="Bearing friction arm (mm)" hint="Friction coefficient × bore radius: grows with the radial load" wide><Num value={(drive.bearing_friction_arm ?? 0) * 1e3} min={0} onChange={(v) => setDrive({ ...drive, bearing_friction_arm: v / 1e3 })} /></Field>}
                    {drive.static_friction != null && <Field label={`Stribeck speed (${u.siSpeed})`} wide><Num value={drive.stribeck_velocity ?? 0.01} min={1e-6} onChange={(v) => setDrive({ ...drive, stribeck_velocity: v })} /></Field>}
                    <label className="check wide"><input type="checkbox" checked={!!drive.limits}
                      onChange={(e) => setDrive({ ...drive, limits: e.target.checked ? (jointOf(md, active ?? "").range ?? (slides ? [0, 0.2] : [-Math.PI / 2, Math.PI / 2])) : null })} /><span>End stops</span></label>
                    {drive.limits && <>
                      <Field label={`From (${posUnit === "°" ? "deg" : posUnit})`}><Num ariaLabel="Lower stop" value={shown(drive.limits[0], pos)} onChange={(v) => setDrive({ ...drive, limits: [v / pos, drive.limits![1]] })} /></Field>
                      <Field label={`To (${posUnit === "°" ? "deg" : posUnit})`}><Num ariaLabel="Upper stop" value={shown(drive.limits[1], pos)} onChange={(v) => setDrive({ ...drive, limits: [drive.limits![0], v / pos] })} /></Field></>}
                  </Station>
                </div>
                <div className="col" style={{ gap: 8, marginTop: 14 }}>
                  {drive.limits && drive.limits[0] >= drive.limits[1] && <Alert kind="bad">The lower end stop must be below the upper one.</Alert>}
                  {drive.static_friction != null && drive.static_friction < drive.friction && <Alert kind="warn">Breakaway friction below the sliding friction is raised to it in the simulation.</Alert>}
                  {checks("mechanics").filter((k) => active && k.message.startsWith(`${active}:`)).map((k) => <Alert key={k.message} kind={k.status === "warning" ? "warn" : "info"}>In the saved model: {k.message.slice(active!.length + 2)}.</Alert>)}
                </div>
              </Panel>)}
            {drive && task && (
              <Panel title="Run the nominal machine" actions={dirty && <span className="small muted">Uses your unsaved edits</span>}>
                <div className="task-run">
                  <div className="col stay"><TaskEditor task={task} joints={joints} onChange={setTask} />
                    <button className="btn primary" style={{ height: 38, justifyContent: "center" }} disabled={running} onClick={run}>{running ? "Simulating…" : "Run task"}</button></div>
                  <div className="col" style={{ gap: 14 }}>
                    {!result ? <Empty title="Not run yet">A run shows how the machine moves without any deviation: its motion, the torque it takes and the error that is left.</Empty>
                      : !result.valid ? <Alert kind="bad">This run is not valid: {result.message}</Alert> : (<>
                        {result.message && <Alert kind="info">{cap(result.message) as string}.</Alert>}
                        <div className="grid4">
                          {["backlash", "travel_backlash", "ee_error_max", "ee_rotation_error_max", "lost_motion", "travel_lost_motion", "frf_bandwidth", "frf_peak_frequency", "frf_gain_peak", "torque_utilisation_peak", "steps_lost", "stepper_load_angle_peak", "end_stop_hits", "current_peak", "copper_loss_mean", "winding_temperature_rise", "bearing_radial_load_max"].filter((k) => k in result.metrics).map((k) => (
                            <Stat key={k} label={metricLabel(k)} value={metricFmt(k, result.metrics[k])} sub={prev && k in prev.result.metrics ? `before: ${metricFmt(k, prev.result.metrics[k])}` : undefined} />))}
                        </div>
                        {task.type === "frequency_response" && (result.trace.frf_gain?.[0] ?? 1) < 0.5 && (
                          <Alert kind="warn">At the lowest frequency the output moves only {pct(result.trace.frf_gain[0])} of the command. The amplitude probably lies inside the backlash, with no load to hold a flank in contact. Increase it, or test at a pose where gravity loads the gearbox.</Alert>)}
                        {task.type === "frequency_response" && (result.metrics.frf_distortion_max ?? 0) > 0.1 && (result.trace.frf_gain?.[0] ?? 1) >= 0.5 && (
                          <Alert kind="warn">The output is not a clean sine: up to {pct(result.metrics.frf_distortion_max, 0)} of it is distortion from backlash, friction or saturation. Gain and phase describe only its fundamental at this amplitude.</Alert>)}
                        {task.type !== "frequency_response" && (result.metrics.saturated_fraction ?? 0) > 0.002 && (
                          <Alert kind="warn">{(result.metrics.motor_speed_ratio_peak ?? 0) >= 0.995
                            ? `The motor ran at its top speed and could not follow the command during ${metricFmt("saturated_fraction", result.metrics.saturated_fraction)} of the run. Allow more time, or use a faster motor or a ${slides ? "longer travel per turn" : "lower ratio"}.`
                            : `The motor was at its torque limit during ${metricFmt("saturated_fraction", result.metrics.saturated_fraction)} of the run.`}</Alert>)}
                        {task.type === "frequency_response" && (result.metrics.saturated_fraction ?? 0) > 0 && (
                          <Alert kind="warn">The motor reached its torque limit during {metricFmt("saturated_fraction", result.metrics.saturated_fraction)} of the run, so the response is not linear at this amplitude. Reduce the amplitude or the highest frequency.</Alert>)}
                        {runLabel && <p className="note">This run: {runLabel}.{prev ? <> Dashed lines and earlier values: {prev.label}. <button className="linkish" onClick={() => setPrevious(null)}>Clear the comparison</button></> : " Change a parameter and run again to compare."}{" "}
                          <button className="linkish" onClick={() => downloadTrace(result, `${md.name.replace(/[^\w-]+/g, "_")}_${task.type}`)}>Save the traces as CSV</button></p>}
                        {result.motion?.t && task.type !== "frequency_response" && md.components.some((q) => q.mesh)
                          ? <MotionReplay model={md} run={result} prev={prev?.result} motion={result.motion} height={380} /> : <TraceCharts r={result} prev={prev?.result} />}
                      </>)}
                  </div>
                </div>
              </Panel>)}
            {drive && task && spec && active && <LoadsPanel key={md.id} modelId={modelId} task={task} drives={{ ...spec.drives, [active]: drive }} active={active} onPick={setJoint} onRatio={(v) => g({ ratio: v })} />}
            {drive && task && spec && active && task.type !== "frequency_response" && <HeatPanel key={`${md.id}${active}`} modelId={modelId} task={task} drives={{ ...spec.drives, [active]: drive }} active={active} />}
            <MechanismSummary model={md} onEdit={() => setRebuilding(true)} />
            <div className="grid2">
              {acting.length > 0 && <Panel title="Which tolerances act on this drive" flush><table className="grid"><tbody>{acting.map(([x, y], i) => <tr key={i}><td>{x}</td><td className="muted">on {y}</td></tr>)}</tbody></table></Panel>}
              {md.spec.assumptions.length > 0 && <Panel title="What is assumed"><ul className="notes">{md.spec.assumptions.map((x, i) => <li key={i}>{x}</li>)}<li>Rigid links, and a drive train with backlash, stiffness and friction. No tooth contact, no bending, no wear.</li></ul></Panel>}
            </div>
          </>)}
        </Screen>);
    }}</Load>
  );
}

/** How much of what the motor has a task takes: full at 100 %. */
const Share = ({ v }: { v: number | null }) => v === null ? <Badge kind="bad" title="The motor has no torque left at the speed the task asks for">too fast</Badge>
  : <span className={`share ${v > 1 ? "over" : v > 0.8 ? "near" : ""}`}><span>{pct(v, 0)}</span><i><b style={{ width: `${Math.min(100, 100 * v)}%` }} /></i></span>;

/** What the task asks of every joint, worked out without a simulation, and how much of it the motors have. */
function LoadsPanel({ modelId, task, drives, active, onPick, onRatio }: { modelId: string; task: Task; drives: Record<string, Drive>; active: string; onPick: (j: string) => void; onRatio: (v: number) => void }) {
  const key = JSON.stringify([task, drives]);
  const [asked, setAsked] = useState(key);
  useEffect(() => { const t = window.setTimeout(() => setAsked(key), 400); return () => window.clearTimeout(t); }, [key]);
  const state = useAsync(() => { const [t, d] = JSON.parse(asked) as [Task, Record<string, Drive>]; return api.taskLoads(modelId, t, d); }, [modelId, asked]);
  const own = state.data?.joints.find((r) => r.joint === active);
  const f3 = (v: number) => fmt(Math.abs(v) < 1e-9 ? 0 : v, 3); // rounding noise of a joint that carries nothing
  const range = (r: [number | null, number | null] | null | undefined) => !r ? "none" : r[0] === null ? (r[1] === null ? "any" : `up to ${fmt(r[1], 3)}`) : r[1] === null ? `from ${fmt(r[0], 3)}` : `${fmt(r[0], 3)} to ${fmt(r[1], 3)}`;
  return (
    <Panel title="What this task asks of the drives" flush foot="Worked out for rigid links that follow the command exactly, with friction and losses as in the simulation. The shares are of what the motor has: its torque at that speed, its continuous torque, its top speed.">
      {state.error ? <div style={{ padding: 12 }}><Alert kind="warn">The loads could not be worked out: {state.error}</Alert></div> : !state.data ? <div style={{ padding: 12 }}><Spinner label="Working out the loads" /></div> : <>
        <div className="table-wrap"><table className="grid"><thead><tr><th>Joint</th><th className="num">Peak load</th><th className="num">RMS load</th><th className="num">Peak speed</th><th className="num">Inertia at the joint</th>
          <th>Torque used</th><th>Continuous torque used</th><th>Speed used</th><th className="num">Ratio</th><th>Ratios that do</th></tr></thead><tbody>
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
