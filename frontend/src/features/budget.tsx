// What the error of one machine is made of: backlash, windup, friction, a joint axis that lies
// elsewhere. Every mechanism is taken out once, with all the others left in.
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { isActive, useAsync, useJob } from "../hooks/useAsync";
import { useModel } from "../hooks/useModel";
import { useTask } from "../hooks/useTask";
import { useApp } from "../stores/app";
import type { Budget, BudgetRow, Dict } from "../lib/types";
import { unitText, words } from "../lib/names";
import { Coming } from "../components/Sketch";
import { Alert, Empty, Field, NeedSelection, Panel, Screen, cap, fmt, metricFmt, metricLabel, metricUnit } from "../components/ui";
import { Left } from "../components/charts";
import { TASK_LABEL, TaskEditor, taskMetrics } from "../components/TaskEditor";
import { RunFoot } from "./analysis";

const label = (m: string) => cap(metricLabel(m)) as string;
/** "6.83 mrad dead band", with small lengths and angles in units one can read. */
const size = (m: { name: string; value: number; unit: string }) => { const [k, u] = ({ rad: [1e3, "mrad"], m: [1e6, "µm"] } as Record<string, [number, string]>)[m.unit] ?? [1, unitText(m.unit)]; return m.name === "loss under load" ? `${fmt(100 * m.value, 3)} % ${m.name}` : `${fmt(m.value * k, 4)} ${u} ${m.name}`.replace("  ", " "); };

