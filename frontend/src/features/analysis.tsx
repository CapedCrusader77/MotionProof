// What moves a result, how bad it can get, which tolerances to spend money on, and what a change would do.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { isActive, useAsync, useJob } from "../hooks/useAsync";
import { useExperiment, useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Allocation, Analysis, Comparison, Minimised, Oat, PopulationBudget, SimResult, Sobol, WorstCase } from "../lib/types";
import { nameOf, plainName, unitText, words } from "../lib/names";
import { Coming } from "../components/Sketch";
import { Alert, Badge, Empty, Field, Load, NeedSelection, Num, Panel, Screen, Spinner, Stat, Tabs, cap, fmt, metricFmt, metricLabel, metricUnit, pct, signed } from "../components/ui";
import { HBars, Lines, Points, Rate, ZoneMark } from "../components/charts";
import { MotionReplay } from "../components/MotionReplay";
import { TraceCharts } from "../components/TraceCharts";

export const NoExperiment = () => <NeedSelection what="experiment" />;
const label = (m: string) => cap(metricLabel(m)) as string;
const OPERATING: Record<string, string> = { "op.payload_mass": "kg", "op.temperature_change": "K" };
/** The unit of something that varies: of a tolerance as its file says, of a condition of use as the task says. */
export const useUnits = () => { const m = useModel(); return (id: string) => OPERATING[id] ?? unitText(m.data?.spec.tolerances.find((t) => t.id === id)?.unit); };
const range = (i: [number, number]) => `${(100 * i[0]).toFixed(0)} to ${(100 * i[1]).toFixed(0)}\u202f%`;

function MetricSelect({ metrics, value, onChange }: { metrics: string[]; value: string; onChange: (m: string) => void }) {
  return <select value={value} onChange={(e) => onChange(e.target.value)} aria-label="Performance metric">
    {metrics.map((m) => <option key={m} value={m}>{label(m)}</option>)}</select>;
}

function useDefaultMetric(a: Analysis | null, exp: ReturnType<typeof useExperiment>["data"]) {
  const [metric, setMetric] = useState("");
  useEffect(() => {
    if (!a || !exp || (metric && a.metrics.includes(metric))) return;   // both are there: the first requirement decides
    setMetric(exp.manifest.config.constraints[0]?.metric ?? a.metrics[0] ?? "");
  }, [a, exp, metric]);
  return [metric, setMetric] as const;
}

/** Launch a background analysis and reload its stored result when the job ends. */
export function useAnalysis<R>(experimentId: string | null, name: string) {
  const file = useAsync(experimentId ? () => api.analysisFile<R>(experimentId, name) : null, [experimentId, name]);
  const [jobId, setJobId] = useState<string | null>(null);
  const notify = useApp((s) => s.notify);
  useEffect(() => { if (file.data?.job && isActive(file.data.job)) setJobId(file.data.job.id); }, [file.data]);
  const job = useJob(jobId, (j) => { if (j.status === "failed") notify("error", j.error ?? "Analysis failed"); file.reload(); });
  const start = async (body: Record<string, unknown>) => {
    if (!experimentId) return;
    try { setJobId((await api.optimise(experimentId, { kind: name, ...body })).id); } catch (e) { notify("error", (e as Error).message); }
  };
  const cancel = () => { if (jobId) void api.cancelJob(jobId); };
  return { result: file.data?.result ?? null, loading: file.loading, job, busy: isActive(job), start, cancel };
}

/** How far a job is, with a way to stop it. Nothing while none runs. */
export function JobLine({ job, onCancel, noun = "simulations" }: { job: ReturnType<typeof useJob>; /** only for work that can be stopped */ onCancel?: () => void; noun?: string }) {
  if (!isActive(job)) return null;
  const p = job!.progress, known = typeof p.done === "number" && typeof p.total === "number" && p.total > 0;
  return (
    <div className="job" role="status"><div className="row center"><span className="grow small">{known ? `${p.done} of ${p.total} ${noun}` : job!.status === "queued" ? "Waiting for another run" : "Running"}</span>{onCancel && <button className="btn ghost small" onClick={onCancel}>Cancel</button>}</div>
      <div className={`progress ${known ? "" : "unknown"}`}><div style={{ width: known ? `${Math.min(100, (100 * (p.done as number)) / (p.total as number))}%` : "30%" }} /></div></div>);
}
/** The foot of a settings pane: the one button that starts the work, and how far it is. */
export function RunFoot({ a, text, disabled, onRun, noun, children }: { a: { job: ReturnType<typeof useJob>; busy: boolean; cancel?: () => void }; text: string; disabled?: boolean; onRun: () => void; noun?: string; children?: React.ReactNode }) {
  return <>{children}<JobLine job={a.job} onCancel={a.cancel} noun={noun} /><button className="btn primary" disabled={a.busy || disabled} onClick={onRun}>{a.busy ? "Running…" : text}</button></>;
}

