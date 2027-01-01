import { useEffect, useRef, useState } from "react";
import { Trash2, Upload } from "lucide-react";
import { api } from "../lib/api";
import { isActive, useAsync, useJob } from "../hooks/useAsync";
import { useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Series } from "../lib/types";
import { words } from "../lib/names";
import { Coming } from "../components/Sketch";
import { Alert, Badge, Empty, Field, Load, NeedSelection, Num, Panel, Screen, cap, fmt, Spinner } from "../components/ui";
import { Lines } from "../components/charts";
import { TaskEditor } from "../components/TaskEditor";
import { useTask } from "../hooks/useTask";
import { RunFoot } from "./analysis";

const TORQUE = { motor_torque: { label: "Motor torque", units: ["N*m", "mN*m"] } };
const TURNING: Record<string, { label: string; units: string[] }> = {
  output_angle: { label: "Output angle", units: ["rad", "deg"] },
  motor_angle: { label: "Motor angle (referred to output)", units: ["rad", "deg"] },
  ...TORQUE,
  output_velocity: { label: "Output velocity", units: ["rad/s", "deg/s"] },
};
const SLIDING: Record<string, { label: string; units: string[] }> = {
  output_position: { label: "Carriage position", units: ["mm", "m", "um", "in"] },
  motor_position: { label: "Motor position (as travel)", units: ["mm", "m", "um", "in"] },
  ...TORQUE,
  output_speed: { label: "Carriage speed", units: ["mm/s", "m/s"] },
};
const SIGNALS = { ...TURNING, ...SLIDING };
const TURNING_PARAMS: Record<string, [number, number, string]> = {
  backlash: [0, 0.03, "rad"], stiffness: [100, 20000, "N·m/rad"], friction: [0, 1, "N·m"], efficiency: [0.4, 1, "–"],
  damping: [0, 1, "N·m·s/rad"], zero_offset: [-0.05, 0.05, "rad"],
};
const SLIDING_PARAMS: Record<string, [number, number, string]> = {
  backlash: [0, 1e-4, "m"], lead_error: [-5e-4, 5e-4, "m/m"], periodic_error: [0, 2e-5, "m"], stiffness: [1e6, 1e8, "N/m"],
  friction: [0, 100, "N"], efficiency: [0.4, 1, "–"], damping: [0, 1000, "N·s/m"], zero_offset: [-1e-3, 1e-3, "m"],
};
interface Param { name: string; lower: number; upper: number }
/** What a signal is shown in; the API carries SI. */
const SHOWN = (signal: string): [number, string] => (/angle/.test(signal) ? [1e3, "mrad"] : /position/.test(signal) ? [1e6, "µm"] : /torque/.test(signal) ? [1, "N·m"] : /velocity/.test(signal) ? [1, "rad/s"] : [1e3, "mm/s"]);
const VERDICT: Record<string, string> = { holdout_consistent: "The fitted model also predicts the recording it has not seen", holdout_degraded: "The fitted model does not predict the recording it has not seen", };

