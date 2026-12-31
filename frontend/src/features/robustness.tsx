// How many of the assemblies pass, shown as what they are: one mark for every simulated assembly.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, plainName, unitText, words } from "../lib/names";
import { rerun } from "../lib/rerun";
import { quantile, wilson } from "../lib/stats";
import type { Constraint, PopulationColumns, Replay, Summary } from "../lib/types";
import { Alert, Badge, Empty, Load, NeedSelection, Panel, Screen, Spinner, cap, fmt, metricFmt, metricLabel, metricUnit, pct, signed } from "../components/ui";
import { Population, Rate, ZoneMark } from "../components/charts";
import { Batch } from "./batch";
import { Promises } from "./promise";
import { Judge } from "../components/Judge";
import { Extend } from "../components/Manage";
import { MotionReplay } from "../components/MotionReplay";

const whole = (n: number) => n.toLocaleString("en-GB");
const sign = (op: Constraint["op"]) => (op === "<=" ? "≤" : "≥");
const range = (i: [number, number]) => `${(100 * i[0]).toFixed(1)} to ${(100 * i[1]).toFixed(1)}\u202f%`;

export function RobustnessScreen() {
  const { experimentId, go } = useApp();
  const exp = useExperiment();
  const state = useAsync(experimentId ? () => Promise.all([api.analysis(experimentId), api.population(experimentId)]) : null, [experimentId]);
  if (!experimentId) return <NeedSelection what="experiment" />;
  if (exp.data && !exp.data.summary && state.error) return (
    <Screen title={exp.data.name} about="This experiment has no results yet."><div><button className="btn primary" onClick={() => go("monitor")}>Go to the run</button></div></Screen>);
  return <Load state={state} label="Reading the results">{([a, pop]) => <Results key={experimentId} id={experimentId} s={a.summary} metrics={a.metrics} pop={pop} synthetic={!!exp.data?.manifest.model.synthetic} />}</Load>;
}

function headline(s: Summary, pop: PopulationColumns): { title: string; about: string } {
  const all = s.all_constraints, n = all.n;
  const left = s.scenarios.total - s.scenarios.completed;
  const rest = [s.scenarios.invalid ? `${whole(s.scenarios.invalid)} could not be simulated and ${s.scenarios.invalid === 1 ? "is" : "are"} not counted.` : "",
    left > 0 ? `${whole(left)} of ${whole(s.scenarios.total)} have not run yet.` : ""].filter(Boolean).join(" ");
  if (all.pass_fraction === null) return { title: `${whole(all.failed)} of ${whole(n)} chosen assemblies miss a requirement`, about: `${words(pop.sampling)} probes the edges of the tolerances on purpose, so the count is not a probability. ${rest}` };
  return { title: all.failed === 0 ? `All ${whole(n)} assemblies meet every requirement` : `${whole(all.passed)} of ${whole(n)} assemblies meet every requirement`,
    about: `That is ${pct(all.pass_fraction)}${all.interval ? `, with a 95 % interval from ${range(all.interval)}` : ""}. ${all.failed === 0 && all.interval ? `No failure in ${whole(n)} does not mean that none can happen.` : ""} ${!all.interval && all.note ? `${cap(all.note) as string}.` : ""} ${rest}` };
}