/** Several names to choose from, by their plain names. */
export function Picks({ items, value, onChange, name, extra }: { items: string[]; value: string[]; onChange: (v: string[]) => void; name: string; extra?: (id: string) => React.ReactNode }) {
  const [find, setFind] = useState("");
  const shown = items.filter((t) => nameOf(t).toLowerCase().includes(find.toLowerCase()) || t.includes(find));
  return (
    <div className="picks" role="group" aria-label={name}>
      <div className="picks-head"><input className="input" placeholder="Find" aria-label={`Find in ${name.toLowerCase()}`} value={find} onChange={(e) => setFind(e.target.value)} /><span className="small muted nowrap">{value.length} of {items.length}</span>
        <button className="btn ghost small" onClick={() => onChange(value.length ? [] : shown)}>{value.length ? "None" : "All"}</button></div>
      <div className="picks-list">{shown.map((t) => <div key={t} className="row center"><label className="check grow" title={t}><input type="checkbox" checked={value.includes(t)} onChange={(e) => onChange(e.target.checked ? [...value, t] : value.filter((x) => x !== t))} /><span>{nameOf(t)}</span></label>{extra?.(t)}</div>)}</div>
    </div>);
}

// ---------------------------------------------------------------- sensitivity

type SensTab = "rank" | "regression" | "mechanism" | "oat" | "sobol";

/** The same question for the physics instead of the dimensions: would it pass without backlash? */
function Mechanisms({ experimentId }: { experimentId: string }) {
  const [samples, setSamples] = useState(60);
  const a = useAnalysis<PopulationBudget>(experimentId, "budget"), r = a.result?.mechanisms ? a.result : null;
  const rows = [...(r?.mechanisms ?? [])].sort((x, y) => (y.pass_fraction ?? 0) - (x.pass_fraction ?? 0)), top = rows[0];
  const sure = (m: (typeof rows)[number]) => m.p_value < 0.05;
  return (
    <Panel title={r && top ? (top.fixed > top.broken ? `Without ${top.title.toLowerCase()} ${top.passed} of ${top.scenarios} would pass, instead of ${r.passed}` : "No single mechanism decides how many pass") : "How many would pass without backlash, friction or windup?"}
      actions={<><label className="row center muted" style={{ gap: 8 }}>Assemblies<div style={{ width: 84 }}><Num ariaLabel="Assemblies to simulate again" value={samples} min={10} max={5000} step={10} onChange={setSamples} /></div></label>
        <button className="btn primary" disabled={a.busy || !(samples >= 10)} onClick={() => void a.start({ samples })}>{r ? "Run again" : "Run"}</button></>}>
      <JobLine job={a.job} onCancel={a.cancel} />
      {!r ? !a.busy && <Coming title="Not run yet" kind="rates" sees="how many would pass without each mechanism">Simulates the same assemblies again, each time with one mechanism taken out, and compares every assembly with itself. That tells whether to look for a better gear pair, a stiffer gearbox or another bearing.</Coming> : (<>
        <div className="table-wrap"><table className="grid"><thead><tr><th>Without</th><th className="num">Pass</th><th className="wide-only" style={{ width: "26%", minWidth: 130 }}>with 95 % interval, as it is dashed</th><th className="num">Now pass</th><th className="num">Now fail</th><th>What helps</th></tr></thead><tbody>
          {rows.map((m) => <tr key={m.key}><td><b style={{ fontWeight: 600 }}>{m.title}</b></td><td className="num">{pct(m.pass_fraction)}</td><td className="mid wide-only"><Rate value={m.pass_fraction} interval={m.interval} target={r.pass_fraction ?? undefined} tone={sure(m) ? (m.fixed > m.broken ? "ok" : "fails") : "open"} /></td>
            <td className="num" title={`Exact sign test: p = ${fmt(m.p_value, 2)}`}>{m.fixed}</td><td className={`num ${m.broken ? "neg" : ""}`}>{m.broken}</td><td className="muted">{m.fixed > m.broken ? cap(m.cure) : ""}</td></tr>)}</tbody></table></div>
        <p className="note">From {r.scenarios} assemblies, of which {r.passed} pass as they are ({pct(r.pass_fraction)}). A grey mark may be chance: too few of them change sides. Windup is not taken out but cut to a tenth, by a gearbox ten times as stiff.</p></>)}
    </Panel>);
}

