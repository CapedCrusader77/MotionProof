// What one could write on a data sheet: the value that a share of all machines keeps.
import { useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { nameOf } from "../lib/names";
import { Alert, Badge, Panel, Spinner, cap, metricFmt, metricLabel } from "../components/ui";

export function Promises({ id }: { id: string }) {
  const [share, setShare] = useState(0.95);
  const state = useAsync(() => api.promise(id, share), [id, share]);
  const d = state.data;
  return (
    <Panel title="What you could promise" actions={<label className="row center muted" style={{ gap: 8 }}>for <select value={share} onChange={(e) => setShare(Number(e.target.value))} style={{ width: 84 }} aria-label="Share of the machines the promise holds for">{[0.9, 0.95, 0.99, 0.999].map((v) => <option key={v} value={v}>{100 * v}{"\u202f"}%</option>)}</select> of the machines</label>}
      foot="Read from the sorted results without assuming a distribution, and right with 95 % confidence. It holds within the model and its tolerances.">
      {state.error ? <Alert kind="warn">{state.error}</Alert> : !d ? <Spinner label="Sorting the results" /> : d.assemblies < d.needed ? (
        <p className="note">A promise for {100 * share} % of the machines takes at least {d.needed.toLocaleString("en-GB")} assemblies; there are {d.assemblies.toLocaleString("en-GB")}.</p>) : (
        <div className="table-wrap"><table className="grid"><thead><tr><th>Result</th><th className="num">Could be promised</th><th className="num">Required</th><th>Requirement for this share</th></tr></thead><tbody>
          {d.promises.map((p) => { const sign = p.op === "<=" ? "≤" : "≥"; return (
            <tr key={p.name}><td>{cap(metricLabel(p.metric)) as string}<small>{nameOf(p.name)}</small></td><td className="num"><b>{p.promise === null ? "nothing" : `${sign} ${metricFmt(p.metric, p.promise)}`}</b></td>
              <td className="num">{sign} {metricFmt(p.metric, p.limit)}</td><td>{p.holds ? <Badge kind="ok">kept</Badge> : <Badge kind="bad">not kept</Badge>}</td></tr>); })}</tbody></table></div>)}
    </Panel>);
}
