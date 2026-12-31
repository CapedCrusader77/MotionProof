// What closer tolerances would do, from the assemblies that are already simulated: each counts as much
// as it is likely to come out of the closer zones. A check with fresh assemblies settles it.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, plainName, unitText } from "../lib/names";
import type { Comparison, Tighter } from "../lib/types";
import { Alert, Load, NeedSelection, Num, Panel, Screen, cap, fmt, metricFmt, metricLabel, pct } from "../components/ui";
import { Rate, Shift } from "../components/charts";
import { JobLine, useAnalysis } from "./analysis";

const range = (i: [number, number]) => `${(100 * i[0]).toFixed(1)} to ${(100 * i[1]).toFixed(1)}\u202f%`;
const points = (v: number) => { const n = Math.abs(100 * v).toFixed(1); return `${n === "0.0" ? "" : v > 0 ? "+" : "−"}${n}`; };

export function TighterScreen() {
  const { experimentId, go } = useApp();
  const exp = useExperiment(), model = useModel();
  const [factor, setFactor] = useState(0.8);
  const ranked = useAsync(experimentId ? () => api.rankTighter(experimentId, factor) : null, [experimentId, factor]);
  const [scales, setScales] = useState<Record<string, number>>({});
  const [now, setNow] = useState<Tighter | null>(null), [error, setError] = useState<string | null>(null);
  const [samples, setSamples] = useState(200);
  const check = useAnalysis<Comparison>(experimentId, "comparison");
  useEffect(() => { setScales({}); setNow(null); }, [experimentId]);
  const closed = Object.fromEntries(Object.entries(scales).filter(([, k]) => k < 1));
  const key = JSON.stringify(closed), any = key !== "{}";
  useEffect(() => {
    if (!experimentId || !any) { setNow(null); setError(null); return; }
    let live = true;
    const t = window.setTimeout(() => { api.tighter(experimentId, closed).then((r) => { if (live) { setNow(r); setError(null); } }, (e: Error) => { if (live) setError(e.message); }); }, 120);
    return () => { live = false; window.clearTimeout(t); };
  }, [experimentId, key]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!experimentId) return <NeedSelection what="experiment" />;
  const tol = (id: string) => model.data?.spec.tolerances.find((t) => t.id === id);
  const today = ranked.data?.without ?? null;
  const p = any ? now?.pass_fraction ?? null : null;
  const fresh = check.result?.variants.closer && JSON.stringify(check.result.variants.closer.scales) === key ? check.result.variants.closer : null;
  const reach = Math.max(0.02, ...(ranked.data?.tolerances ?? []).flatMap((r) => r.interval.map(Math.abs)));
  const helps = (ranked.data?.tolerances ?? []).filter((r) => r.sure && r.gain > 0).length;
  const title = p !== null && now ? `With ${Object.keys(closed).length === 1 ? "this zone" : "these zones"} closer ${pct(p)} would pass instead of ${pct(now.without.pass_fraction)}`
    : !ranked.data ? "What closer tolerances would do" : helps === 0 ? "No single zone is sure to help when it is closed alone" : helps === 1 ? `Closing ${plainName(ranked.data.tolerances[0].tolerance)} helps` : `${helps} zones help when they are closed`;
  return (
    <Screen title={title} about="Every stored assembly counts as much as it is likely to come out of the closer zones, so the answer follows at once. Nothing is simulated until you check it."
      rightLabel="Result" right={<>
        <Panel title="Pass rate"><div className="col" style={{ gap: 14 }}>
          {ranked.data && <div><div className="row"><span className="grow">Tolerances as they are</span><b>{pct(today)}</b></div><Rate value={today} interval={now?.without.interval ?? null} /><p className="small faint">From {ranked.data.scenarios.toLocaleString("en-GB")} assemblies.</p></div>}
          {any && (error ? <Alert kind="warn">{error}.</Alert> : !now ? null : p === null || !now.interval ? <Alert kind="warn">No simulated assembly lies in zones this close. Check with fresh ones.</Alert> : (
            <div><div className="row"><span className="grow">Closer</span><b>{pct(p)}</b></div><Rate value={p} interval={now.interval} target={today ?? undefined} /><p className="small faint">{range(now.interval)}, as sure as {Math.round(now.effective).toLocaleString("en-GB")} assemblies make it.</p></div>))}
          {any && now?.notes.map((n) => <Alert key={n} kind="warn">{cap(n) as string}.</Alert>)}</div></Panel>
        {any && now && p !== null && <Panel title="Requirements"><table className="grid"><thead><tr><th>Requirement</th><th className="num">Now</th><th className="num">Closer</th></tr></thead><tbody>
          {now.requirements.map((r) => <tr key={r.name} title={`${100 * r.quantile} % of the assemblies are at or below ${metricFmt(r.metric, r.value_after)}`}><td>{nameOf(r.name)}<small>{cap(metricLabel(r.metric)) as string}</small></td><td className="num">{pct(r.before.pass_fraction)}<small>{metricFmt(r.metric, r.value_before)}</small></td><td className="num">{pct(r.after.pass_fraction)}<small>{metricFmt(r.metric, r.value_after)}</small></td></tr>)}</tbody></table>
          <p className="small faint" style={{ marginTop: 8 }}>Below each share, the value that 95 % of the assemblies keep.</p></Panel>}
        {any && <Panel title="Fresh assemblies">
          {fresh ? <><div className="row"><span className="grow">Built with the closer zones</span><b>{pct(fresh.pass_fraction)}</b></div><Rate value={fresh.pass_fraction} interval={fresh.pass_interval} target={today ?? undefined} />
            <p className="small faint">{fresh.pass_interval && range(fresh.pass_interval)}, from {fresh.valid.toLocaleString("en-GB")} new assemblies. <button className="linkish" onClick={() => go("comparison")}>All results</button></p></>
            : <p className="small">Settles it: today's and the closer tolerances, built from the same new random parts.</p>}
          <JobLine job={check.job} onCancel={check.cancel} noun="variants" /></Panel>}</>}
      rightFoot={any && <><div className="row center"><span className="grow small">Assemblies each</span><div style={{ width: 90 }}><Num value={samples} min={10} max={5000} step={10} onChange={setSamples} ariaLabel="Assemblies each" /></div></div>
        <button className="btn primary" disabled={check.busy || !(samples >= 10)} onClick={() => void check.start({ samples, seed: 0, variants: { current: {}, closer: closed } })}>{check.busy ? "Simulating…" : "Check with fresh assemblies"}</button></>}>
      <Panel title="Dimensions" actions={<><label className="row center muted" style={{ gap: 8 }}>each alone closed to <select value={factor} onChange={(e) => setFactor(Number(e.target.value))} style={{ width: 84 }} aria-label="Width each zone alone is closed to">{[0.9, 0.8, 0.7, 0.5].map((v) => <option key={v} value={v}>{pct(v, 0)}</option>)}</select></label>
        {any && <button className="btn ghost small" onClick={() => setScales({})}>Back to today</button>}</>}
        foot="The gain compares the same assemblies with and without the closer zone. A grey mark may be chance: with so many dimensions tried, an interval beside zero is not enough. Move a slider to close a zone; several add up.">
        <Load state={ranked} label="Weighing the assemblies">{(d) => (
          <div className="table-wrap"><table className="grid"><thead><tr><th>Dimension</th><th className="num">Gain, points</th><th className="wide-only" style={{ width: "24%", minWidth: 130 }}>worse, 0, better</th><th style={{ width: "26%", minWidth: 150 }}>Width of the zone</th><th className="num">Zone</th></tr></thead><tbody>
            {d.tolerances.map((r) => { const t = tol(r.tolerance), k = scales[r.tolerance] ?? 1, sure = r.sure; return (
              <tr key={r.tolerance} className={k < 1 ? "selected" : ""}><td title={r.tolerance}>{nameOf(r.tolerance)}<small>{t?.component}</small></td><td className={`num ${sure ? "" : "faint"}`}>{points(r.gain)}</td><td className="mid wide-only"><Shift value={r.gain} interval={r.interval} reach={reach} open={!sure} /></td>
                <td className="mid"><div className="row center" style={{ gap: 10 }}><input type="range" className="grow" min={10} max={100} step={5} value={Math.round(100 * k)} aria-label={`Width of ${nameOf(r.tolerance)}`} aria-valuetext={`${Math.round(100 * k)} % of today`} onChange={(e) => setScales({ ...scales, [r.tolerance]: Number(e.target.value) / 100 })} /><span style={{ width: 48, textAlign: "right" }}>{pct(k, 0)}</span></div></td>
                <td className="num">{t ? `${fmt((t.upper - t.lower) * k, 3)} ${unitText(t.unit)}` : ""}</td></tr>); })}</tbody></table></div>)}</Load>
        {exp.data && <p className="note">Assemblies of “{exp.data.name}”. Wider zones cannot be judged this way, because nothing was simulated outside today's; the <button className="linkish" onClick={() => go("comparison")}>design comparison</button> simulates them.</p>}
      </Panel>
    </Screen>);
}