function Results({ id, s, metrics: stored, pop, synthetic }: { id: string; s: Summary; metrics: string[]; pop: PopulationColumns; synthetic: boolean }) {
  const { go, scenarioId, setScenario } = useApp();
  const cons = pop.constraints;
  // open on the requirement that fails most often
  const worst = useMemo(() => [...cons].sort((x, y) => (s.constraints[y.name]?.failed ?? 0) - (s.constraints[x.name]?.failed ?? 0))[0]?.name ?? "", [cons, s]);
  const [shown, setShown] = useState(worst);
  const [picked, setPicked] = useState<string | null>(null);
  // an address may name one assembly, and so may the screen that was open before
  useEffect(() => { setPicked(scenarioId && pop.ids.includes(scenarioId) ? scenarioId : null); }, [scenarioId, pop]);
  const [moved, setMoved] = useState<number | null>(null);
  const [filter, setFilter] = useState("failed");
  const [more, setMore] = useState(40);
  const [sort, setSort] = useState<{ key: string; down: boolean } | null>(null);
  const detail = useRef<HTMLDivElement>(null);
  const [longer, setLonger] = useState(false), [judging, setJudging] = useState(false);
  const row = useExperiment().data, model = useModel().data;
  const changed = !!row && !!model && row.model_id === model.id && row.manifest.model.fingerprint !== model.fingerprint;
  const head = headline(s, pop);
  const c = cons.find((x) => x.name === shown);
  const [k, u] = metricUnit(c?.metric ?? "");
  const items = useMemo(() => !c ? [] : pop.ids.flatMap((sid, i) => { const v = pop.metrics[c.metric]?.[i]; return pop.valid[i] && v !== null && v !== undefined ? [{ id: sid, v: v * k, other: !pop.passed[i] && (c.op === "<=" ? v <= c.limit : v >= c.limit) }] : []; }), [pop, c, k]);
  const loose = pop.ids.filter((_, i) => pop.valid[i] && !pop.assembles[i]).length;
  const nValid = pop.valid.filter(Boolean).length;
  const pick = (sid: string) => { setPicked(sid); setScenario(sid); window.setTimeout(() => detail.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 60); };

  const rows = useMemo(() => {
    const keep = pop.ids.map((_, i) => i).filter((i) => filter === "all" || (filter === "failed" ? pop.valid[i] && !pop.passed[i] : filter === "passed" ? pop.passed[i] : filter === "invalid" ? !pop.valid[i] : pop.categories[i].includes(filter)));
    if (!sort) return keep;
    const v = (i: number) => pop.metrics[sort.key]?.[i] ?? -Infinity;
    return [...keep].sort((x, y) => (sort.down ? v(y) - v(x) : v(x) - v(y)));
  }, [pop, filter, sort]);
  const categories = Object.entries(s.failure_categories).sort((x, y) => y[1] - x[1]);
  const canGrow = pop.independent && s.scenarios.completed === s.scenarios.total && s.method.replicates === 1 && !!s.all_constraints.interval;
  const metrics = [...new Map(cons.map((x) => [x.metric, x])).values()];

  return (
    <Screen title={head.title} about={<>{head.about}{canGrow && <> <button className="linkish" onClick={() => setLonger(true)}>Make it more certain</button>.</>}{synthetic && " The design is a synthetic reference with assumed tolerances: it shows the method, not a piece of hardware."}</>}
      actions={<><button className="btn" onClick={() => go("sensitivity")}>What drives it</button>{s.scenarios.failed > 0 && <button className="btn" onClick={() => go("tighter")}>What would help</button>}<button className="btn" onClick={() => go("reports")}>Report</button></>}>
      {changed && <Alert kind="info">The model was changed since this run. <button className="linkish" onClick={() => void rerun(id)}>Run it again on the model as it is now</button> and compare the two.</Alert>}
      <Panel title="Requirements" flush actions={<button className="btn small" onClick={() => setJudging(true)}>Other requirements</button>}>
        <div className="table-wrap"><table className="grid"><thead><tr><th>Requirement</th><th>Limit</th><th className="num">Meet it</th><th className="wide-only" style={{ width: "26%", minWidth: 130 }}>with 95 % interval, 0 to 100 %</th><th className="num wide-only">Median</th><th className="num">Worst</th></tr></thead><tbody>
          {cons.map((x) => { const p = s.constraints[x.name], m = s.metrics[x.metric]; return (
            <tr key={x.name} className={`click ${x.name === shown ? "selected" : ""}`} aria-selected={x.name === shown} tabIndex={0} onClick={() => { setShown(x.name); setMoved(null); }} onKeyDown={(e) => { if (e.key === "Enter") { setShown(x.name); setMoved(null); } }}>
              <td><b style={{ fontWeight: 600 }}>{nameOf(x.name)}</b></td><td>{cap(metricLabel(x.metric)) as string} {sign(x.op)} {metricFmt(x.metric, x.limit)}</td>
              <td className="num">{p.pass_fraction === null ? `${whole(p.passed)} of ${whole(p.n)}` : pct(p.pass_fraction)}</td><td className="mid wide-only"><Rate value={p.pass_fraction} interval={p.interval} /></td>
              <td className="num wide-only">{metricFmt(x.metric, m?.p50)}</td><td className={`num ${p.failed ? "neg" : ""}`}>{metricFmt(x.metric, x.op === "<=" ? m?.max : m?.min)}</td></tr>); })}
          {loose > 0 && <tr><td><b style={{ fontWeight: 600 }}>Goes together</b></td><td>No fit or gear mesh binds</td><td className="num">{pct(1 - loose / nValid)}</td><td className="mid wide-only"><Rate value={1 - loose / nValid} interval={pop.independent ? wilson(nValid - loose, nValid) : null} /></td><td className="wide-only" /><td className="num neg">{whole(loose)} bind</td></tr>}
          {cons.length === 0 && <tr><td colSpan={6} className="muted">This experiment has no requirement, so every assembly passes. Add one in the experiment builder.</td></tr>}
        </tbody></table></div>
      </Panel>
      {c && items.length > 0 && <Explorer key={c.name} c={c} items={items} unit={u} k={k} moved={moved} onMove={setMoved} picked={picked} onPick={pick} independent={pop.independent} />}
      <div ref={detail}>{picked && <Assembly experimentId={id} scenario={picked} constraints={cons} onClose={() => { setPicked(null); setScenario(null); }} />}</div>
      {pop.independent && cons.length > 0 && nValid > 0 && <><Promises id={id} /><Batch id={id} /></>}
      <Panel title="Assemblies" flush actions={
        <div className="seg" role="group" aria-label="Which assemblies are listed">{[["failed", `Fail ${whole(s.scenarios.failed)}`], ...(categories.length > 1 ? categories.map(([x, n]) => [x, `${words(x)} ${whole(n)}`]) : []), ["passed", `Pass ${whole(s.scenarios.passed)}`], ...(s.scenarios.invalid ? [["invalid", `Not simulated ${whole(s.scenarios.invalid)}`]] : []), ["all", "All"]].map(([key, text]) =>
          <button key={key} className={filter === key ? "on" : ""} aria-pressed={filter === key} onClick={() => { setFilter(key); setMore(40); }}>{text}</button>)}</div>}>
        {rows.length === 0 ? <Empty title={filter === "failed" ? "No assembly fails" : "None"} /> : (<>
          <div className="table-wrap"><table className="grid"><thead><tr><th>Assembly</th><th>Result</th>{metrics.map((m) => <th key={m.metric} className="num" aria-sort={sort?.key === m.metric ? (sort.down ? "descending" : "ascending") : undefined}>
            <button className="linkish" style={{ color: "inherit", textDecoration: "none" }} onClick={() => setSort({ key: m.metric, down: sort?.key === m.metric ? !sort.down : true })}>{cap(metricLabel(m.metric)) as string}{sort?.key === m.metric ? (sort.down ? " ↓" : " ↑") : ""}</button></th>)}<th>Fails by</th></tr></thead><tbody>
            {rows.slice(0, more).map((i) => (<tr key={pop.ids[i]} className={`click ${picked === pop.ids[i] ? "selected" : ""}`} tabIndex={0} onClick={() => pick(pop.ids[i])} onKeyDown={(e) => { if (e.key === "Enter") pick(pop.ids[i]); }}>
              <td>{pop.ids[i]}</td><td>{!pop.valid[i] ? <Badge kind="warn">not simulated</Badge> : pop.passed[i] ? <Badge kind="ok">passes</Badge> : <Badge kind="bad">fails</Badge>}</td>
              {metrics.map((m) => { const v = pop.metrics[m.metric]?.[i]; return <td key={m.metric} className={`num ${v != null && (m.op === "<=" ? v > m.limit : v < m.limit) ? "neg" : ""}`}>{metricFmt(m.metric, v)}</td>; })}
              <td className="muted">{pop.categories[i].map(words).join(", ")}</td></tr>))}
          </tbody></table></div>
          {rows.length > more && <p className="small muted" style={{ padding: "10px 8px" }}>{more} of {whole(rows.length)} shown. <button className="linkish" onClick={() => setMore(more + 200)}>Show more</button></p>}</>)}
      </Panel>
      {judging && row && <Judge id={id} name={row.name} constraints={cons} metrics={stored} onClose={() => setJudging(false)} />}
      {longer && row && <Extend exp={row} onClose={() => setLonger(false)} />}
    </Screen>
  );
}