export function CalibrationScreen() {
  const { projectId, modelId, notify } = useApp();
  const model = useModel();
  const files = useAsync(projectId ? () => api.measurements(projectId) : null, [projectId]);
  const stored = useAsync(modelId ? () => api.calibration(modelId) : null, [modelId]);
  const input = useRef<HTMLInputElement>(null);
  const [calFile, setCalFile] = useState("");
  const [holdFile, setHoldFile] = useState("");
  const [timeColumn, setTimeColumn] = useState("");
  const [timeUnit, setTimeUnit] = useState("s");
  const [mapping, setMapping] = useState<Record<string, { column: string; unit: string }>>({});
  const { joints, task, setTask } = useTask(model.data);
  const [recorded, setRecorded] = useState<string | null>(null);
  const joint = joints.find((j) => j.name === recorded) ?? joints.find((j) => task && "joint" in task && j.name === task.joint) ?? joints[0];
  const signals = joint?.slides ? SLIDING : TURNING, PARAMS = joint?.slides ? SLIDING_PARAMS : TURNING_PARAMS;
  const [edited, setEdited] = useState<{ slides: boolean; list: Param[] } | null>(null);
  // bounds in radians say nothing about a joint that slides
  const params = edited?.slides === !!joint?.slides ? edited.list : [{ name: "backlash", lower: 0, upper: PARAMS.backlash[1] }];
  const setParams = (list: Param[]) => setEdited({ slides: !!joint?.slides, list });
  const used = Object.fromEntries(Object.entries(mapping).filter(([k]) => k in signals));
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId, (j) => { if (j.status === "failed") notify("error", j.error ?? "Calibration failed"); stored.reload(); });
  const driven = Object.keys(model.data?.spec.drives ?? {});
  const preview = files.data?.find((f) => f.file === calFile) ?? null;
  useEffect(() => { if (preview && !preview.columns.includes(timeColumn)) setTimeColumn(preview.columns[0] ?? ""); }, [preview, timeColumn]);
  if (!projectId || !modelId) return <NeedSelection what="model" />;

  const upload = async (list: FileList | null) => {
    if (!list) return;
    try { for (const f of Array.from(list)) await api.importMeasurement(projectId, f); notify("ok", "Measurement file imported"); files.reload(); }
    catch (e) { notify("error", (e as Error).message); }
  };
  const ready = calFile && timeColumn && Object.keys(used).length > 0 && params.length > 0 && task && driven.length > 0
    && params.every((p) => p.upper > p.lower) && holdFile !== calFile;
  const run = async () => {
    if (!task) return;
    try {
      const j = await api.calibrate({ model_id: modelId, calibration_file: calFile, holdout_file: holdFile || null,
        config: { task, time_column: timeColumn, time_unit: timeUnit, signals: used, joint: joint?.name ?? null, parameters: params.map((p) => ({ joint: joint?.name ?? driven[0], ...p })) } });
      setJobId(j.id);
    } catch (e) { notify("error", (e as Error).message); }
  };
  const r = stored.data?.result ?? null;

  const errs = r ? Object.keys(r.holdout.errors) : [], lead = errs[0];
  const [lk, lu] = SHOWN(lead ?? "");
  const mean = (v: number[]) => v.reduce((x, y) => x + y, 0) / (v.length || 1);
  return (
    <Screen title={!r ? "Fit the model to a recording" : `${VERDICT[r.assessment] ?? words(r.assessment)}${lead ? `, within ${fmt(r.holdout.errors[lead].rmse * lk, 3)} ${lu}` : ""}`}
      about={r ? cap(r.statement) : "Finds the values of the drive that make the simulation follow a recording of a real joint. MotionProof brings no measurements of its own; what you see here comes from your files. How good the fit is, only a second recording can say."}
      actions={<><button className="btn" onClick={() => input.current?.click()}><Upload />Import measurement CSV</button><input ref={input} type="file" accept=".csv" multiple hidden onChange={(e) => void upload(e.target.files)} /></>}
      leftWidth={400} left={<>
        <Panel title="Recordings"><Load state={files}>{(list) => list.length === 0 ? <Empty title="No measurement files" action={<button className="btn primary" onClick={() => input.current?.click()}>Import a CSV</button>}>One row per sample, with a column for the time and one or more for signals.</Empty> : (
          <div className="col" style={{ gap: 14 }}>
            <Field label="Fit to"><select value={calFile} onChange={(e) => { setCalFile(e.target.value); setMapping({}); }}><option value="">Choose a file…</option>{list.map((f) => <option key={f.file} value={f.file}>{f.file} ({f.row_count} rows)</option>)}</select></Field>
            <Field label="Check on" hint={holdFile ? "A separate recording: independent evidence." : "Without a second recording, the last 30 % of the first one is held back. That is weaker evidence."}>
              <select value={holdFile} onChange={(e) => setHoldFile(e.target.value)}><option value="">The end of the same recording</option>{list.filter((f) => f.file !== calFile).map((f) => <option key={f.file} value={f.file}>{f.file} ({f.row_count} rows)</option>)}</select></Field></div>)}</Load></Panel>
        {preview && <Panel title="What the columns are">
          <div className="table-wrap" style={{ maxHeight: 130, marginBottom: 12 }}><table className="grid"><thead><tr>{preview.columns.map((c) => <th key={c} className="num">{c}</th>)}</tr></thead>
            <tbody>{preview.rows.slice(0, 3).map((row, i) => <tr key={i}>{row.map((v, j) => <td key={j} className="num">{v}</td>)}</tr>)}</tbody></table></div>
          <div className="form"><Field label="Time column"><select value={timeColumn} onChange={(e) => setTimeColumn(e.target.value)}>{preview.columns.map((c) => <option key={c}>{c}</option>)}</select></Field>
            <Field label="Time unit"><select value={timeUnit} onChange={(e) => setTimeUnit(e.target.value)}><option>s</option><option>ms</option></select></Field></div>
          <table className="grid" style={{ marginTop: 10 }}><thead><tr><th>Signal</th><th>Column</th><th>Unit</th></tr></thead><tbody>
            {Object.entries(signals).map(([key, s]) => { const m = mapping[key]; return (<tr key={key}><td className="mid">{s.label}</td>
              <td className="mid"><select value={m?.column ?? ""} aria-label={`${s.label} column`} onChange={(e) => { const next = { ...mapping }; if (e.target.value) next[key] = { column: e.target.value, unit: m?.unit ?? s.units[0] }; else delete next[key]; setMapping(next); }}>
                <option value="">Not recorded</option>{preview.columns.filter((c) => c !== timeColumn).map((c) => <option key={c}>{c}</option>)}</select></td>
              <td className="mid" style={{ width: 84 }}><select value={m?.unit ?? s.units[0]} disabled={!m} aria-label={`${s.label} unit`} onChange={(e) => m && setMapping({ ...mapping, [key]: { ...m, unit: e.target.value } })}>{s.units.map((x) => <option key={x}>{x}</option>)}</select></td></tr>); })}
          </tbody></table></Panel>}
        <Panel title="The move that was recorded">{task && driven.length > 0 ? <><TaskEditor task={task} joints={joints} onChange={setTask} />
          {joints.length > 1 && <Field label="Joint the signals were recorded on"><select value={joint?.name ?? ""} onChange={(e) => setRecorded(e.target.value)}>{joints.map((j) => <option key={j.name}>{j.name}</option>)}</select></Field>}</> : model.loading ? <Spinner /> : <Empty title="No driven joint">Set up the mechanical model first.</Empty>}
          <p className="note">It must be the same move, with the same timing.</p></Panel>
        <Panel title="What to find">
          <table className="grid"><thead><tr><th>Parameter</th><th className="num">At least</th><th className="num">At most</th><th><span className="sr-only">Details</span></th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
            {params.map((p, i) => { const upd = (x: Partial<Param>) => setParams(params.map((q, j) => (j === i ? { ...q, ...x } : q))); return (<tr key={i}>
              <td className="mid"><select value={p.name} style={{ minWidth: 112 }} aria-label="Parameter" onChange={(e) => upd({ name: e.target.value, lower: PARAMS[e.target.value][0], upper: PARAMS[e.target.value][1] })}>{Object.keys(PARAMS).map((k) => <option key={k} value={k}>{words(k)}</option>)}</select></td>
              <td className="mid"><Num value={p.lower} onChange={(v) => upd({ lower: v })} ariaLabel="Lower bound" /></td><td className="mid"><Num value={p.upper} onChange={(v) => upd({ upper: v })} ariaLabel="Upper bound" /></td>
              <td className="mid muted">{PARAMS[p.name][2]}</td><td className="mid"><button className="btn ghost small" aria-label={`Remove ${p.name.replace(/_/g, " ")}`} disabled={params.length === 1} onClick={() => setParams(params.filter((_, j) => j !== i))}><Trash2 /></button></td></tr>); })}
          </tbody></table>
          <button className="btn small" style={{ marginTop: 10 }} disabled={params.length >= Object.keys(PARAMS).length}
            onClick={() => { const free = Object.keys(PARAMS).find((k) => !params.some((p) => p.name === k)); if (free) setParams([...params, { name: free, lower: PARAMS[free][0], upper: PARAMS[free][1] }]); }}>Add parameter</button>
          {holdFile === calFile && calFile && <Alert kind="bad">The two recordings must be different files.</Alert>}</Panel></>}
      leftFoot={<RunFoot a={{ job, busy: isActive(job) }} text="Calibrate" disabled={!ready} onRun={() => void run()} />}>
      {!r ? !isActive(job) && <Coming title="Nothing fitted yet" kind="recording" sees="the recording and the fitted model on top of each other, and how sure every value is">Import a recording, say what its columns are, and choose what to find. A second recording tells how good the fit is.</Coming> : (<>
        <Panel title="What was found">
          <div className="table-wrap"><table className="grid" style={{ maxWidth: 860 }}><thead><tr><th>Parameter</th><th className="num">Value</th><th className="num">Standard error</th><th className="num">Searched between</th></tr></thead><tbody>
            {r.parameters.map((p) => { const unit = PARAMS[p.name]?.[2] ?? ""; return <tr key={p.name}><td>{words(p.name)} of {p.joint} {p.at_bound && <Badge kind="warn">at the edge of the range</Badge>}</td><td className="num"><b>{fmt(p.estimate, 4)}</b> {unit}</td><td className="num">{p.std_error == null ? "cannot be told" : `${fmt(p.std_error, 2)} ${unit}`}</td><td className="num muted">{fmt(p.lower)} and {fmt(p.upper)}</td></tr>; })}
          </tbody></table></div>
          {r.warnings.length > 0 ? <div className="col" style={{ gap: 8, marginTop: 12 }}>{r.warnings.map((w, i) => <Alert key={i} kind="warn">{cap(w)}</Alert>)}</div> : <p className="note">The recording tells these values apart: no warning about that. {r.solver.evaluations} simulations.</p>}</Panel>
        <Panel title="How far off the model is">
          <div className="table-wrap"><table className="grid" style={{ maxWidth: 860 }}><thead><tr><th>Signal</th><th className="num">Fitted recording, RMS</th><th className="num">Unseen recording, RMS</th><th className="num">Mean</th><th className="num">Largest</th><th className="num">Worse by</th></tr></thead><tbody>
            {errs.map((s) => { const [k, u] = SHOWN(s), h = r.holdout.errors[s]; return <tr key={s}><td>{SIGNALS[s]?.label ?? words(s)}</td><td className="num">{fmt(r.calibration.errors[s].rmse * k, 3)} {u}</td><td className="num"><b>{fmt(h.rmse * k, 3)}</b> {u}</td>
              <td className="num">{fmt(h.mae * k, 3)} {u}</td><td className="num">{fmt(h.max_abs * k, 3)} {u}</td><td className={`num ${r.holdout.rmse_ratio[s] > 2 ? "neg" : ""}`}>{fmt(r.holdout.rmse_ratio[s], 2)} ×</td></tr>; })}
          </tbody></table></div>
          <p className="note">Fitted to {r.calibration.name} ({r.calibration.samples} samples). Checked on {r.holdout.name} ({r.holdout.samples} samples, {words(r.holdout.split).toLowerCase()}).</p></Panel>
        {Object.keys(r.holdout.signals).map((s) => { const [k, u] = SHOWN(s);
          const row = (set: Series) => { const off = mean(set.signals[s].residual); return set.time.map((t, i) => ({ t, measured: set.signals[s].measured[i], predicted: set.signals[s].predicted[i], residual: set.signals[s].residual[i] * k, off })); }; const unit = /angle/.test(s) ? "rad" : /position/.test(s) ? "m" : u; return (
          <Panel key={s} title={SIGNALS[s]?.label ?? words(s)}>
            <div className="grid2">{([["Fitted recording", r.calibration], ["Unseen recording", r.holdout]] as [string, Series][]).map(([name, set]) => <div key={name}><h3>{name}</h3>
              <Lines data={row(set)} x="t" xLabel="Time, s" yLabel={unit} series={[{ key: "predicted", name: "model" }, { key: "measured", name: "measured", color: "var(--data-2)" }]} height={220} />
              <h4 style={{ marginTop: 10 }}>Model minus measured</h4><Lines data={row(set)} x="t" xLabel="Time, s" yLabel={u} series={[{ key: "residual", name: "model minus measured" }]} height={150} /></div>)}</div>
          </Panel>); })}
      </>)}
    </Screen>
  );
}
