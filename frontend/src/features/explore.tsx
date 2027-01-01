// Any dimension or result against any other, over the assemblies that are simulated: as marks, or as
// a map of the share that passes in every corner.
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, plainName } from "../lib/names";
import { spearman } from "../lib/stats";
import type { Analysis } from "../lib/types";
import { Load, NeedSelection, Panel, Screen, cap, metricFmt, metricLabel, metricUnit, pct, signed } from "../components/ui";
import { PassMap, Points } from "../components/charts";
import { useUnits } from "./analysis";
import { ScenarioReplay } from "./robustness";

/** `d:` a dimension or a condition of use, `m:` a result. */
type Axis = string;

export function ExploreScreen() {
  const { experimentId } = useApp();
  const base = useAsync(experimentId ? () => api.analysis(experimentId) : null, [experimentId]);
  if (!experimentId) return <NeedSelection what="experiment" />;
  return <Load state={base} label="Reading the results">{(a) => <Explore key={experimentId} id={experimentId} a={a} />}</Load>;
}

function Explore({ id, a }: { id: string; a: Analysis }) {
  const { go, setScenario } = useApp();
  const exp = useExperiment(), unitOf = useUnits();
  const cons = Object.values(a.summary.constraints).flatMap((c) => (c.metric !== undefined && c.limit !== undefined && c.op !== undefined ? [{ ...c, metric: c.metric, limit: c.limit, op: c.op }] : []));
  const [y, setY] = useState<Axis>(`m:${[...cons].sort((p, q) => q.failed - p.failed)[0]?.metric ?? a.metrics[0]}`);
  const [x, setX] = useState<Axis | null>(null);
  const [map, setMap] = useState(false), [picked, setPicked] = useState<string | null>(null);
  // it opens on the dimension that the result follows most closely
  useEffect(() => {
    if (x || !y.startsWith("m:")) return;
    let live = true;
    api.analysis(id, y.slice(2)).then((d) => { if (live) setX(`d:${d.sensitivity?.rank_correlation.rows[0]?.parameter ?? a.variables[0]}`); }, () => { if (live) setX(`d:${a.variables[0]}`); });
    return () => { live = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const metrics = [...new Set([x, y].filter((k): k is string => !!k && k.startsWith("m:")).map((k) => k.slice(2)))].sort();
  const pop = useAsync(() => api.population(id, true, metrics), [id, metrics.join()]);
  const scale = (k: Axis) => (k.startsWith("m:") ? metricUnit(k.slice(2)) : [1, unitOf(k.slice(2))] as [number, string]);
  const title = (k: Axis) => { const name = k.startsWith("m:") ? (cap(metricLabel(k.slice(2))) as string) : nameOf(k.slice(2)), [, u] = scale(k); return `${name}${u ? `, ${u}` : ""}`; };
  const plain = (k: Axis) => (k.startsWith("m:") ? metricLabel(k.slice(2)) : plainName(k.slice(2)));
  const points = useMemo(() => {
    const p = pop.data;
    if (!p || !x) return [];
    const column = (k: Axis) => (k.startsWith("m:") ? p.metrics[k.slice(2)] : p.values?.[k.slice(2)]);
    const cx = column(x), cy = column(y);
    if (!cx || !cy) return [];
    const [fx] = scale(x), [fy] = scale(y);
    return p.ids.flatMap((label, i) => (p.valid[i] && cx[i] != null && cy[i] != null ? [{ label, x: cx[i]! * fx, y: cy[i]! * fy, ok: p.passed[i] }] : []));
  }, [pop.data, x, y]); // eslint-disable-line react-hooks/exhaustive-deps
  const rho = useMemo(() => spearman(points.map((p) => p.x), points.map((p) => p.y)), [points]);
  const reach = points.length > 3 ? 1.96 / Math.sqrt(points.length - 1) : 1;
  const limit = y.startsWith("m:") ? cons.find((c) => c.metric === y.slice(2)) : undefined;
  const choose = (label: string, value: Axis | null, set: (k: Axis) => void) => (
    <label className="row center" style={{ gap: 8 }}><span className="muted">{label}</span><select value={value ?? ""} style={{ width: 270 }} aria-label={`What goes ${label}`} onChange={(e) => { set(e.target.value); setPicked(null); }}>
      <optgroup label="Dimensions and conditions">{a.variables.filter((v) => !(v in (exp.data?.manifest.config.fixed ?? {}))).map((v) => <option key={v} value={`d:${v}`}>{nameOf(v)}</option>)}</optgroup>
      <optgroup label="Results">{a.metrics.map((m) => <option key={m} value={`m:${m}`}>{cap(metricLabel(m)) as string}</option>)}</optgroup></select></label>);
  return (
    <Screen title={x ? `${cap(plain(y)) as string} against ${plain(x)}` : "Explore"} about={x && points.length > 3 ? <>{Math.abs(rho) < reach ? "No trend that the number of assemblies would show" : `${cap(plain(y)) as string} ${rho > 0 ? "rises" : "falls"} with ${plain(x)}`}: rank correlation {signed(rho, 2)} over {points.length.toLocaleString("en-GB")} assemblies. A trend is a hint, not a cause.</> : "Any dimension or result against any other."}
      actions={<button className="btn" onClick={() => go("sensitivity")}>What drives it</button>}>
      <div className="row center wrap" style={{ gap: "10px 22px" }}>{choose("up", y, setY)}{choose("across", x, setX)}<button className="btn small" disabled={!x} onClick={() => { const was = y; setY(x!); setX(was); setPicked(null); }}>Swap</button>
        <div className="seg" role="group" aria-label="Drawn as"><button className={map ? "" : "on"} aria-pressed={!map} onClick={() => setMap(false)}>Every assembly</button><button className={map ? "on" : ""} aria-pressed={map} onClick={() => setMap(true)}>Share that passes</button></div></div>
      <Load state={pop} label="Reading the assemblies">{() => !x || points.length === 0 ? <p className="muted">{x ? "No assembly has both of these." : "Choosing where to begin…"}</p> : (
        <Panel title={map ? "Where assemblies pass" : "Every assembly"} foot={map ? "Each field holds the assemblies that lie in it. Pale fields hold fewer than five, so their share says little." : limit ? "The line is the limit of the requirement. A red mark fails some requirement, not always this one. Choose a mark to see that assembly." : "A red mark fails a requirement. Choose a mark to see that assembly."}>
          <div className="keys" style={{ marginBottom: 6 }}><span className="key"><i className="dot" style={{ background: "var(--data)" }} />{map ? "all pass" : "meets every requirement"}</span><span className="key"><i className="dot" style={{ background: "var(--fail)" }} />{map ? "none passes" : "does not"}</span></div>
          {map ? <PassMap points={points} xLabel={title(x)} yLabel={title(y)} height={440} />
            : <Points points={points} xLabel={title(x)} yLabel={title(y)} height={440} yLimit={limit ? limit.limit * metricUnit(limit.metric)[0] : undefined} failBelow={limit?.op === ">="} picked={picked} onPick={(s) => { setPicked(s); setScenario(s); }} />}
          {limit && <p className="note">Required: {metricLabel(limit.metric)} {limit.op === "<=" ? "≤" : "≥"} {metricFmt(limit.metric, limit.limit)}; {pct(limit.pass_fraction)} of the assemblies meet that.</p>}
        </Panel>)}</Load>
      {picked && <ScenarioReplay experimentId={id} scenario={picked} constraints={exp.data?.manifest.config.constraints ?? []} onClose={() => setPicked(null)} />}
    </Screen>);
}