/** The population along one metric. Moving the limit asks what another requirement would have given. */
function Explorer({ c, items, unit, k, moved, onMove, picked, onPick, independent }: { c: Constraint; items: { id: string; v: number; other?: boolean }[]; unit: string; k: number;
  moved: number | null; onMove: (v: number | null) => void; picked: string | null; onPick: (id: string) => void; independent: boolean }) {
  const own = c.limit * k, limit = moved ?? own, up = c.op === "<=";
  const sorted = useMemo(() => items.map((d) => d.v).sort((a, b) => a - b), [items]);
  const n = sorted.length, meet = sorted.filter((v) => (up ? v <= limit : v >= limit)).length;
  const at = quantile(sorted, up ? 0.95 : 0.05);
  const others = items.filter((d) => d.other).length;
  const interval = independent ? wilson(meet, n) : null;
  return (
    <Panel title={`${cap(metricLabel(c.metric)) as string} of every assembly`}>
      <div className="keys"><span className="key"><i className="dot" style={{ background: "var(--data)" }} />meets this limit</span><span className="key"><i className="dot" style={{ background: "var(--fail)" }} />does not</span>
        {others > 0 && <span className="key"><i className="dot" style={{ background: "none", border: "1.5px solid var(--fail)" }} />meets it, fails another requirement</span>}</div>
      <Population items={items} limit={limit} op={c.op} onLimit={(v) => onMove(Math.abs(v - own) < 1e-12 ? null : v)} unit={unit} label={cap(metricLabel(c.metric)) as string} picked={picked} onPick={onPick} height={264} />
      <p className="note" aria-live="polite">{moved === null ? <>Drag the limit to try another one, or choose an assembly to see it move. </> : <>
        With a limit of {sign(c.op)} {fmt(limit)} {unit}, <b style={{ color: "var(--text)" }}>{whole(meet)} of {whole(n)}</b> would meet this requirement: {pct(meet / n)}{interval && <>, interval {range(interval)}</>}. </>}
        95 % of the assemblies are {up ? "at or below" : "at or above"} {fmt(at)} {unit}.{moved !== null && <> <button className="linkish" onClick={() => onMove(null)}>Back to {fmt(own)} {unit}</button></>}</p>
    </Panel>
  );
}

