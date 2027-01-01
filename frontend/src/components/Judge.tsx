// The same assemblies against other requirements: nothing is simulated again.
import { useState } from "react";
import { Trash2 } from "lucide-react";
import { api } from "../lib/api";
import type { Constraint } from "../lib/types";
import { useApp } from "../stores/app";
import { nameOf } from "../lib/names";
import { Field, MetricNum, Modal, cap, metricLabel, metricUnit } from "./ui";

export function Judge({ id, name, constraints, metrics, onClose }: { id: string; name: string; constraints: Constraint[]; /** what the run stored */ metrics: string[]; onClose: () => void }) {
  const { notify, setExperiment } = useApp();
  const [list, setList] = useState(constraints);
  const [title, setTitle] = useState(`${name}, other requirements`), [busy, setBusy] = useState(false);
  const ok = title.trim() !== "" && list.every((c) => Number.isFinite(c.limit)) && JSON.stringify(list) !== JSON.stringify(constraints);
  const set = (i: number, c: Partial<Constraint>) => setList(list.map((x, j) => (j === i ? { ...x, ...c } : x)));
  const add = (metric: string) => { let n = metric, i = 2; while (list.some((c) => c.name === n)) n = `${metric} ${i++}`; setList([...list, { name: n, metric, op: "<=", limit: NaN }]); };
  const go = async () => {
    setBusy(true);
    try { const e = await api.judge(id, list, title.trim()); setExperiment(e.id); notify("ok", "Judged again. The first experiment stays as it is."); onClose(); }
    catch (e) { notify("error", (e as Error).message); setBusy(false); }
  };
  return (
    <Modal title="Other requirements" onClose={onClose} wide foot={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={!ok || busy} onClick={() => void go()}>Judge again</button></>}>
      <div className="col" style={{ gap: 16 }}>
        <p className="note">Every result is stored with its assembly, so other limits need no new simulation. This makes a second experiment with the same assemblies.</p>
        <div className="table-wrap"><table className="grid"><thead><tr><th>Requirement</th><th><span className="sr-only">Direction</span></th><th className="num">Limit</th><th><span className="sr-only">Unit</span></th><th><span className="sr-only">Remove</span></th></tr></thead><tbody>
          {list.map((c, i) => <tr key={c.name}><td>{nameOf(c.name)}<small>{cap(metricLabel(c.metric)) as string}</small></td>
            <td className="mid" style={{ width: 120 }}><select value={c.op} aria-label={`Direction of ${nameOf(c.name)}`} onChange={(e) => set(i, { op: e.target.value as Constraint["op"] })}><option value="<=">at most</option><option value=">=">at least</option></select></td>
            <td className="mid" style={{ width: 130 }}><MetricNum metric={c.metric} value={c.limit} onChange={(limit) => set(i, { limit })} ariaLabel={`Limit of ${nameOf(c.name)}`} /></td><td className="mid muted">{metricUnit(c.metric)[1]}</td>
            <td className="mid"><button className="btn ghost small" aria-label={`Remove ${nameOf(c.name)}`} onClick={() => setList(list.filter((_, j) => j !== i))}><Trash2 /></button></td></tr>)}</tbody></table></div>
        <select style={{ width: 300 }} value="" aria-label="Add a requirement" onChange={(e) => { if (e.target.value) add(e.target.value); }}><option value="">Add a requirement…</option>{metrics.map((m) => <option key={m} value={m}>{cap(metricLabel(m)) as string}</option>)}</select>
        <Field label="Name of the new experiment"><input className="input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} /></Field>
      </div>
    </Modal>);
}
