import { shown, sweepRange, unitsOf, type Joint } from "../lib/joints";
import type { Dict, Task } from "../lib/types";
import { Field, Num, fmt } from "./ui";

export const TASK_LABEL: Record<Task["type"], string> = {
  point_to_point: "Point-to-point move", reversal: "Joint reversal (lost motion)", static_hold: "Static payload hold",
  repeat_cycles: "Repeated cycles (repeatability)", workspace_sweep: "Workspace sweep",
  frequency_response: "Frequency response (stepped sine)",
};
const TASK_METRICS: Record<Task["type"], string[]> = {
  point_to_point: ["ee_error_final", "angle_error_final", "tracking_error_max", "torque_utilisation_peak"],
  reversal: ["direction_error_ee", "lost_motion", "ee_error_max", "torque_utilisation_peak"],
  static_hold: ["ee_error_final", "angle_error_final", "torque_utilisation_peak", "torque_rms_ratio"],
  repeat_cycles: ["repeatability", "ee_error_max", "torque_rms_ratio"],
  workspace_sweep: ["ee_error_max", "ee_error_rms", "torque_utilisation_peak"],
  frequency_response: ["frf_bandwidth", "frf_gain_peak", "frf_peak_frequency", "frf_distortion_max", "torque_utilisation_peak"],
};
/** The usual metrics of a task. A joint that slides reports lengths under names of their own. */
export function taskMetrics(task: Task, joints: Joint[]): string[] {
  const about = "joint" in task ? joints.filter((j) => j.name === task.joint) : joints;
  const slides = about.some((j) => j.slides), turns = about.some((j) => !j.slides) || about.length === 0;
  const turned = joints.length > 1; // the direction of the tool; with one joint that is the joint's own error
  return TASK_METRICS[task.type].flatMap((m) => (m === "ee_error_final" && turned ? [m, "ee_rotation_error_final"] : m === "ee_error_max" && turned && task.type !== "static_hold" ? [m, "ee_rotation_error_max"] : !["angle_error_final", "tracking_error_max", "lost_motion"].includes(m) ? [m]
    : [...(turns ? [m] : []), ...(slides ? [m.startsWith("angle_") ? "travel_error_final" : `travel_${m}`] : [])]));
}

const DEG = Math.PI / 180;
/** Somewhere sensible for a joint to be: within its travel, and in its own unit. */
function spots(j: Joint | undefined): { rest: number; work: number; swing: number; fine: number } {
  const slides = j?.slides ?? false;
  const [lo, hi] = j?.range ?? (slides ? [0, 0.2] : [-Math.PI, Math.PI]);
  const inside = (v: number, room = 0) => (hi - lo <= 2 * room ? (lo + hi) / 2 : Math.min(Math.max(v, lo + room), hi - room));
  const swing = Math.min(slides ? 0.02 : 10 * DEG, (hi - lo) / 4);
  // tenths of a millimetre or whole degrees, but never past an end of the travel
  const tidy = (v: number, room = 0) => (slides ? Number(v.toFixed(4)) : [Math.round, Math.floor, Math.ceil].map((f) => f(v / DEG) * DEG).find((x) => x >= lo + room && x <= hi - room) ?? v);
  return { rest: tidy(inside(0)), work: slides ? tidy(lo + (hi - lo) / 2) : tidy(inside(Math.PI / 2, swing), swing), swing: slides ? tidy(swing) : swing, fine: slides ? 2e-4 : 0.1 * DEG };
}

/** Where every joint may rest: zero, or the end of its travel nearest to it. */
export const restPose = (joints: Joint[]): Dict => Object.fromEntries(joints.map((q) => [q.name, spots(q).rest]));

/** One box per joint, in degrees or millimetres; the values are SI. */
export function PoseFields({ joints, value, onChange }: { joints: Joint[]; value: Dict; onChange: (v: Dict) => void }) {
  return <>{joints.map((j) => { const [k, u] = unitsOf(j.slides).position; return (
    <Field key={j.name} label={`Pose · ${j.name} (${u === "°" ? "deg" : u})`}><Num value={shown(value[j.name] ?? 0, k)} onChange={(v) => onChange({ ...value, [j.name]: v / k })} /></Field>); })}</>;
}