/** One assembly: simulated again, played back, with what is unusual about its parts. */
function Assembly({ experimentId, scenario, constraints, onClose }: { experimentId: string; scenario: string; constraints: Constraint[]; onClose?: () => void }) {
  const go = useApp((s) => s.go);
  const model = useModel();
  const r = useAsync(() => api.replay(experimentId, scenario, true), [experimentId, scenario]);
  const [last, setLast] = useState<Replay | null>(null);
  useEffect(() => { if (r.data) setLast(r.data); }, [r.data]);
  const d = r.data ?? last;   // the one before stays while the next is worked out
  return (
    <Panel title={<>Assembly {scenario} {d && r.data && (d.stored.passed ? <Badge kind="ok">passes</Badge> : d.stored.valid ? <Badge kind="bad">fails</Badge> : <Badge kind="warn">not simulated</Badge>)}</>}
      actions={<>{r.loading && <Spinner />}{onClose && d && !d.stored.passed && d.stored.valid && <button className="btn small" onClick={() => go("investigate")}>Find the cause</button>}{onClose && <button className="btn ghost small" onClick={onClose}>Close</button>}</>}>
      {r.error ? <Alert kind="bad">{r.error}</Alert> : !d ? <Spinner label="Simulating it again" /> : (<>
        {!d.reproduced && <Alert kind="bad">The new simulation does not give the stored result. It differs in {Object.keys(d.differences).map(metricLabel).join(", ") || "its verdict"}.</Alert>}
        {(() => {
          const aside = (<>
            <div><h3>Against the requirements</h3><table className="grid"><tbody>{constraints.map((c) => { const x = d.stored.constraints[c.name]; return x && <tr key={c.name}><td>{nameOf(c.name)}</td><td className={`num ${x.passed ? "" : "neg"}`}>{metricFmt(c.metric, x.value)}</td><td className="num faint">{sign(c.op)} {metricFmt(c.metric, c.limit)}</td></tr>; })}
              {d.stored.failures.filter((f) => f.severity === "assembly_violation").map((f, i) => <tr key={i}><td colSpan={3} className="neg">{f.constraint}</td></tr>)}</tbody></table></div>
            <div><h3>Dimensions furthest from the design</h3><table className="grid"><tbody>{d.deviations.slice(0, 7).map((v) => <tr key={v.tolerance} title={`${v.tolerance}: ${fmt(v.actual, 6)} ${unitText(v.unit)}, designed ${fmt(v.nominal, 6)}`}><td>{nameOf(v.tolerance)}</td><td className="num">{signed(v.deviation, 2)} {unitText(v.unit)}</td><td className="mid" style={{ width: 84 }}><ZoneMark at={v.zone_fraction} ok={v.in_spec} /></td></tr>)}</tbody></table>
              <p className="small faint" style={{ marginTop: 6 }}>Each mark shows where the part lies in its tolerance zone.{Object.keys(d.stored.operating).length > 0 && ` Run with ${Object.entries(d.stored.operating).map(([k, v]) => `${plainName(k)} ${fmt(v, 3)}`).join(", ")}.`}</p></div></>);
          const run = { valid: true, metrics: d.replayed.metrics, message: "", trace: d.replayed.trace ?? {}, measurements: [], joints: d.replayed.trace_joints, focus: d.replayed.trace_focus };
          return model.data && d.replayed.motion?.t && d.replayed.trace ? <MotionReplay model={model.data} run={run} motion={d.replayed.motion} failed={!d.stored.passed} aside={aside} /> : <div style={{ maxWidth: 420 }}>{aside}</div>;
        })()}
      </>)}
    </Panel>
  );
}

/** The same on other screens; without a way to close it, it belongs to the screen. */
export const ScenarioReplay = Assembly;