export function BudgetScreen() {
  const { modelId, experimentId, scenarioId, notify, go } = useApp();
  const model = useModel();
  const { joints, task, setTask } = useTask(model.data);
  const [which, setWhich] = useState<"nominal" | "picked">("nominal");
  const picked = useAsync(which === "picked" && experimentId && scenarioId ? () => api.replay(experimentId, scenarioId) : null, [which, experimentId, scenarioId]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [out, setOut] = useState<Budget | null>(null);
  const [metric, setMetric] = useState("");
  const job = useJob(jobId, (j) => { const r = (j as unknown as { result?: Budget }).result; if (j.status === "failed") notify("error", j.error ?? "The budget failed"); else if (r) setOut(r); });
  useEffect(() => { setOut(null); setJobId(null); }, [modelId]);
  const full = out?.metrics;
  // results that a mechanism of the drive can change, the ones that the task is about first
  const metrics = useMemo(() => (full && out?.task ? [...new Set([...taskMetrics(out.task, joints), ...Object.keys(full).sort()])].filter((m) => m in full && Math.abs(full[m]) > 0) : []), [full, out, joints]);
  const m = metrics.includes(metric) ? metric : metrics[0] ?? "";
  if (!modelId) return <NeedSelection what="model" />;
  const [k, u] = metricUnit(m), of = (d: Dict | null | undefined) => (d && d[m] !== undefined ? d[m] * k : null);
  const now = of(full) ?? 0;
  const span = (d: Dict<[number, number]> | null | undefined): [number, number] | null => (d?.[m] ? [d[m][0] * k, d[m][1] * k] : null);
  const spread = span(out?.range?.metrics), loose = !!spread && spread[1] - spread[0] > 0.25 * Math.max(now, spread[1]);
  const better = m.startsWith("min_") ? -1 : 1;
  const rows = [...(out?.mechanisms ?? [])].sort((x, y) => better * ((of(x.without) ?? Infinity) - (of(y.without) ?? Infinity)));
  const each = [...(out?.joints ?? [])].sort((x, y) => better * ((of(x.without) ?? Infinity) - (of(y.without) ?? Infinity)));
  const top: BudgetRow | undefined = rows[0], gain = top && now ? 1 - (of(top.without) ?? now) / now : 0;
  const run = async () => { if (!task) return; try { setJobId((await api.budget(modelId, task, which === "picked" ? picked.data?.stored.values ?? {} : {})).id); } catch (e) { notify("error", (e as Error).message); } };
  const busy = isActive(job);
  const title = !full ? "What the error is made of" : !top || gain < 0.1 ? `No single mechanism makes the ${metricLabel(m)}` : `Without ${top.title.toLowerCase()} the ${metricLabel(m)} would be ${metricFmt(m, top.without?.[m])} instead of ${metricFmt(m, full[m])}`;
  return (
    <Screen title={title} about={full ? <>{Object.keys(out!.values ?? {}).length ? `Assembly ${scenarioId}. ` : "The nominal design. "}{out!.task && `${TASK_LABEL[out!.task.type]}. `}With an ideal drive train {metricFmt(m, out!.ideal?.[m])} would be left, from the controller and the motor.</>
      : "Runs one task again and again, each time with one mechanism taken out: backlash, windup, friction, the position of the axis. It shows which one is worth your money, and which is not."}
      actions={full && <Field label="Result to split up"><div style={{ width: 250 }}><select value={m} onChange={(e) => setMetric(e.target.value)} aria-label="Result to split up">{metrics.map((x) => <option key={x} value={x}>{label(x)}</option>)}</select></div></Field>}
      leftWidth={340} left={<>
        <Panel title="What the machine does">{task ? <TaskEditor task={task} joints={joints} onChange={setTask} /> : <Empty title="No joint is driven" action={<button className="btn" onClick={() => go("mechanics")}>Open the mechanical model</button>}>Add a drive to a joint first.</Empty>}</Panel>
        <Panel title="Which machine"><select value={which} onChange={(e) => setWhich(e.target.value as typeof which)} aria-label="Which machine"><option value="nominal">The nominal design</option>{experimentId && scenarioId && <option value="picked">Assembly {scenarioId}</option>}</select>
          <p className="note">{experimentId && scenarioId ? "Or the assembly chosen last under Results." : "Choose an assembly under Results to take that one instead."}</p></Panel></>}
      leftFoot={<RunFoot a={{ job, busy, cancel: () => { if (jobId) void api.cancelJob(jobId); } }} text="Split up the error" disabled={!task || (which === "picked" && !picked.data)} onRun={() => void run()} />}>
      {!full ? !busy && <Coming title={out ? "No budget" : "Not computed yet"} kind="split" sees="the error that is left when backlash, windup, friction or the axis is taken out">{out?.notes.join(" ") || "Choose a task on the left and split up its error. It takes a few seconds."}</Coming> : (<>
        {out!.notes.map((n) => <Alert key={n} kind="warn">{cap(n)}</Alert>)}
        {loose && <Alert kind="warn">This error hangs on the pace of the move: it lies between {metricFmt(m, out!.range!.metrics![m][0])} and {metricFmt(m, out!.range!.metrics![m][1])} when the move is up to a tenth slower or faster. That happens where gravity does not hold the gears on one side. The bars are the middle of {out!.runs} runs; only a cure whose whole range is small will help. {experimentId && <>The safer guide counts many assemblies: <button className="linkish" onClick={() => go("sensitivity")}>Sensitivity</button>, By mechanism.</>}</Alert>}
        <Panel title={`${label(m)} without each mechanism`}>
          <Left rows={rows.map((r) => ({ name: r.title, left: of(r.without), alone: of(r.alone), span: span(r.range.without) }))} full={now} fullSpan={spread} unit={u} label={label(m)} />
          <p className="note">The parts need not add up. Friction, for one, only makes lost motion together with windup or backlash, so curing either takes its share away. Windup is cut to a tenth, by a gearbox ten times as stiff.</p></Panel>
        {each.length > 0 && <Panel title={`${label(m)} with one joint ideal`}><Left rows={each.map((r) => ({ name: r.joint, left: of(r.without), alone: of(r.alone), span: span(r.range.without) }))} full={now} fullSpan={spread} unit={u} label={label(m)} /></Panel>}
        <Panel title="How much of each there is"><div className="table-wrap"><table className="grid"><thead><tr><th>Mechanism</th><th>In this machine</th><th className="num">Left without it</th><th className="num">Alone</th><th>What helps</th></tr></thead><tbody>
          {rows.map((r) => <tr key={r.key}><td><b style={{ fontWeight: 600 }}>{r.title}</b></td><td>{Object.entries(r.joints).map(([j, ms]) => <div key={j}>{Object.keys(r.joints).length > 1 && <span className="muted">{words(j)}: </span>}{ms.map(size).join(", ")}</div>)}</td>
            <td className="num">{metricFmt(m, r.without?.[m])}</td><td className="num">{metricFmt(m, r.alone?.[m])}</td><td className="muted">{cap(r.cure)}</td></tr>)}</tbody></table></div></Panel>
      </>)}
    </Screen>
  );
}