export function defaultTask(type: Task["type"], joints: Joint[], joint?: string): Task {
  const j = joints.find((q) => q.name === joint) ?? joints[0];
  const n = j?.name ?? "";
  const s = spots(j);
  const [lo, hi] = sweepRange(j);
  // the other joints rest where they may be, so that every pose is one the machine can take
  const rest: Dict = Object.fromEntries(joints.filter((q) => q.name !== n).map((q) => [q.name, spots(q).rest]));
  const at = (v: number): Dict => ({ ...rest, [n]: v });
  const far = j?.slides || j?.range ? s.work : 60 * DEG;
  switch (type) {
    case "point_to_point": return { type, start: at(s.rest), target: at(far), duration: 1.0, settle: 0.4, payload_mass: 0.2 };
    case "reversal": return { type, target: at(s.work), joint: n, excursion: s.swing, move_time: 0.6, settle: 0.4, payload_mass: 0.2 };
    case "static_hold": return { type, pose: at(s.rest), duration: 0.6, payload_mass: 0.2 };
    case "repeat_cycles": return { type, a: at(s.rest), b: at(far), cycles: 3, move_time: 0.8, settle: 0.3, payload_mass: 0.2 };
    case "frequency_response": return { type, pose: at(j?.slides ? s.work : s.rest), joint: n, amplitude: s.fine, frequencies: [1, 2, 4, 8, 16, 32], cycles: 12, payload_mass: 0.2 };
    case "workspace_sweep": return { type, poses: (j?.slides || j?.range ? [0.1, 0.4, 0.7, 0.9].map((q) => (j.slides ? Number((lo + q * (hi - lo)).toFixed(4)) : Math.round((lo + q * (hi - lo)) / DEG) * DEG)) : [-45 * DEG, 0, 45 * DEG, 90 * DEG]).map(at),
      move_time: 0.8, settle: 0.3, payload_mass: 0.2 };
  }
}

/** For an input box. 1.5708 rad is meant as 90 degrees and not as 90.0002. */
const even = (x: number): number => { const near = Math.round(x * 10) / 10; return Math.abs(x - near) < 5e-4 ? near : Number(x.toFixed(4)); };