export function SensitivityScreen() {
  const { experimentId } = useApp();
  const exp = useExperiment();
  const base = useAsync(experimentId ? () => api.analysis(experimentId) : null, [experimentId]);
  const [metric, setMetric] = useDefaultMetric(base.data, exp.data);
  const a = useAsync(experimentId && metric ? () => api.analysis(experimentId, metric) : null, [experimentId, metric]);
  const [tab, setTab] = useState<SensTab>("rank");
  const [param, setParam] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const unitOf = useUnits();
  const oat = useAnalysis<Oat>(experimentId, "one_at_a_time");
  const sobol = useAnalysis<Sobol>(experimentId, "sobol");
  const [baseSamples, setBaseSamples] = useState(32);
  if (!experimentId) return <NoExperiment />;
  const [k, u] = metricUnit(metric);
  const s = a.data?.sensitivity;
  // the finding: what stands out, in either of the two ways a dimension can matter
  const strong = [...(s?.rank_correlation.rows ?? []).filter((r) => !r.note && (r.interval[0] > 0 || r.interval[1] < 0)).map((r) => ({ p: r.parameter, v: Math.abs(r.rho) })), ...(s?.symmetric?.rows ?? []).map((r) => ({ p: r.parameter, v: Math.abs(r.rho_size) }))].sort((x, y) => y.v - x.v);
  const lead = strong.filter((r, i) => i < 3 && r.v > 0.75 * strong[0].v && strong.findIndex((q) => q.p === r.p) === i).map((r) => plainName(r.p));
  const title = !s ? "What drives a result" : !strong.length ? `No single dimension stands out for the ${metricLabel(metric)}` : `${label(metric)} depends most on ${lead.length > 1 ? `${lead.slice(0, -1).join(", ")} and ${lead[lead.length - 1]}` : lead[0]}`;
  const bad = (baseSamples & (baseSamples - 1)) !== 0 || !(baseSamples >= 8);
  return (
    <Screen title={title} about={s ? `From the ${s.scenarios.toLocaleString("en-GB")} assemblies already simulated. A trend among them is a strong hint, not proof of a cause. The last three tabs simulate again to find causes.` : undefined}
      actions={base.data && <Field label="Result to explain"><div style={{ width: 260 }}><MetricSelect metrics={base.data.metrics} value={metric} onChange={(m) => { setMetric(m); setParam(null); }} /></div></Field>}>
      <Tabs tabs={[["rank", "Rank correlation"], ["regression", "Regression and interactions"], ["mechanism", "By mechanism"], ["oat", "One-at-a-time"], ["sobol", "Sobol indices"]]} value={tab} onChange={setTab} />
      {(tab === "rank" || tab === "regression") && <Load state={a} label="Analysing">{(d) => {
        const sens = d.sensitivity;
        if (!sens) return <Empty title="Choose a result to explain" />;
        const ranked = sens.rank_correlation.rows.filter((r) => !r.note), top = all ? ranked : ranked.slice(0, 14);
        const shown = param ?? top[0]?.parameter ?? null, row = sens.rank_correlation.rows.find((r) => r.parameter === shown);
        const both = sens.symmetric?.rows ?? [], twin = both.find((r) => r.parameter === shown);
        const sc = shown ? d.scatter?.[shown] : undefined;
        return tab === "rank" ? (
          <div className="grid2">
            <Panel title="How closely it follows each dimension">
              <HBars rows={top.map((r) => ({ name: r.parameter, title: nameOf(r.parameter), value: r.rho, lo: r.interval[0], hi: r.interval[1] }))} domain={[-1, 1]} label="Spearman rank correlation, 95 % interval" picked={shown} onPick={setParam} />
              <p className="note">1: it always rises with the dimension, −1: it always falls. A hollow mark may be no trend at all.{ranked.length > 14 && <> <button className="linkish" onClick={() => setAll(!all)}>{all ? "Show the strongest" : `Show all ${ranked.length}`}</button></>}</p>
              {both.length > 0 && <Alert kind="warn">{both.slice(0, 6).map((r, i) => <span key={r.parameter}>{i > 0 && (i === Math.min(6, both.length) - 1 ? " and " : ", ")}<button className="linkish" onClick={() => setParam(r.parameter)}>{i === 0 ? nameOf(r.parameter) : plainName(r.parameter)}</button></span>)} matter{both.length === 1 && "s"} more than the marks above say: a deviation to either side has the same effect, so the plain trend cancels out.</Alert>}
            </Panel>
            <Panel title={shown ? `${label(metric)} against ${plainName(shown)}` : "Response"}>
              {sc ? <Points points={sc.x.map((x, i) => ({ x, y: sc.y[i] * k, ok: sc.passed[i] }))} xLabel={shown ? `${nameOf(shown)}${unitOf(shown) ? `, ${unitOf(shown)}` : ""}` : ""} yLabel={`${label(metric)}${u ? `, ${u}` : ""}`} height={360} />
                : <Empty title="No points for this one">They are kept for the six dimensions with the closest link.</Empty>}
              {row && <p className="note">{row.note ? `${cap(row.note) as string}.` : row.direction.startsWith("not") ? `No clear trend: ${signed(row.rho, 2)}, from ${signed(row.interval[0], 2)} to ${signed(row.interval[1], 2)}.` : `It ${row.rho > 0 ? "rises" : "falls"} with this value: ${signed(row.rho, 2)}, from ${signed(row.interval[0], 2)} to ${signed(row.interval[1], 2)}.`}{twin && ` With the distance from the middle: ${signed(twin.rho_size, 2)}.`} Red marks are assemblies that fail a requirement.</p>}
            </Panel>
          </div>
        ) : (
          <div className="grid2">
            <Panel title="Share of the spread each explains">
              {sens.regression.r_squared == null ? <Empty title="Not available">{sens.regression.note}</Empty> : (<>
                <HBars rows={sens.regression.coefficients.slice(0, 12).map((c) => ({ name: c.parameter, title: nameOf(c.parameter), value: 100 * c.src_squared }))} label="Squared standardised coefficient" unit="%" picked={param} onPick={setParam} />
                <p className="note">Straight lines through all dimensions at once explain {pct(sens.regression.r_squared, 0)} of the spread.{sens.regression.r_squared <= 0.8 && " The rest is curved, or comes from dimensions acting together, so read these shares as a rough guide."}</p></>)}
            </Panel>
            <Panel title="Do two of them act together?">
              {sens.interactions.pairs.length === 0 ? <Empty title="Not screened">{sens.interactions.note}</Empty> : (<>
                <p className="note" style={{ marginTop: 0 }}>With products of two dimensions added, the lines explain {pct(sens.interactions.r_squared_with_pairs, 0)} instead of {pct(sens.interactions.r_squared_linear, 0)}. {(sens.interactions.r_squared_with_pairs ?? 0) - (sens.interactions.r_squared_linear ?? 0) > 0.05 ? "That gain means that some act together." : "That is hardly more: they act mostly on their own."}</p>
                <div className="table-wrap"><table className="grid"><thead><tr><th>Pair</th><th className="num">Standardised coefficient</th></tr></thead><tbody>
                  {sens.interactions.pairs.slice(0, 10).map((p, i) => <tr key={i}><td>{nameOf(p.parameters[0])} × {plainName(p.parameters[1])}</td><td className="num">{signed(p.coefficient, 3)}</td></tr>)}</tbody></table></div></>)}
            </Panel>
          </div>);
      }}</Load>}
      {tab === "mechanism" && <Mechanisms experimentId={experimentId} />}
      {tab === "oat" && <Panel title="Each dimension alone, from its lower to its upper limit" actions={<button className="btn primary" disabled={oat.busy || !metric} onClick={() => oat.start({ metric })}>{oat.result ? "Run again" : "Run"} for {metricLabel(metric)}</button>}>
        <JobLine job={oat.job} onCancel={oat.cancel} />
        {!oat.result ? !oat.busy && <Coming title="Not run yet" kind="bars" sees="how far each dimension alone moves the result across its zone">Two new simulations for every dimension and one for the nominal machine. It shows what each does on its own; what they do together, it cannot show.</Coming> : (() => { const [f, unit] = metricUnit(oat.result.metric); return (<>
          {oat.result.metric !== metric && <Alert kind="info">This run is about the {metricLabel(oat.result.metric)}.</Alert>}
          <HBars rows={oat.result.rows.slice(0, 16).map((r) => ({ name: r.parameter, title: nameOf(r.parameter), value: r.swing * f }))} label={`Change of the ${metricLabel(oat.result.metric)}${unit ? `, ${unit}` : ""}`} />
          <p className="note">The nominal machine: {metricFmt(oat.result.metric, oat.result.rows[0]?.response_nominal)}.</p></>); })()}
      </Panel>}
      {tab === "sobol" && <Panel title="Share of the variance each dimension causes" actions={<><label className="row center muted" style={{ gap: 8 }}>Base samples<div style={{ width: 84 }}><Num ariaLabel="Base samples (power of 2)" value={baseSamples} min={8} max={1024} step={1} onChange={setBaseSamples} /></div></label>
        <button className="btn primary" disabled={sobol.busy || !metric || bad} onClick={() => sobol.start({ metric, base_samples: baseSamples })}>{sobol.result ? "Run again" : "Run"}</button></>}>
        <JobLine job={sobol.job} onCancel={sobol.cancel} />
        {bad && <Alert kind="warn">The number of base samples must be a power of two, 8 or more.</Alert>}
        {!sobol.result ? !sobol.busy && <Coming title="Not run yet" kind="bars" sees="the share of the variance that belongs to each dimension">Splits the variance of the result among the dimensions, together with what they only do in combination. It takes base samples × (dimensions + 2) new simulations and needs dimensions that vary independently.</Coming> : (<>
          {sobol.result.metric !== metric && <Alert kind="info">This run is about the {metricLabel(sobol.result.metric)}.</Alert>}
          <div className="grid2"><HBars rows={sobol.result.indices.slice(0, 14).map((r) => ({ name: r.parameter, title: nameOf(r.parameter), value: r.total_order, lo: r.total_order_interval[0], hi: r.total_order_interval[1] }))} label="Total order index, 95 % interval" />
            <div className="table-wrap"><table className="grid"><thead><tr><th>Dimension</th><th className="num">Alone</th><th className="num">95 % interval</th><th className="num">With others</th></tr></thead><tbody>
              {sobol.result.indices.slice(0, 14).map((r) => <tr key={r.parameter}><td>{nameOf(r.parameter)}</td><td className="num">{fmt(r.first_order, 2)}</td><td className="num muted">{fmt(r.first_order_interval[0], 2)} to {fmt(r.first_order_interval[1], 2)}</td><td className="num">{fmt(r.interaction_share, 2)}</td></tr>)}</tbody></table></div></div>
          <p className="note">{sobol.result.method}, {sobol.result.evaluations.toLocaleString("en-GB")} simulations.</p></>)}
      </Panel>}
    </Screen>
  );
}

