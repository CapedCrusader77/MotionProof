// One experiment against another: did the change help, on which requirement, and what was changed?
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useExperiment } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Constraint, PopulationColumns, SetupChange, Versus, VersusPart } from "../lib/types";
import { nameOf, plainName, unitText, words } from "../lib/names";
import { Alert, Empty, Load, NeedSelection, Panel, Screen, cap, fmt, metricFmt, metricLabel, metricUnit, pct, signed } from "../components/ui";
import { Population, Shift } from "../components/charts";

const whole = (n: number) => n.toLocaleString("en-GB");
const points = (v: number, digits = 1) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(100 * v).toFixed(digits)}`;

export function VersusScreen() {
  const { projectId, experimentId, go } = useApp();
  const exp = useExperiment();
  const list = useAsync(projectId ? () => api.experiments(projectId) : null, [projectId, experimentId]);
  const others = useMemo(() => (list.data ?? []).filter((e) => e.id !== experimentId && e.summary && e.summary.scenarios.valid > 0).sort((a, b) => b.created.localeCompare(a.created) || b.id.localeCompare(a.id)), [list.data, experimentId]);
  const [chosen, setChosen] = useState<string | null>(null);
  useEffect(() => { setChosen(null); }, [experimentId]);
  // the one before it, unless another is chosen
  const other = others.find((e) => e.id === chosen) ?? others.find((e) => e.id < (experimentId ?? "")) ?? others[0];
  const v = useAsync(experimentId && other ? () => api.versus(experimentId, other.id) : null, [experimentId, other?.id]);
  if (!experimentId) return <NeedSelection what="experiment" />;
  const d = v.data && v.data.after.id === experimentId && v.data.before.id === other?.id ? v.data : null;
  const head = d ? finding(d) : { title: "Before and after", about: "Puts this experiment beside another one: which passes more, how sure that is, and what was changed between them." as React.ReactNode };
  return (
    <Screen title={head.title} about={head.about} leftLabel="Experiments" leftWidth={284} leftFlush left={<>
      <p className="note" style={{ margin: "16px 18px 6px" }}>{exp.data ? `“${exp.data.name}” against` : "Against"}</p>
      <Load state={list}>{() => others.length === 0 ? <p className="muted" style={{ padding: "4px 18px" }}>There is no other finished experiment in this project.</p> : (
        <div className="list">{others.map((e) => <button key={e.id} className={`list-item ${e.id === other?.id ? "selected" : ""}`} aria-current={e.id === other?.id} onClick={() => setChosen(e.id)}>
          <span className="name">{e.name}<small>{whole(e.summary!.scenarios.completed)} assemblies, {pct(e.summary!.all_constraints.pass_fraction, 0)} pass</small></span></button>)}</div>)}</Load></>}>
      {!other ? list.data && <Empty title="Nothing to compare with yet" action={<button className="btn" onClick={() => go("builder")}>Build another experiment</button>}>Change a tolerance, a drive or a part, and run the same experiment again. With the same seed both have the same assemblies, and every one can be compared with itself.</Empty>
        : v.error ? <Alert kind="warn">{cap(v.error)}.</Alert> : <Load state={v} label="Comparing">{(x) => <Result key={`${x.before.id}${x.after.id}`} d={x} />}</Load>}
    </Screen>
  );
}

function finding(d: Versus): { title: string; about: React.ReactNode } {
  const { before, after, difference, interval } = d.all, sure = !!interval && interval[0] * interval[1] > 0;
  const now = pct(after.pass_fraction), then = pct(before.pass_fraction);
  const title = difference === null ? "Before and after" : difference === 0 ? `As many pass as before: ${now}` : interval && !sure ? `${now} pass, against ${then} before: that may be chance` : `${now} pass instead of ${then}`;
  const spread = interval && difference !== null && <> The change is {points(difference)} points, with 95 % confidence between {points(interval[0])} and {points(interval[1])}.</>;
  return { title, about: d.paired ? <>Both have the same {whole(d.pairs)} assemblies. {whole(d.all.now_pass ?? 0)} {d.all.now_pass === 1 ? "passes" : "pass"} now that failed, {whole(d.all.now_fail ?? 0)} {d.all.now_fail === 1 ? "fails" : "fail"} now that passed.{spread}</>
    : <>The assemblies of the two are not the same ones, so luck plays a larger part. With the same seed and the same dimensions each could be compared with itself.{spread}</> };
}

function Result({ d }: { d: Versus }) {
  const [name, setName] = useState(() => [...d.requirements].sort((a, b) => Math.abs(b.difference ?? 0) - Math.abs(a.difference ?? 0))[0]?.name ?? "");
  const c = d.requirements.find((r) => r.name === name) ?? d.requirements[0];
  const pops = useAsync(() => Promise.all([api.population(d.before.id), api.population(d.after.id)]), [d.before.id, d.after.id]);
  const reach = Math.max(0.02, ...[d.all, ...d.requirements].flatMap((p) => [Math.abs(p.difference ?? 0), ...(p.interval ?? []).map(Math.abs)]));
  const row = (key: string, title: string, limit: string, p: VersusPart) => (
    <tr key={key} className={key === "all" ? "" : `click ${key === c?.name ? "selected" : ""}`} {...(key === "all" ? {} : { tabIndex: 0, "aria-selected": key === c?.name, onClick: () => setName(key), onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter") setName(key); } })}>
      <td><b style={{ fontWeight: 600 }}>{title}</b></td><td className="wide-only">{limit}</td><td className="num">{pct(p.before.pass_fraction)}</td><td className="num"><b>{pct(p.after.pass_fraction)}</b></td>
      <td className="mid wide-only"><Shift value={p.difference} interval={p.interval} reach={reach} /></td>
      <td className="num">{p.difference === null ? "–" : points(p.difference)}{p.interval && <small>{points(p.interval[0])} to {points(p.interval[1])}</small>}</td>
      {d.paired && <><td className="num wide-only">{whole(p.now_pass ?? 0)}</td><td className="num wide-only">{whole(p.now_fail ?? 0)}</td></>}</tr>);
  return (<>
    {d.notes.map((n) => <p key={n} className="note" style={{ margin: 0 }}>{cap(n)}.</p>)}
    <Panel title="Requirements" flush>
      <div className="table-wrap"><table className="grid"><thead><tr><th>Requirement</th><th className="wide-only">Limit</th><th className="num">Before</th><th className="num">Now</th><th className="wide-only" style={{ width: "24%", minWidth: 150 }}>worse, 0, better</th><th className="num">Points</th>{d.paired && <><th className="num wide-only">Now pass</th><th className="num wide-only">Now fail</th></>}</tr></thead><tbody>
        {row("all", "All of them", "", d.all)}
        {d.requirements.map((r) => row(r.name, nameOf(r.name), `${cap(metricLabel(r.metric))} ${r.op === "<=" ? "≤" : "≥"} ${metricFmt(r.metric, r.limit)}`, r))}
      </tbody></table></div>
      <p className="note">Both are judged by the limits of “{d.after.name}”.{d.paired && d.all.p_value !== undefined && (d.all.now_pass ?? 0) + (d.all.now_fail ?? 0) > 0 && <> Luck alone gives a count this uneven {d.all.p_value < 1e-4 ? "less than once in 10,000 times" : `with a probability of ${fmt(d.all.p_value, 2)}`}.</>}</p>
    </Panel>
    {c && <Load state={pops} label="Loading the assemblies">{([a, b]) => <Both c={c} a={a} b={b} names={[d.before.name, d.after.name]} />}</Load>}
    <Panel title="What was changed">{d.changes.length === 0 ? <p className="muted">{d.before.seed !== d.after.seed ? "Nothing but the seed, that is, which parts happened to be drawn." : d.before.scenarios !== d.after.scenarios ? "Nothing but the number of assemblies." : "Nothing. It is the same experiment twice."}</p> : <Changes rows={d.changes} names={[d.before.name, d.after.name]} />}</Panel>
  </>);
}

/** Both populations along one metric, on one scale and against one limit. */
function Both({ c, a, b, names }: { c: Constraint; a: PopulationColumns; b: PopulationColumns; names: [string, string] }) {
  const [k, u] = metricUnit(c.metric), label = cap(metricLabel(c.metric)) as string;
  const items = (p: PopulationColumns) => p.ids.flatMap((id, i) => { const x = p.metrics[c.metric]?.[i]; return p.valid[i] && x != null ? [{ id, v: x * k }] : []; });
  const [x, y] = useMemo(() => [items(a), items(b)], [a, b, c.metric]); // eslint-disable-line react-hooks/exhaustive-deps
  const all = [...x, ...y].map((q) => q.v);
  if (x.length === 0 || y.length === 0) return <p className="muted">One of the experiments has no stored {metricLabel(c.metric)}.</p>;
  const range: [number, number] = [Math.min(...all), Math.max(...all)];
  return (
    <Panel key={c.name} title={`${label} before and now`}>
      <h3 className="muted" style={{ fontWeight: 500 }}>{names[0]}</h3>
      <Population items={x} limit={c.limit * k} op={c.op} unit={u} label={label} height={190} range={range} beside={y.map((q) => q.v)} />
      <h3 className="muted" style={{ fontWeight: 500, marginTop: 14 }}>{names[1]}</h3>
      <Population items={y} limit={c.limit * k} op={c.op} unit={u} label={label} height={190} range={range} beside={x.map((q) => q.v)} />
    </Panel>
  );
}

const show = (v: unknown): string => (typeof v === "number" ? fmt(v, 6) : v === null || v === undefined ? "none" : typeof v === "string" ? unitText(v) || v : typeof v === "boolean" ? (v ? "yes" : "no") : JSON.stringify(v));
const KINDS: Record<string, string> = { tolerance: "", drive: "Drive of ", operating: "Operation: ", requirement: "Requirement: ", "gear stage": "Gear stage ", fit: "Fit ", "held joint": "Held joint ", fixed: "Held at a value: " };
interface Zone { nominal: number; lower: number; upper: number; unit: string; distribution: Record<string, unknown> }
/** A tolerance as on a drawing, and how the parts lie in it. */
function Size({ of }: { of: Zone | null }) {
  if (!of) return <>none</>;
  const even = of.lower === -of.upper, d = of.distribution as { type: string; low?: number; high?: number; std?: number };
  const parts = [d.type === "truncated_normal" ? "normal, cut" : words(d.type).toLowerCase(), d.std !== undefined ? `standard deviation ${fmt(d.std, 3)}` : "", d.low !== undefined && d.high !== undefined ? `${fmt(d.low, 6)} to ${fmt(d.high, 6)}` : ""].filter(Boolean);
  return <>{fmt(of.nominal, 6)} {even ? `±${fmt(of.upper, 4)}` : `${signed(of.upper, 4)} / ${signed(of.lower, 4)}`} {unitText(of.unit)}<small>{parts.join(", ")}</small></>;
}

/** Everything that differs, one row per dimension, drive or setting. */
function Changes({ rows, names }: { rows: SetupChange[]; names: [string, string] }) {
  const things = useMemo(() => { const m = new Map<string, SetupChange[]>(); for (const r of rows) { const key = `${r.kind}|${r.name}`; m.set(key, [...(m.get(key) ?? []), r]); } return [...m.values()]; }, [rows]);
  return (
    <div className="table-wrap"><table className="grid"><thead><tr><th>What</th><th><span className="sr-only">Details</span></th><th className="num">{names[0] === names[1] ? "Before" : names[0]}</th><th className="num">{names[0] === names[1] ? "Now" : names[1]}</th></tr></thead><tbody>
      {things.flatMap((same) => same.map((r, i) => (
        <tr key={`${r.kind}${r.name}${r.field}`} className={i ? "same" : ""}><td>{i === 0 && <b style={{ fontWeight: 600 }}>{cap(`${KINDS[r.kind] ?? words(r.kind)}${r.name ? (KINDS[r.kind] ? plainName(r.name) : nameOf(r.name)) : ""}`)}</b>}</td>
          <td className="muted">{cap(r.field.replace("distribution.", "").replace(/^std$/, "standard deviation").replace(/[._]/g, " "))}</td>{r.kind === "tolerance" ? <><td className="num"><Size of={r.before as Zone | null} /></td><td className="num"><Size of={r.after as Zone | null} /></td></>
            : <><td className="num">{show(r.before)}</td><td className="num">{show(r.after)}</td></>}</tr>)))}
    </tbody></table></div>
  );
}