export function TaskEditor({ task, joints, onChange }: { task: Task; joints: Joint[]; onChange: (t: Task) => void }) {
  const about = "joint" in task ? task.joint : "";
  const position = (label: string, joint: string, value: number, set: (v: number) => void) => {
    const [k, u] = unitsOf(joints.find((j) => j.name === joint)?.slides ?? false).position;
    return <Field label={`${label} (${u === "°" ? "deg" : u})`} key={label}><Num value={Number.isFinite(value) ? even(value * k) : NaN} onChange={(v) => set(v / k)} /></Field>;
  };
  /** One field per joint; with a single joint the label names the pose only when it has to. */
  const pose = (label: string, value: Dict, set: (v: Dict) => void, only?: (j: Joint) => boolean) =>
    joints.filter((j) => !only || only(j)).map((j) => position(`${label} · ${j.name}`, j.name, value[j.name] ?? 0, (v) => set({ ...value, [j.name]: v })));
  const time = (label: string, value: number | undefined, key: string) => (
    <Field label={`${label} (s)`} key={key}><Num value={value ?? NaN} min={0.05} onChange={(v) => onChange({ ...task, [key]: v } as Task)} /></Field>);
  const pick = (value: string) => (
    // another joint may turn where this one slides: take a pose and a swing that suit it
    <Field label="Joint"><select value={value} onChange={(e) => onChange({ ...defaultTask(task.type, joints, e.target.value), payload_mass: task.payload_mass })}>{joints.map((j) => <option key={j.name}>{j.name}</option>)}</select></Field>);
  const others = (j: Joint) => j.name !== about;
  const sweep = (j: Joint) => { const [k, u] = unitsOf(j.slides).position; return (
    <Field key={j.name} label={`Poses · ${j.name} (${u === "°" ? "deg" : u}, comma-separated)`} wide>
      <input className="input mono" defaultValue={task.type === "workspace_sweep" ? task.poses.map((p) => shown(p[j.name] ?? 0, k)).map((v) => Number(v.toFixed(4))).join(", ") : ""}
        onBlur={(e) => { if (task.type !== "workspace_sweep") return;
          const vals = e.target.value.split(/[,\s]+/).filter(Boolean).map(Number).filter(Number.isFinite);
          // a joint with fewer values stays at its last one
          const n = Math.max(vals.length, joints.length > 1 ? task.poses.length : 0);
          if (vals.length >= 1 && n >= 2) onChange({ ...task, poses: Array.from({ length: n }, (_, i) => ({ ...(task.poses[i] ?? task.poses[task.poses.length - 1]), [j.name]: vals[Math.min(i, vals.length - 1)] / k })) }); }} /></Field>); };
  return (
    <div className="form">
      <Field label="Task" wide>
        <select value={task.type} onChange={(e) => onChange(defaultTask(e.target.value as Task["type"], joints, about || undefined))}>
          {(Object.keys(TASK_LABEL) as Task["type"][]).map((t) => <option key={t} value={t}>{TASK_LABEL[t]}</option>)}
        </select></Field>
      {task.type === "point_to_point" && <>
        {pose("start", task.start, (v) => onChange({ ...task, start: v }))}
        {pose("target", task.target, (v) => onChange({ ...task, target: v }))}
        {time("Move duration", task.duration, "duration")}{time("Settle time", task.settle, "settle")}</>}
      {task.type === "reversal" && <>
        {pick(task.joint)}
        {position("Target", task.joint, task.target[task.joint] ?? 0, (v) => onChange({ ...task, target: { ...task.target, [task.joint]: v } }))}
        {position("Excursion", task.joint, task.excursion ?? 0.2, (v) => onChange({ ...task, excursion: v }))}
        {pose("Held", task.target, (v) => onChange({ ...task, target: v }), others)}
        {time("Move time", task.move_time, "move_time")}{time("Settle time", task.settle, "settle")}</>}
      {task.type === "static_hold" && <>
        {pose("pose", task.pose, (v) => onChange({ ...task, pose: v }))}
        {time("Hold duration", task.duration, "duration")}</>}
      {task.type === "repeat_cycles" && <>
        {pose("A", task.a, (v) => onChange({ ...task, a: v }))}
        {pose("B", task.b, (v) => onChange({ ...task, b: v }))}
        <Field label="Cycles"><Num value={task.cycles ?? 3} min={1} max={50} step={1} onChange={(v) => onChange({ ...task, cycles: v })} /></Field>
        {time("Move time", task.move_time, "move_time")}</>}
      {task.type === "workspace_sweep" && <>
        {joints.map(sweep)}
        {time("Move time", task.move_time, "move_time")}{time("Settle time", task.settle, "settle")}</>}
      {task.type === "frequency_response" && <>
        {pick(task.joint)}
        {position("Centre pose", task.joint, task.pose[task.joint] ?? 0, (v) => onChange({ ...task, pose: { ...task.pose, [task.joint]: v } }))}
        {position("Amplitude", task.joint, task.amplitude ?? 0.005, (v) => onChange({ ...task, amplitude: v }))}
        {pose("Held", task.pose, (v) => onChange({ ...task, pose: v }), others)}
        <Field label="Cycles per frequency" hint="The second half is fitted; more cycles for lightly damped resonances">
          <Num value={task.cycles ?? 12} min={4} max={60} step={1} onChange={(v) => onChange({ ...task, cycles: Math.round(v) })} /></Field>
        <Field label="Frequencies (Hz, increasing)" wide
          hint={`${fmt((task.frequencies ?? []).reduce((a, f) => a + (task.cycles ?? 12) / f, 0) + 0.45, 3)} s of simulated time; the lowest frequency costs the most`}>
          <input className="input mono" key={task.joint} defaultValue={(task.frequencies ?? []).join(", ")}
            onBlur={(e) => { const vals = e.target.value.split(/[,\s]+/).filter(Boolean).map(Number).filter((v) => Number.isFinite(v) && v > 0);
              const inc = [...new Set(vals)].sort((a, b) => a - b); if (inc.length >= 2) onChange({ ...task, frequencies: inc }); }} /></Field></>}
      <Field label="Payload at the end effector (kg)"><Num value={task.payload_mass ?? 0} min={0} onChange={(v) => onChange({ ...task, payload_mass: v } as Task)} /></Field>
    </div>
  );
}
