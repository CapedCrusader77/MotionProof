// Inspection gates: sort the parts by one dimension and see how many assemblies then pass. The
// answer comes from the assemblies that are already simulated; fresh ones confirm it.
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, plainName, unitText } from "../lib/names";
import { wilson } from "../lib/stats";
import type { Gate, GateCheck, GateResult, Match, PopulationColumns } from "../lib/types";
import { Alert, Empty, Load, NeedSelection, Num, Panel, Screen, Spinner, fmt, pct } from "../components/ui";
import { Band, Rate } from "../components/charts";
import { JobLine, useAnalysis } from "./analysis";

const range = (i: [number, number]) => `${(100 * i[0]).toFixed(1)} to ${(100 * i[1]).toFixed(1)}\u202f%`;
const band = (g: Omit<Gate, "uncertainty">, u: string, unit = unitText(u)) => (g.low !== null && g.high !== null ? `${fmt(g.low, 5)} to ${fmt(g.high, 5)} ${unit}` : g.high !== null ? `at most ${fmt(g.high, 5)} ${unit}` : g.low !== null ? `at least ${fmt(g.low, 5)} ${unit}` : "every part");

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
  const [matches, setMatches] = useState<Match[]>([]);
  const [accept, setAccept] = useState(0.8);
  const [samples, setSamples] = useState(200);
  const ideas = useAsync(pop.independent ? () => api.suggestGates(id, accept) : null, [id, accept]);
  const check = useAnalysis<GateCheck>(id, "gates");
  const [exact, setExact] = useState<GateResult | null>(null);
  const tols = model.data?.spec.tolerances ?? [];
  const tol = (t: string) => tols.find((x) => x.id === t);
  const real = gates.filter((g) => g.low !== null || g.high !== null);
  const any = real.length > 0 || matches.length > 0;
  const key = JSON.stringify([real, matches]);
  // the share of parts a gate lets through comes from the distributions, which the backend knows
  useEffect(() => {
    if (!any) { setExact(null); return; }
    let live = true;
    const t = window.setTimeout(() => { api.gates(id, real, matches).then((r) => { if (live) setExact(r); }, () => { if (live) setExact(null); }); }, 160);
    return () => { live = false; window.clearTimeout(t); };
  }, [id, key]); // eslint-disable-line react-hooks/exhaustive-deps

  const valid = useMemo(() => pop.ids.map((_, i) => i).filter((i) => pop.valid[i]), [pop]);
  const passes = (i: number, but?: string) => real.every((g) => g.tolerance === but || (() => { const v = pop.values?.[g.tolerance]?.[i] ?? NaN; return (g.low === null || v >= g.low) && (g.high === null || v <= g.high); })());
  const inside = valid.filter((i) => passes(i));
  const n = inside.length, k = inside.filter((i) => pop.passed[i]).length;
  const n0 = valid.length, k0 = valid.filter((i) => pop.passed[i]).length;
  const before = wilson(k0, n0);
  // bands of an exact gauge are counted here, so that the answer follows the hand; anything else is worked out by the backend
  const counted = !matches.length && real.every((g) => !g.uncertainty);
  const now = counted ? { n, share: n ? k / n : null, interval: wilson(k, n) } : exact ? { n: exact.scenarios, share: exact.pass_fraction, interval: exact.interval } : null;
  const taken = new Set([...gates.map((g) => g.tolerance), ...matches.flatMap((m) => m.tolerances)]);
  const add = (g: Gate) => setGates((l) => [...l.filter((x) => x.tolerance !== g.tolerance), g]);
  const shareOf = (t: string) => exact?.gates.find((g) => g.tolerance === t)?.accepted;
  const verified = check.result && JSON.stringify([check.result.gates, check.result.matches ?? []]) === key ? check.result : null;

  if (!pop.independent) return (
    <Screen title="Inspection gates" about="Sort the parts by one dimension and see how many assemblies then pass.">
      <Alert kind="warn">This experiment was sampled with {pop.sampling.replace(/_/g, " ")}. Its assemblies are not independent draws, so a part of them does not stand for the sorted parts. Run it with Monte Carlo sampling.</Alert>
      <div><button className="btn" onClick={() => go("builder")}>Build an experiment</button></div></Screen>);
  return (
    <Screen title={any && now?.share != null ? `${real.length ? `Behind ${real.length === 1 ? "this gate" : "these gates"}` : "With matched parts"} ${pct(now.share)} pass instead of ${pct(k0 / n0)}` : `Which parts to sort out so that more than ${pct(k0 / n0)} pass`}
      about="A gate accepts a part only when one of its dimensions lies in a band narrower than its tolerance. The assemblies that are already simulated and lie inside all bands show what the sorted parts would do; nothing is simulated for that."
      rightLabel="Result" right={<>
        <Panel title="Pass rate">
          <div className="col" style={{ gap: 14 }}>
            <div><div className="row"><span className="grow">Every part</span><b>{pct(k0 / n0)}</b></div><Rate value={k0 / n0} interval={before} /><p className="small faint">{range(before)}, from {n0.toLocaleString("en-GB")} assemblies</p></div>
            {any && now && (now.share === null || !now.interval ? <Alert kind="warn">No simulated assembly is made of such parts.</Alert>
              : <div><div className="row"><span className="grow">Sorted parts</span><b>{pct(now.share)}</b></div><Rate value={now.share} interval={now.interval} /><p className="small faint">{range(now.interval)}, {counted ? `from the ${now.n.toLocaleString("en-GB")} assemblies inside` : `as sure as ${now.n.toLocaleString("en-GB")} assemblies make it`}</p></div>)}
          </div></Panel>
        {real.length > 0 && <Panel title="Parts accepted">
          <dl className="kv">{real.map((g) => <div key={g.tolerance} style={{ display: "contents" }}><dt>{nameOf(g.tolerance)}</dt><dd>{shareOf(g.tolerance) === undefined ? "…" : pct(shareOf(g.tolerance), 0)}</dd></div>)}</dl>
          <p className="small faint" style={{ marginTop: 8 }}>The others are scrapped, reworked or used elsewhere. The share follows from the distribution of the dimension.</p>
          {(exact?.gates ?? []).filter((g) => g.wrongly_accepted !== undefined).map((g) => <p key={g.tolerance} className="small" style={{ marginTop: 8 }}>{nameOf(g.tolerance)}: because of the gauge {pct(g.wrongly_accepted)} of all parts are accepted although they lie outside, and {pct(g.wrongly_refused)} refused although they lie inside.</p>)}</Panel>}
        {matches.length > 0 && <Panel title="Matching"><p className="small">Matching refuses no part.{real.length === 0 && " Every class of one part has as many partners as it needs, up to what is left over at the end of a lot."}</p></Panel>}
        {(exact?.notes ?? []).length > 0 && any && <Panel title="To keep in mind">{exact!.notes.map((t) => <p key={t} className="small">{t.charAt(0).toUpperCase() + t.slice(1)}.</p>)}</Panel>}
        {any && <Panel title="Fresh assemblies">
          {verified && verified.pass_fraction !== null ? <><div className="row"><span className="grow">Simulated from sorted parts</span><b>{pct(verified.pass_fraction)}</b></div><Rate value={verified.pass_fraction} interval={verified.interval} />
            <p className="small faint">{range(verified.interval!)}, from {verified.scenarios} new assemblies{verified.status === "cancelled" ? " before it was stopped" : ""}.{verified.interval![0] > before[1] ? " The gain is real within the model." : verified.interval![1] < k0 / n0 ? " Sorting does not help." : ""}{now?.interval && verified.pass_fraction < now.interval[0] ? " That is less than the stored assemblies promised: they flattered what was chosen on them." : ""}</p></>
            : <p className="small">What was chosen on a sample looks better on that sample than it is. A run with new assemblies, built only from sorted parts, settles it.</p>}
          <JobLine job={check.job} onCancel={check.cancel} noun="assemblies" /></Panel>}
      </>}
      rightFoot={any && <><div className="row center"><span className="grow small">Assemblies to simulate</span><div style={{ width: 90 }}><Num value={samples} min={10} max={5000} step={10} onChange={setSamples} ariaLabel="Assemblies to simulate" /></div></div>
        <button className="btn primary" disabled={check.busy || !(samples >= 10)} onClick={() => void check.start({ gates: real, matches, samples, seed: 0 })}>{check.busy ? "Simulating…" : "Check with fresh assemblies"}</button></>}>
      {gates.length > 0 && <Panel title="Gates" actions={gates.length > 1 && <button className="btn ghost small" onClick={() => setGates([])}>Remove all</button>}>
        <div className="col" style={{ gap: 24 }}>{gates.map((g) => { const t = tol(g.tolerance); if (!t) return null; const rows = valid.filter((i) => passes(i, g.tolerance)); return (
          <div key={g.tolerance}>
            <div className="row center wrap" style={{ marginBottom: 4 }}><h3>{nameOf(g.tolerance)}</h3><span className="muted">{band(g, t.unit)}{shareOf(g.tolerance) !== undefined && `, ${pct(shareOf(g.tolerance), 0)} of the parts`}</span><span className="spacer" />
              <button className="btn ghost small" onClick={() => setGates(gates.filter((x) => x.tolerance !== g.tolerance))}>Remove</button></div>
            <Band values={rows.map((i) => pop.values![g.tolerance][i] ?? NaN)} ok={rows.map((i) => pop.passed[i])} min={Math.min(t.nominal + t.lower, ...rows.map((i) => pop.values![g.tolerance][i] ?? Infinity))} max={Math.max(t.nominal + t.upper, ...rows.map((i) => pop.values![g.tolerance][i] ?? -Infinity))}
              low={g.low} high={g.high} unit={unitText(t.unit)} label={nameOf(g.tolerance)} onChange={(low, high) => setGates(gates.map((x) => (x.tolerance === g.tolerance ? { ...x, low, high } : x)))} />
            <label className="row center small muted" style={{ gap: 8 }}>Uncertainty of the gauge, ±<span style={{ width: 92 }}><Num ariaLabel={`Uncertainty of the gauge for ${nameOf(g.tolerance)}`} value={g.uncertainty} min={0} onChange={(v) => setGates(gates.map((x) => (x.tolerance === g.tolerance ? { ...x, uncertainty: Number.isFinite(v) && v >= 0 ? v : 0 } : x)))} /></span>{unitText(t.unit)} <span className="faint">(k = 2, as on its certificate; 0 is exact)</span></label>
          </div>); })}</div>
        <div className="keys" style={{ marginTop: 6 }}><span className="key"><i className="dot" style={{ background: "var(--data)" }} />assemblies that pass</span><span className="key"><i className="dot" style={{ background: "var(--fail)" }} />assemblies that fail</span><span>Drag the ends of a band.</span></div>
      </Panel>}
      <Panel title="Where a gate helps most" actions={<label className="row center muted" style={{ gap: 8 }}>if at least <select value={accept} onChange={(e) => setAccept(Number(e.target.value))} style={{ width: 84 }} aria-label="Share of the parts that may be used">{[0.9, 0.8, 0.7, 0.6, 0.5].map((v) => <option key={v} value={v}>{pct(v, 0)}</option>)}</select> of the parts are to be used</label>}
        foot="For each dimension the best band was chosen on every second assembly and judged on the others, so its gain is not flattered by the choice. A gain smaller than its interval may be chance.">
        {ideas.loading && !ideas.data ? <Spinner label="Trying bands" /> : ideas.error ? <Alert kind="warn">{ideas.error}</Alert> : !ideas.data?.gates.length ? <Empty title="No dimension to sort by">No single band on one dimension changes the pass rate.</Empty> : (
          <div className="table-wrap"><table className="grid"><thead><tr><th>Dimension</th><th>Accept only</th><th className="num wide-only">Parts used</th><th className="num">Then pass</th><th className="wide-only" style={{ width: "22%", minWidth: 120 }}>interval, without gate dashed</th><th className="num">Gain</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
            {ideas.data.gates.map((g) => { const on = gates.some((x) => x.tolerance === g.tolerance), sure = g.interval[0] > ideas.data!.without; return (
              <tr key={g.tolerance}><td title={g.tolerance}>{nameOf(g.tolerance)}<small>{tol(g.tolerance)?.component}</small></td><td>{band(g, g.unit)}</td><td className="num wide-only">{pct(g.accepted, 0)}</td><td className="num">{pct(g.pass_fraction)}</td>
                <td className="mid wide-only"><Rate value={g.pass_fraction} interval={g.interval} target={ideas.data!.without} tone={sure ? "ok" : "open"} /></td><td className={`num ${sure ? "" : "faint"}`}>{g.gain >= 0 ? "+" : "−"}{(100 * Math.abs(g.gain)).toFixed(1)} points</td>
                <td><button className="btn small" disabled={on || taken.has(g.tolerance)} onClick={() => add({ tolerance: g.tolerance, low: g.low, high: g.high, uncertainty: 0 })}>{on ? "Added" : "Add gate"}</button></td></tr>); })}
          </tbody></table></div>)}
        <div className="row center" style={{ marginTop: 10 }}><select style={{ width: 280 }} value="" aria-label="Gate on another dimension" onChange={(e) => { if (e.target.value) add({ tolerance: e.target.value, low: null, high: null, uncertainty: 0 }); }}>
          <option value="">Gate on another dimension…</option>{tols.filter((t) => !taken.has(t.id) && pop.values?.[t.id]).map((t) => <option key={t.id} value={t.id}>{nameOf(t.id)}</option>)}</select>
          {exp.data && <span className="small faint">Assemblies of “{exp.data.name}”.</span>}</div>
        {pop.constraints.length === 0 && <Alert kind="warn">This experiment has no requirement, so every assembly passes.</Alert>}
      </Panel>
      {tols.filter((t) => pop.values?.[t.id]).length > 1 && <Matching id={id} matches={matches} onChange={setMatches} taken={taken} edges={exact?.matches} tols={tols.filter((t) => pop.values?.[t.id]).map((t) => ({ id: t.id, unit: unitText(t.unit) }))} without={k0 / n0} />}
      {!any && <p className="note">A gate costs an inspection of every part and the parts it refuses. It is worth it where one {plainName("dimension")} decides, and pointless where many small ones add up.</p>}
    </Screen>
  );
}

