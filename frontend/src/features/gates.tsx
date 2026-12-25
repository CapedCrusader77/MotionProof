// Inspection gates: sort the parts by one dimension and see how many assemblies then pass. The
// answer comes from the assemblies that are already simulated; fresh ones confirm it.
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, plainName, unitText } from "../lib/names";
import { wilson } from "../lib/stats";
import type { Gate, GateCheck, GateResult, PopulationColumns } from "../lib/types";
import { Alert, Empty, Load, NeedSelection, Num, Panel, Screen, Spinner, fmt, pct } from "../components/ui";
import { Band, Rate } from "../components/charts";
import { JobLine, useAnalysis } from "./analysis";

const range = (i: [number, number]) => `${(100 * i[0]).toFixed(1)} to ${(100 * i[1]).toFixed(1)}\u202f%`;
const band = (g: Gate, u: string, unit = unitText(u)) => (g.low !== null && g.high !== null ? `${fmt(g.low, 5)} to ${fmt(g.high, 5)} ${unit}` : g.high !== null ? `at most ${fmt(g.high, 5)} ${unit}` : g.low !== null ? `at least ${fmt(g.low, 5)} ${unit}` : "every part");

export function GatesScreen() {
  const { experimentId } = useApp();
  const pop = useAsync(experimentId ? () => api.population(experimentId, true) : null, [experimentId]);
  if (!experimentId) return <NeedSelection what="experiment" />;
  return <Load state={pop} label="Reading the results">{(p) => <Gates key={experimentId} id={experimentId} pop={p} />}</Load>;
}