// ---------------------------------------------------------------- worst case

export function WorstCaseScreen() {
  const { experimentId } = useApp();
  const exp = useExperiment(), model = useModel();
  const base = useAsync(experimentId ? () => api.analysis(experimentId) : null, [experimentId]);
  const [metric, setMetric] = useDefaultMetric(base.data, exp.data);
  const [direction, setDirection] = useState("maximise");
  const [algorithm, setAlgorithm] = useState("differential_evolution");
  const [budget, setBudget] = useState(300);
  const [seed, setSeed] = useState(0);
  const [all, setAll] = useState(false);
  const wc = useAnalysis<WorstCase>(experimentId, "worst_case");
  const mini = useAnalysis<Minimised>(experimentId, "minimise");
  const unitOf = useUnits();
  const r = wc.result?.confirmation ? wc.result : null;
  // the settings beside a stored result are those it came from
  useEffect(() => { if (r) { setMetric(r.metric); setDirection(r.direction); setAlgorithm(r.algorithm); setSeed(r.seed); } }, [wc.result]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!experimentId) return <NoExperiment />;
  const f = r ? metricUnit(r.metric) : [1, ""] as [number, string];
  const essential = mini.result?.status === "minimised" ? mini.result.essential_parameters : null;
  const at = (name: string) => { const [lo, hi] = r!.bounds[name]; return hi > lo ? (r!.configuration[name] - lo) / (hi - lo) : 0.5; };
  // what lies furthest from the design comes first; what the failure needs comes before that
  const rows = r ? Object.keys(r.configuration).sort((x, y) => Number(!!essential?.[y]) - Number(!!essential?.[x]) || Math.abs(at(y) - 0.5) - Math.abs(at(x) - 0.5)) : [];
  const run: SimResult | null = r?.confirmation.trace ? { valid: true, metrics: r.confirmation.metrics, message: "", trace: r.confirmation.trace, measurements: [], joints: r.confirmation.trace_joints, focus: r.confirmation.trace_focus } : null;
  return (
    <Screen title={r ? `At worst, ${metricLabel(r.metric)} ${r.direction === "maximise" ? "reaches" : "falls to"} ${metricFmt(r.metric, r.confirmed_value)}` : "Worst case"}
      about={r ? <>The nominal machine has {metricFmt(r.metric, r.nominal_value)}. This is the worst assembly found in {r.evaluations.toLocaleString("en-GB")} tries, not a proven maximum: a longer search may find a worse one.</> : "Searches the tolerance zones for the one assembly with the worst result. What it proposes is simulated once more before it is reported."}
      leftLabel="Search" leftWidth={284} left={<Panel title="Search">
        <div className="col" style={{ gap: 14 }}>
          <Field label="Objective metric">{base.data ? <MetricSelect metrics={base.data.metrics} value={metric} onChange={setMetric} /> : <Spinner />}</Field>
          <Field label="Worst means"><select value={direction} onChange={(e) => setDirection(e.target.value)}><option value="maximise">as large as possible</option><option value="minimise">as small as possible</option></select></Field>
          <Field label="Method"><select value={algorithm} onChange={(e) => setAlgorithm(e.target.value)}><option value="differential_evolution">Differential evolution</option><option value="random">Random search</option><option value="corners">Every dimension at a limit</option></select></Field>
          <Field label="Evaluation budget"><Num value={budget} min={10} max={20000} step={1} onChange={setBudget} /></Field>
          <Field label="Seed"><Num value={seed} step={1} onChange={setSeed} /></Field>
        </div></Panel>}
      leftFoot={<RunFoot a={wc} text="Search" disabled={!metric || !(budget >= 10)} onRun={() => wc.start({ metric, direction, algorithm, budget, seed })} />}>
      {!r ? !wc.busy && <Coming title="No search yet" kind="search" sees="the search climbing to the worst assembly the tolerances allow">Choose on the left what is to be as bad as possible. Random draws hardly ever meet the worst combination; a search goes there.</Coming> : (<>
        <div className="grid4">
          <Stat label="Nominal machine" value={metricFmt(r.metric, r.nominal_value)} />
          <Stat label="Worst found" value={metricFmt(r.metric, r.confirmed_value)} tone={r.is_failure ? "neg" : undefined} sub={r.nominal_value ? `${fmt(r.confirmed_value / r.nominal_value, 3)} times the nominal` : undefined} />
          <Stat label="Fresh confirmation run" value={r.confirmation_matches ? "matches" : "differs"} tone={r.confirmation_matches ? undefined : "neg"} />
          <Stat label="Requirements" value={r.is_failure ? "missed" : "all met"} tone={r.is_failure ? "neg" : undefined} sub={r.confirmation.failures.slice(0, 2).map((x) => (x.name ? plainName(x.name) : x.constraint)).join(", ") || undefined} />
        </div>
        {run && <Panel title="The worst assembly in motion">
          {model.data && r.confirmation.motion?.t ? <MotionReplay model={model.data} run={run} motion={r.confirmation.motion} failed={r.is_failure} /> : <TraceCharts r={run} />}</Panel>}
        <div className="grid2">
          <Panel title="How it is made" foot={rows.length > 12 && <button className="linkish" onClick={() => setAll(!all)}>{all ? "Show the most extreme" : `Show all ${rows.length}`}</button>}>
            <div className="table-wrap"><table className="grid"><thead><tr><th>Dimension</th><th className="num">Design</th><th className="num">This one</th><th>In its zone</th></tr></thead><tbody>
              {(all ? rows : rows.slice(0, 12)).map((name) => <tr key={name}><td title={name}>{nameOf(name)}{essential?.[name] && <> <Badge kind="bad">needed</Badge></>}</td><td className="num muted">{fmt(r.nominal[name], 5)}</td><td className="num">{fmt(r.configuration[name], 5)} <span className="faint">{unitOf(name)}</span></td><td className="mid" style={{ width: 84 }}><ZoneMark at={at(name)} ok={!essential?.[name]} /></td></tr>)}
            </tbody></table></div></Panel>
          <div className="col" style={{ gap: 26 }}>
            <Panel title="How the search went">
              <Lines data={r.history.filter((h) => h.best !== null).map((h) => ({ n: h.evaluation, best: (h.best ?? 0) * f[0], value: (h.value ?? NaN) * f[0] }))} x="n" xLabel="Tries"
                yLabel={`${label(r.metric)}${f[1] ? `, ${f[1]}` : ""}`} series={[{ key: "value", name: "tried", color: "var(--border-strong)" }, { key: "best", name: "worst so far", color: "var(--data)" }]} height={220} />
            </Panel>
            <Panel title="Which deviations does the failure need?">
              {!r.is_failure ? <p className="muted">None: even this assembly meets every requirement.</p> : (<>
                {essential && <p style={{ marginBottom: 12 }}>{Object.keys(essential).length} of {Object.keys(r.configuration).length} deviations are enough{mini.result!.confirmed ? ", confirmed by a simulation" : "; the confirming simulation did not fail, so take this with care"}: {Object.keys(essential).map(plainName).join(", ")}. All others may return to their design value.</p>}
                {!essential && <p className="muted" style={{ marginBottom: 12 }}>Sets one deviation after another back to its design value as long as the assembly still fails. What remains is the cause.</p>}
                <JobLine job={mini.job} onCancel={mini.cancel} />
                <button className="btn" disabled={mini.busy} onClick={() => mini.start({})}>{essential ? "Reduce again" : "Reduce to the cause"}</button></>)}
            </Panel>
          </div>
        </div>
      </>)}
    </Screen>
  );
}