const order = (m: Match) => (m.opposed ? "large with small" : "large with large");
const limits = (at: number[], unit: string) => `${at.map((v) => fmt(v, 6)).join(", ")} ${unit}`;

/** Selective assembly: sort two parts into classes and mate class by class. */
function Matching({ id, matches, onChange, taken, edges, tols, without }: { id: string; matches: Match[]; onChange: (m: Match[]) => void; taken: Set<string>; edges?: GateResult["matches"]; tols: { id: string; unit: string }[]; without: number }) {
  const [classes, setClasses] = useState(3);
  const ideas = useAsync(() => api.suggestMatches(id, classes), [id, classes]);
  const [own, setOwn] = useState<{ a: string; b: string; opposed: boolean }>({ a: "", b: "", opposed: false });
  const free = tols.filter((t) => !taken.has(t.id));
  const unit = (t: string) => tols.find((x) => x.id === t)?.unit ?? "";
  const rows = [...(ideas.data?.matches ?? [])].sort((a, b) => Number(b.fit) - Number(a.fit) || b.gain - a.gain);
  const add = (m: Match) => onChange([...matches, { tolerances: m.tolerances, classes, opposed: m.opposed }]);
  return (<>
    {matches.length > 0 && <Panel title="Matched parts">
      <div className="col" style={{ gap: 14 }}>{matches.map((m) => { const e = edges?.find((x) => x.tolerances.join() === m.tolerances.join() && x.classes === m.classes)?.edges; return (
        <div key={m.tolerances.join()}><div className="row center wrap"><h3>{nameOf(m.tolerances[0])} with {plainName(m.tolerances[1])}</h3><span className="muted">{m.classes} classes, {order(m)}</span><span className="spacer" />
          <button className="btn ghost small" onClick={() => onChange(matches.filter((x) => x !== m))}>Remove</button></div>
          {e && <p className="small muted">Sort {m.tolerances.map((t, i) => `${i ? "and " : ""}${plainName(t)} at ${limits(e[t], unit(t))}`).join(" ")}.</p>}</div>); })}</div></Panel>}
    <Panel title="Where matching parts helps most" actions={<label className="row center muted" style={{ gap: 8 }}>in <select value={classes} onChange={(e) => setClasses(Number(e.target.value))} style={{ width: 64 }} aria-label="Classes">{[2, 3, 4, 5].map((v) => <option key={v}>{v}</option>)}</select> classes</label>}
      foot={ideas.data && `Two parts are measured, sorted into classes of equal size and put together class by class. No part is thrown away. The best of ${ideas.data.tried} pairs, chosen on every second assembly and judged on the others.`}>
      {ideas.loading && !ideas.data ? <Spinner label="Trying pairs" /> : ideas.error ? <Alert kind="warn">{ideas.error}</Alert> : !rows.length ? <Empty title="No pair to match">Matching two dimensions does not change the pass rate.</Empty> : (
        <div className="table-wrap"><table className="grid"><thead><tr><th>Sort by</th><th>and mate with</th><th>Order</th><th className="num">Then pass</th><th className="wide-only" style={{ width: "20%", minWidth: 120 }}>interval, unsorted dashed</th><th className="num">Gain</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>
          {rows.map((m) => { const sure = m.interval[0] > without, on = m.tolerances.some((t) => taken.has(t)); return (
            <tr key={m.tolerances.join()}><td>{nameOf(m.tolerances[0])}</td><td>{nameOf(m.tolerances[1])}{m.fit && <small>shaft and bore of one fit</small>}</td><td>{order(m)}</td><td className="num">{pct(m.pass_fraction)}</td>
              <td className="mid wide-only"><Rate value={m.pass_fraction} interval={m.interval} target={without} tone={sure ? "ok" : "open"} /></td><td className={`num ${sure ? "" : "faint"}`}>{m.gain >= 0 ? "+" : "−"}{(100 * Math.abs(m.gain)).toFixed(1)} points</td>
              <td><button className="btn small" disabled={on} onClick={() => add(m)}>{matches.some((x) => x.tolerances.join() === m.tolerances.join()) ? "Added" : "Match"}</button></td></tr>); })}</tbody></table></div>)}
      <div className="row center wrap" style={{ marginTop: 10, gap: 8 }}>
        {(["a", "b"] as const).map((k) => <select key={k} style={{ width: 230 }} value={own[k]} aria-label={k === "a" ? "Dimension to sort by" : "Dimension to mate it with"} onChange={(e) => setOwn({ ...own, [k]: e.target.value })}>
          <option value="">{k === "a" ? "Another dimension…" : "with…"}</option>{free.filter((t) => t.id !== own[k === "a" ? "b" : "a"]).map((t) => <option key={t.id} value={t.id}>{nameOf(t.id)}</option>)}</select>)}
        <select style={{ width: 160 }} value={own.opposed ? "1" : ""} aria-label="Order" onChange={(e) => setOwn({ ...own, opposed: !!e.target.value })}><option value="">large with large</option><option value="1">large with small</option></select>
        <button className="btn" disabled={!own.a || !own.b} onClick={() => { add({ tolerances: [own.a, own.b], classes, opposed: own.opposed }); setOwn({ a: "", b: "", opposed: false }); }}>Match these</button></div>
    </Panel></>);
}