function Gates({ id, pop }: { id: string; pop: PopulationColumns }) {
  const go = useApp((s) => s.go);
  const exp = useExperiment(), model = useModel();
  const [gates, setGates] = useState<Gate[]>([]);
  const [accept, setAccept] = useState(0.8);
  const [samples, setSamples] = useState(200);
  const ideas = useAsync(pop.independent ? () => api.suggestGates(id, accept) : null, [id, accept]);
  const check = useAnalysis<GateCheck>(id, "gates");
  const [exact, setExact] = useState<GateResult | null>(null);
  const tols = model.data?.spec.tolerances ?? [];
  const tol = (t: string) => tols.find((x) => x.id === t);
  const real = gates.filter((g) => g.low !== null || g.high !== null);
  const key = JSON.stringify(real);
  // the share of parts a gate lets through comes from the distributions, which the backend knows
  useEffect(() => {
    if (!real.length) { setExact(null); return; }
    let live = true;
    const t = window.setTimeout(() => { api.gates(id, real).then((r) => { if (live) setExact(r); }, () => { if (live) setExact(null); }); }, 160);
    return () => { live = false; window.clearTimeout(t); };
  }, [id, key]); // eslint-disable-line react-hooks/exhaustive-deps

  const valid = useMemo(() => pop.ids.map((_, i) => i).filter((i) => pop.valid[i]), [pop]);
  const passes = (i: number, but?: string) => real.every((g) => g.tolerance === but || (() => { const v = pop.values?.[g.tolerance]?.[i] ?? NaN; return (g.low === null || v >= g.low) && (g.high === null || v <= g.high); })());
  const inside = valid.filter((i) => passes(i));
  const n = inside.length, k = inside.filter((i) => pop.passed[i]).length;
  const n0 = valid.length, k0 = valid.filter((i) => pop.passed[i]).length;
  const before = wilson(k0, n0), after = wilson(k, n);
  const add = (g: Gate) => setGates((l) => [...l.filter((x) => x.tolerance !== g.tolerance), g]);
  const shareOf = (t: string) => exact?.gates.find((g) => g.tolerance === t)?.accepted;
  const verified = check.result && JSON.stringify(check.result.gates) === key ? check.result : null;

  if (!pop.independent) return (
    <Screen title="Inspection gates" about="Sort the parts by one dimension and see how many assemblies then pass.">
      <Alert kind="warn">This experiment was sampled with {pop.sampling.replace(/_/g, " ")}. Its assemblies are not independent draws, so a part of them does not stand for the sorted parts. Run it with Monte Carlo sampling.</Alert>
      <div><button className="btn" onClick={() => go("builder")}>Build an experiment</button></div></Screen>);
  return (
    <Screen title={real.length && n ? `Behind ${real.length === 1 ? "this gate" : "these gates"} ${pct(k / n)} pass instead of ${pct(k0 / n0)}` : `Which parts to sort out so that more than ${pct(k0 / n0)} pass`}
      about="A gate accepts a part only when one of its dimensions lies in a band narrower than its tolerance. The assemblies that are already simulated and lie inside all bands show what the sorted parts would do; nothing is simulated for that."
      rightLabel="Result" right={<>
        <Panel title="Pass rate">
          <div className="col" style={{ gap: 14 }}>
            <div><div className="row"><span className="grow">Every part</span><b>{pct(k0 / n0)}</b></div><Rate value={k0 / n0} interval={before} /><p className="small faint">{range(before)}, from {n0.toLocaleString("en-GB")} assemblies</p></div>
            {real.length > 0 && (n === 0 ? <Alert kind="warn">No simulated assembly lies inside these bands.</Alert>
              : <div><div className="row"><span className="grow">Sorted parts</span><b>{pct(k / n)}</b></div><Rate value={k / n} interval={after} /><p className="small faint">{range(after)}, from the {n.toLocaleString("en-GB")} assemblies inside</p></div>)}
          </div></Panel>
        {real.length > 0 && <Panel title="Parts accepted">
          <dl className="kv">{real.map((g) => <div key={g.tolerance} style={{ display: "contents" }}><dt>{nameOf(g.tolerance)}</dt><dd>{shareOf(g.tolerance) === undefined ? "…" : pct(shareOf(g.tolerance), 0)}</dd></div>)}</dl>
          <p className="small faint" style={{ marginTop: 8 }}>The others are scrapped, reworked or used elsewhere. The share follows from the distribution of the dimension.</p>
          {(exact?.notes ?? []).map((t) => <p key={t} className="small" style={{ marginTop: 8 }}>{t.charAt(0).toUpperCase() + t.slice(1)}.</p>)}</Panel>}
        {real.length > 0 && <Panel title="Fresh assemblies">
          {verified && verified.pass_fraction !== null ? <><div className="row"><span className="grow">Simulated behind the gates</span><b>{pct(verified.pass_fraction)}</b></div><Rate value={verified.pass_fraction} interval={verified.interval} />
            <p className="small faint">{range(verified.interval!)}, from {verified.scenarios} new assemblies{verified.status === "cancelled" ? " before it was stopped" : ""}.{verified.interval![0] > before[1] ? " The gain is real within the model." : verified.interval![1] < k0 / n0 ? " The gates do not help." : ""}</p></>
            : <p className="small">Bands chosen on a sample look better on that sample than they are. A run with new assemblies, built only from accepted parts, settles it.</p>}
          <JobLine job={check.job} onCancel={check.cancel} noun="assemblies" /></Panel>}
      </>}
      rightFoot={real.length > 0 && <><div className="row center"><span className="grow small">Assemblies to simulate</span><div style={{ width: 90 }}><Num value={samples} min={10} max={5000} step={10} onChange={setSamples} ariaLabel="Assemblies to simulate" /></div></div>
        <button className="btn primary" disabled={check.busy || !(samples >= 10)} onClick={() => void check.start({ gates: real, samples, seed: 0 })}>{check.busy ? "Simulating…" : "Check with fresh assemblies"}</button></>}>
      {gates.length > 0 && <Panel title="Gates" actions={<button className="btn ghost small" onClick={() => setGates([])}>Remove all</button>}>
        <div className="col" style={{ gap: 24 }}>{gates.map((g) => { const t = tol(g.tolerance); if (!t) return null; const rows = valid.filter((i) => passes(i, g.tolerance)); return (
          <div key={g.tolerance}>
            <div className="row center wrap" style={{ marginBottom: 4 }}><h3>{nameOf(g.tolerance)}</h3><span className="muted">{band(g, t.unit)}{shareOf(g.tolerance) !== undefined && `, ${pct(shareOf(g.tolerance), 0)} of the parts`}</span><span className="spacer" />
              <button className="btn ghost small" onClick={() => setGates(gates.filter((x) => x.tolerance !== g.tolerance))}>Remove</button></div>
            <Band values={rows.map((i) => pop.values![g.tolerance][i] ?? NaN)} ok={rows.map((i) => pop.passed[i])} min={Math.min(t.nominal + t.lower, ...rows.map((i) => pop.values![g.tolerance][i] ?? Infinity))} max={Math.max(t.nominal + t.upper, ...rows.map((i) => pop.values![g.tolerance][i] ?? -Infinity))}
              low={g.low} high={g.high} unit={unitText(t.unit)} label={nameOf(g.tolerance)} onChange={(low, high) => setGates(gates.map((x) => (x.tolerance === g.tolerance ? { ...x, low, high } : x)))} />
          </div>); })}</div>
        <div className="keys" style={{ marginTop: 6 }}><span className="key"><i className="dot" style={{ background: "var(--data)" }} />assemblies that pass</span><span className="key"><i className="dot" style={{ background: "var(--fail)" }} />assemblies that fail</span><span>Drag the ends of a band.</span></div>
      </Panel>}
      <Panel title="Where a gate helps most" actions={<label className="row center muted" style={{ gap: 8 }}>if at least <select value={accept} onChange={(e) => setAccept(Number(e.target.value))} style={{ width: 84 }} aria-label="Share of the parts that may be used">{[0.9, 0.8, 0.7, 0.6, 0.5].map((v) => <option key={v} value={v}>{pct(v, 0)}</option>)}</select> of the parts are to be used</label>}
        foot="For each dimension the best band was chosen on every second assembly and judged on the others, so its gain is not flattered by the choice. A gain smaller than its interval may be chance.">
        {ideas.loading && !ideas.data ? <Spinner label="Trying bands" /> : ideas.error ? <Alert kind="warn">{ideas.error}</Alert> : !ideas.data?.gates.length ? <Empty title="No dimension to sort by">No single band on one dimension changes the pass rate.</Empty> : (
          <div className="table-wrap"><table className="grid"><thead><tr><th>Dimension</th><th>Accept only</th><th className="num">Parts used</th><th className="num">Then pass</th><th className="wide-only" style={{ width: "22%", minWidth: 120 }}>interval, without gate dashed</th><th className="num">Gain</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
            {ideas.data.gates.map((g) => { const on = gates.some((x) => x.tolerance === g.tolerance), sure = g.interval[0] > ideas.data!.without; return (
              <tr key={g.tolerance}><td title={g.tolerance}>{nameOf(g.tolerance)}<small>{tol(g.tolerance)?.component}</small></td><td>{band(g, g.unit)}</td><td className="num">{pct(g.accepted, 0)}</td><td className="num">{pct(g.pass_fraction)}</td>
                <td className="mid wide-only"><Rate value={g.pass_fraction} interval={g.interval} target={ideas.data!.without} tone={sure ? "ok" : "open"} /></td><td className={`num ${sure ? "" : "faint"}`}>{g.gain >= 0 ? "+" : "−"}{(100 * Math.abs(g.gain)).toFixed(1)} points</td>
                <td><button className="btn small" disabled={on} onClick={() => add({ tolerance: g.tolerance, low: g.low, high: g.high })}>{on ? "Added" : "Add gate"}</button></td></tr>); })}
          </tbody></table></div>)}
        <div className="row center" style={{ marginTop: 10 }}><select style={{ width: 280 }} value="" aria-label="Gate on another dimension" onChange={(e) => { if (e.target.value) add({ tolerance: e.target.value, low: null, high: null }); }}>
          <option value="">Gate on another dimension…</option>{tols.filter((t) => !gates.some((g) => g.tolerance === t.id) && pop.values?.[t.id]).map((t) => <option key={t.id} value={t.id}>{nameOf(t.id)}</option>)}</select>
          {exp.data && <span className="small faint">Assemblies of “{exp.data.name}”.</span>}</div>
        {pop.constraints.length === 0 && <Alert kind="warn">This experiment has no requirement, so every assembly passes.</Alert>}
      </Panel>
      {!gates.length && <p className="note">A gate costs an inspection of every part and the parts it refuses. It is worth it where one {plainName("dimension")} decides, and pointless where many small ones add up.</p>}
    </Screen>
  );
}