// ---------------------------------------------------------------- optimisation

const SCALABLE = ["uniform", "normal", "truncated_normal"];
const candidate = (id: string) => (id === "current" ? "Today's tolerances" : words(id));

export function OptimisationScreen() {
  const { experimentId, modelId } = useApp();
  const exp = useExperiment();
  const tols = useAsync(modelId ? () => api.tolerances(modelId) : null, [modelId]);
  const base = useAsync(experimentId ? () => api.analysis(experimentId) : null, [experimentId]);
  const [metric, setMetric] = useDefaultMetric(base.data, exp.data);
  const [chosen, setChosen] = useState<string[]>([]);
  const [costs, setCosts] = useState<Record<string, number>>({});
  const [candidates, setCandidates] = useState(12);
  const [samples, setSamples] = useState(60);
  const [target, setTarget] = useState(95);
  const al = useAnalysis<Allocation>(experimentId, "allocation");
  const [pick, setPick] = useState<string | null>(null);
  // the settings beside a stored result are those it came from
  useEffect(() => { const a = al.result; if (a?.status !== "completed") return; setTarget(Math.round(1000 * a.target_pass_fraction) / 10); setCandidates(a.candidates.length); setSamples(a.candidates[0]?.valid ?? 60); setChosen(a.tolerances); }, [al.result]);
  if (!experimentId) return <NoExperiment />;
  const scalable = (tols.data?.tolerances ?? []).filter((t) => SCALABLE.includes(t.distribution.type)).map((t) => t.id);
  const priced = chosen.some((c) => costs[c] > 0);
  const start = () => al.start({ allocation: { tolerances: chosen, candidates, samples, verify_samples: Math.max(4 * samples, 100), seed: 0, objective_metric: metric, target_pass_fraction: target / 100,
    costs: Object.fromEntries(chosen.filter((c) => Number.isFinite(costs[c]) && costs[c] > 0).map((c) => [c, { coefficient: costs[c] }])) } });
  const r = al.result?.status === "completed" ? al.result : null, v = r?.verification;
  const sel = r?.candidates.find((c) => c.id === (pick ?? r.recommended ?? "current"));
  const now = r?.candidates.find((c) => c.id === "current");
  return (
    <Screen title={!r ? "Which tolerances to pay for" : !r.recommended ? `No candidate reaches ${pct(r.target_pass_fraction, 0)}` : v?.meets_target ? `${candidate(r.recommended)} reaches ${pct(v.pass_fraction)}, checked with fresh assemblies` : `${candidate(r.recommended)} looked good, but fresh assemblies reach only ${pct(v?.pass_fraction)}`}
      about={r ? `${now ? `Today's tolerances reach ${pct(now.pass_fraction)}. ` : ""}Every candidate widens or narrows ${r.tolerances.length} tolerances and is built with the same random parts, so differences come from the tolerances and not from luck.` : "Widens some tolerances and narrows others, simulates each combination, and shows which gives the most for its cost."}
      leftLabel="Settings" leftWidth={344} left={<>
        <Panel title="Aim"><div className="form">
          <Field label="Also keep small" wide>{base.data ? <MetricSelect metrics={base.data.metrics} value={metric} onChange={setMetric} /> : <Spinner />}</Field>
          <Field label="Must pass (%)"><Num value={target} min={1} max={100} onChange={setTarget} /></Field>
          <Field label="Candidates"><Num value={candidates} min={2} max={200} step={1} onChange={setCandidates} /></Field>
          <Field label="Assemblies each"><Num value={samples} min={10} max={5000} step={1} onChange={setSamples} /></Field></div></Panel>
        <Panel title="Tolerances that may change">
          <Picks items={scalable} value={chosen} onChange={setChosen} name="Tolerances that may change" extra={(t) => chosen.includes(t) && <div style={{ width: 74 }}><Num value={costs[t] ?? NaN} min={0} onChange={(c) => setCosts({ ...costs, [t]: c })} ariaLabel={`Cost coefficient for ${t}`} /></div>} />
          <p className="note">{chosen.length === 0 ? "Choose the ones you could buy tighter or looser." : priced ? "Cost is the sum of your numbers, each divided by how much wider the tolerance gets. An estimate, not a quotation." : "Beside a chosen tolerance you can say what it costs. Without a number all count the same, and the cost is only a comparison."}</p></Panel></>}
      leftFoot={<RunFoot a={al} text="Compare candidates" disabled={chosen.length === 0 || !metric || !(target > 0 && target <= 100)} onRun={start} />}>
      {!r ? !al.busy && <Coming title={al.result ? "The run was stopped" : "Nothing compared yet"} kind="cost" sees="cost against pass rate for every combination, and the cheapest that is good enough">Choose on the left the tolerances that may become closer or wider.</Coming> : (<>
        <Panel title="What more precision buys">
          <Points points={r.candidates.map((c) => ({ x: c.cost, y: 100 * c.pass_fraction, ok: c.pass_fraction >= r.target_pass_fraction, label: c.id, mark: c.pareto }))} picked={sel?.id} yLimit={100 * r.target_pass_fraction} failBelow
            xLabel={cap(r.cost_label.split(" (")[0]) as string} yLabel="Assemblies that pass, %" height={300} onPick={setPick} describe={(p) => <><b>{fmt(p.y, 3)} %</b> pass<br />cost {fmt(p.x)}<br />{candidate(p.label ?? "")}</>} />
          <p className="note">Diamonds: nothing else is both cheaper and better. Choose one to see its tolerances.</p></Panel>
        <div className="grid2">
          <Panel title="Candidates"><div className="table-wrap" style={{ maxHeight: 360 }}><table className="grid"><thead><tr><th>Candidate</th><th className="num">Cost</th><th className="num">Pass</th><th className="wide-only" style={{ width: 84 }}><span className="sr-only">Details</span></th><th className="num" title={r.objective} style={{ whiteSpace: "normal" }}>{label(metric)}, 95 %</th></tr></thead><tbody>
            {[...r.candidates].sort((x, y) => x.cost - y.cost).map((c) => (<tr key={c.id} className={`click ${sel?.id === c.id ? "selected" : ""}`} tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter") setPick(c.id); }} onClick={() => setPick(c.id)}>
              <td>{candidate(c.id)}{c.id === r.recommended && <> <Badge kind="ok">recommended</Badge></>}</td><td className="num">{fmt(c.cost, 3)}</td><td className="num">{pct(c.pass_fraction)}</td><td className="mid wide-only"><Rate value={c.pass_fraction} interval={c.pass_interval} target={r.target_pass_fraction} /></td><td className="num">{metricFmt(metric, c.objective)}</td></tr>))}
          </tbody></table></div></Panel>
          <Panel title={sel ? `Tolerances of ${sel.id === "current" ? "today" : candidate(sel.id).toLowerCase()}` : "Tolerances"}>
            {sel && <div className="table-wrap"><table className="grid"><thead><tr><th>Dimension</th><th className="num">Width of the zone</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>{Object.entries(sel.scales).map(([t, x]) => <tr key={t}><td title={t}>{nameOf(t)}</td><td className="num">{pct(x, 0)}</td><td className="muted">{x < 0.98 ? "tighter" : x > 1.02 ? "looser" : "as today"}</td></tr>)}</tbody></table></div>}
            {r.recommended && v && <p className="note" style={{ marginTop: 14 }}>{candidate(r.recommended)} was simulated again with {v.valid.toLocaleString("en-GB")} new assemblies: {pct(v.pass_fraction)} pass, {range(v.pass_interval)}. {v.meets_target ? "It meets" : "It does not meet"} the aim of {pct(r.target_pass_fraction, 0)}.</p>}
          </Panel>
        </div>
      </>)}
    </Screen>
  );
}

// ---------------------------------------------------------------- comparison

export function ComparisonScreen() {
  const { experimentId, modelId } = useApp();
  const exp = useExperiment();
  const tols = useAsync(modelId ? () => api.tolerances(modelId) : null, [modelId]);
  const cmp = useAnalysis<Comparison>(experimentId, "comparison");
  const [variants, setVariants] = useState<{ name: string; scale: number; tolerances: string[] }[]>([{ name: "tightened", scale: 0.5, tolerances: [] }]);
  const [samples, setSamples] = useState(100);
  // the settings beside a stored result are those it came from; a variant with several widths has no box here
  useEffect(() => { const c = cmp.result; if (!c) return; setSamples(c.samples);
    const own = Object.entries(c.variants).filter(([n]) => n !== "current").map(([name, v]) => ({ name, scale: Object.values(v.scales)[0] ?? 1, tolerances: Object.keys(v.scales), even: new Set(Object.values(v.scales)).size === 1 }));
    if (own.length && own.every((v) => v.even)) setVariants(own.map(({ name, scale, tolerances }) => ({ name, scale, tolerances }))); }, [cmp.result]);
  if (!experimentId) return <NoExperiment />;
  const scalable = (tols.data?.tolerances ?? []).filter((t) => SCALABLE.includes(t.distribution.type)).map((t) => t.id);
  const ok = variants.every((v) => v.name.trim() && v.name !== "current" && v.tolerances.length > 0 && v.scale > 0) && new Set(variants.map((v) => v.name)).size === variants.length;
  const start = () => cmp.start({ samples, seed: 0, variants: { current: {}, ...Object.fromEntries(variants.map((v) => [v.name, Object.fromEntries(v.tolerances.map((t) => [t, v.scale]))])) } });
  const r = cmp.result;
  const cons = exp.data?.manifest.config.constraints ?? [];
  const shown = r ? [...new Set([...cons.map((c) => c.metric), "backlash", "ee_error_max", "torque_utilisation_peak"])].filter((m) => r.metrics.includes(m)) : [];
  const title = (id: string) => (id === "current" ? "Today" : words(id));
  const now = r?.variants.current, best = r ? Object.entries(r.variants).filter(([n]) => n !== "current").sort((x, y) => (y[1].pass_fraction ?? 0) - (x[1].pass_fraction ?? 0))[0] : undefined;
  return (
    <Screen title={best && now ? (best[1].passed > now.passed ? `“${words(best[0])}” lets ${pct(best[1].pass_fraction)} pass instead of ${pct(now.pass_fraction)}` : "None of the variants does better than today") : "Compare tolerance variants"}
      about="Narrow or widen some tolerances and see what changes. Every variant is built from the same random parts and does the same task."
      leftLabel="Variants" leftWidth={332} left={<>
        {variants.map((v, i) => { const upd = (p: Partial<typeof v>) => setVariants(variants.map((x, j) => (j === i ? { ...x, ...p } : x))); return (
          <Panel key={i} title={`Variant ${i + 1}`} actions={variants.length > 1 && <button className="btn ghost small" onClick={() => setVariants(variants.filter((_, j) => j !== i))}>Remove</button>}>
            <div className="form"><Field label="Variant name"><input className="input" value={v.name} onChange={(e) => upd({ name: e.target.value })} /></Field>
              <Field label="Width of the zones (%)"><Num value={Math.round(v.scale * 1000) / 10} min={5} max={500} onChange={(x) => upd({ scale: x / 100 })} /></Field></div>
            <div style={{ marginTop: 12 }}><Picks items={scalable} value={v.tolerances} onChange={(t) => upd({ tolerances: t })} name="Tolerances to scale" /></div></Panel>); })}
        <Panel><button className="btn" onClick={() => setVariants([...variants, { name: `variant_${variants.length + 1}`, scale: 0.5, tolerances: [] }])}>Add variant</button></Panel></>}
      leftFoot={<RunFoot a={cmp} text="Compare" disabled={!ok || !(samples >= 10)} onRun={start}><div className="row center"><span className="grow small">Assemblies each</span><div style={{ width: 90 }}><Num value={samples} min={10} max={5000} step={1} onChange={setSamples} ariaLabel="Assemblies each" /></div></div></RunFoot>}>
      {!r ? !cmp.busy && <Coming title="Nothing compared yet" kind="rates" sees="the pass rate of every variant with its interval, from the same random parts">Choose on the left which tolerances a variant changes, and by how much. It is compared with today's.</Coming> : (<>
        <Panel title="Assemblies that pass"><div className="table-wrap"><table className="grid"><thead><tr><th>Requirement</th>{Object.keys(r.variants).map((n) => <th key={n} colSpan={2}>{title(n)}</th>)}</tr></thead><tbody>
          <tr><td><b style={{ fontWeight: 600 }}>All requirements met</b></td>{Object.entries(r.variants).map(([n, v]) => [<td key={n} className="num" style={{ width: 70 }}><b>{pct(v.pass_fraction)}</b></td>, <td key={`${n}r`} className="mid" style={{ minWidth: 120 }}><Rate value={v.pass_fraction} interval={v.pass_interval} /></td>])}</tr>
          {cons.map((c) => <tr key={c.name}><td>{nameOf(c.name)}</td>{Object.entries(r.variants).map(([n, v]) => [<td key={n} className="num">{pct(v.constraint_pass_fraction[c.name])}</td>, <td key={`${n}r`} className="mid"><Rate value={v.constraint_pass_fraction[c.name]} /></td>])}</tr>)}
        </tbody></table></div></Panel>
        <Panel title="Results"><div className="table-wrap"><table className="grid"><thead><tr><th>Quantity</th><th><span className="sr-only">Details</span></th>{Object.keys(r.variants).map((n) => <th key={n} className="num">{title(n)}</th>)}</tr></thead><tbody>
          {shown.flatMap((m) => (["mean", "p95", "max"] as const).map((q, i) => <tr key={`${m}${q}`} className={i ? "same" : ""}><td>{i === 0 && label(m)}</td><td className="muted">{q === "p95" ? "95 % at or below" : q === "max" ? "largest" : "mean"}</td>{Object.values(r.variants).map((v, j) => <td key={j} className="num">{metricFmt(m, v.metrics[m]?.[q])}</td>)}</tr>))}
        </tbody></table></div></Panel>
        <Panel title="What was changed"><dl className="kv" style={{ maxWidth: 640 }}>{Object.entries(r.variants).filter(([n]) => n !== "current").map(([n, v]) => <div key={n} style={{ display: "contents" }}><dt>{title(n)}</dt><dd>{Object.entries(v.scales).map(([t, x]) => `${plainName(t)} ${pct(x, 0)}`).join(", ")}</dd></div>)}</dl>
          <p className="note">{r.samples.toLocaleString("en-GB")} assemblies per variant, seed {r.seed}.</p></Panel>
      </>)}
    </Screen>
  );
}
