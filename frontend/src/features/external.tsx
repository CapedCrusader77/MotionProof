// External experimental validation: public robot datasets, pre-registered protocols, measured
// against predicted on trials that were held back. Everything shown comes from recorded runs.
import { useMemo, useState } from "react";
import { api, ext, type AnyJson } from "../lib/api";
import { useAsync, useJob, isActive } from "../hooks/useAsync";
import { useApp } from "../stores/app";
import { words } from "../lib/names";
import { Alert, Badge, Empty, Load, Panel, Screen, Spinner, Stat, cap, fmt } from "../components/ui";
import { Histogram, Lines } from "../components/charts";
import { JobLine } from "./analysis";

const tone = (s: string) => (s === "PASS" ? "ok" : s === "FAIL" ? "bad" : "warn") as "ok" | "bad" | "warn";
const verdict = (s: string) => (s === "PASS" ? "passes" : s === "FAIL" ? "fails" : words(s).toLowerCase());
const when = (t: string) => new Date(t).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });

function Plot({ p }: { p: AnyJson }) {
  const rows = useMemo(() => p.x.map((x: number, i: number) => ({
    x, measured: p.measured[i], predicted: p.predicted[i], ...(p.baseline ? { baseline: p.baseline[i] } : {}) })), [p]);
  const series = [{ key: "measured", name: "measured", color: "var(--data-2)" }, { key: "predicted", name: "MotionProof model", color: "var(--data)" },
    ...(p.baseline ? [{ key: "baseline", name: "simple baseline", color: "var(--muted)", dashed: true }] : [])];
  return (<><Lines data={rows} x="x" series={series} xLabel={p.x_label} yLabel={p.y_label} height={280} /><p className="note">Trial {p.trial}, held back and never used for fitting.</p></>);
}

function Residuals({ h }: { h?: AnyJson }) {
  if (!h) return null;
  const x = h.edges.slice(0, -1).map((e: number, i: number) => (e + h.edges[i + 1]) / 2);
  return <Histogram hist={{ x, count: h.counts }} height={190} name="Measured minus predicted" count="samples" />;
}

function MetricTable({ m }: { m: AnyJson }) {
  const rows: [string, string, AnyJson][] = [];
  for (const split of ["validation", "identification"]) for (const which of ["model", "baseline"]) { const e = m?.[which]?.[split]; if (e) rows.push([split, which, e]); }
  return (
    <div className="table-wrap"><table className="grid"><thead><tr><th>Trials</th><th>Predicted by</th><th className="num">RMS error</th><th className="num">Mean abs.</th><th className="num">Largest</th><th className="num">Bias</th><th className="num">of the range</th><th className="num">R²</th></tr></thead>
      <tbody>{rows.map(([s, w, e]) => <tr key={s + w}><td>{s === "validation" ? "Held back" : "Used for fitting"}</td><td>{w === "model" ? <b style={{ fontWeight: 600 }}>MotionProof</b> : "Simple baseline"}</td>
        <td className="num">{fmt(e.rmse, 4)}</td><td className="num">{fmt(e.mae, 4)}</td><td className="num">{fmt(e.max_abs, 4)}</td><td className="num">{fmt(e.mean_error, 3)}</td><td className="num">{e.nrmse == null ? "–" : fmt(e.nrmse, 3)}</td><td className="num">{e.r2 == null ? "–" : fmt(e.r2, 3)}</td></tr>)}</tbody></table></div>
  );
}

function SubResult({ name, r }: { name: string; r: AnyJson }) {
  return (
    <Panel title={<>{words(name)} {r.status && <Badge kind={tone(r.status)}>{verdict(r.status)}</Badge>}</>}>
      {r.plot && <Plot p={r.plot} />}
      {r.metrics && <div style={{ marginTop: 14 }}><MetricTable m={r.metrics} /></div>}
      {r.rmse_ratio_model_to_baseline != null && <p className="note">The model's error is {fmt(r.rmse_ratio_model_to_baseline, 3)} times that of the simple baseline.</p>}
      {r.residual_histogram && <div style={{ marginTop: 16 }}><h3>Measured minus predicted</h3><Residuals h={r.residual_histogram} /></div>}
    </Panel>
  );
}

function PerFile({ rows }: { rows: AnyJson[] }) {
  return (
    <Panel title="Every held-back recording">
      <div className="table-wrap"><table className="grid"><thead><tr><th className="num">Load, N·m</th><th className="num">Speed, rad/s</th><th className="num">Temperature, °C</th><th className="num">RMS error</th><th className="num">vs. constant</th><th className="num">vs. static</th><th className="num">Bias</th><th className="num">Largest</th><th className="num">R²</th></tr></thead>
        <tbody>{rows.map((f) => <tr key={f.file} title={f.file}><td className="num">{f.tau_load_Nm}</td><td className="num">{f.theta_dot_rad_s}</td><td className="num">{f.T_degC}</td>
          <td className="num">{fmt(f.rmse_model, 4)}</td><td className="num">{fmt(f.ratio_to_b0, 3)} ×</td><td className="num">{fmt(f.ratio_to_b1, 3)} ×</td><td className="num">{fmt(f.mean_error_model, 3)}</td><td className="num">{fmt(f.max_abs_model, 4)}</td><td className="num">{f.r2_model == null ? "–" : fmt(f.r2_model, 3)}</td></tr>)}</tbody></table></div>
    </Panel>
  );
}

const count = (r: AnyJson, k: string): number => {
  const own = (r[k] ?? []).length;
  if (own) return own;
  return Object.values(r.axes ?? {}).reduce((n: number, a) => n + ((a as AnyJson)[k] ?? []).length, 0);
};

function RunView({ d }: { d: AnyJson }) {
  const r = d.result;
  return (<>
    {r.reason && <Alert kind="warn">{cap(r.reason)}</Alert>}
    <div className="grid4">
      <Stat label="Result" value={<Badge kind={tone(r.status)}>{verdict(r.status)}</Badge>} />
      <Stat label="Trials used for fitting" value={count(r, "identification_trials") || "–"} /><Stat label="Trials held back" value={count(r, "validation_trials") || "–"} />
      {r.criteria ? <Stat label="Criteria met" value={`${r.criteria.filter((c: AnyJson) => c.pass).length} of ${r.criteria.length}`} sub="all are needed" />
        : <Stat label="Error, model over baseline" value={r.rmse_ratio_model_to_baseline != null ? fmt(r.rmse_ratio_model_to_baseline, 3) : r.axes || r.joints ? "see below" : "–"} sub="below 1 the model is better" />}</div>
    {(r.details ?? []).length > 0 && <ul className="notes">{r.details.map((t: string) => <li key={t}>{cap(t)}</li>)}</ul>}
    {r.criteria && <Panel title="What it had to meet"><div className="table-wrap"><table className="grid" style={{ maxWidth: 860 }}><tbody>{r.criteria.map((c: AnyJson) => <tr key={c.criterion}><td className="wrap">{cap(c.criterion)}</td><td className="num">{fmt(c.value, 3)}</td><td className="num muted">≤ {c.limit}</td><td><Badge kind={c.pass ? "ok" : "bad"}>{c.pass ? "met" : "not met"}</Badge></td></tr>)}</tbody></table></div></Panel>}
    {r.metrics && <SubResult name="Measured and predicted" r={{ ...r, status: undefined }} />}
    {Object.entries(r.axes ?? {}).map(([k, v]) => <SubResult key={k} name={k} r={v as AnyJson} />)}
    {Object.entries(r.joints ?? {}).map(([k, v]) => <SubResult key={k} name={k} r={v as AnyJson} />)}
    {r.plot && !r.metrics && <Panel title="Measured and predicted"><Plot p={r.plot} /></Panel>}
    {r.per_file_validation && <PerFile rows={r.per_file_validation} />}
    <Panel title="The protocol, fixed before the run"><div className="table-wrap"><table className="grid" style={{ maxWidth: 980 }}><tbody>
      {[["Machine", r.system], ["Quantity", r.quantity], ["Model", r.model], ["Simple baseline", r.baseline], ["Accepted if", r.acceptance], ["Fitted on", r.split.identification], ["Held back", r.split.validation], ["Not used", r.split.unused], ["Holds for", r.scope]].map(([k, v]) =>
        <tr key={k}><td className="muted" style={{ width: 150 }}>{k}</td><td className="wrap">{cap(v)}</td></tr>)}</tbody></table></div></Panel>
    <Panel title="How the data was prepared, and its limits"><ul className="notes">{(r.transformations ?? []).map((t: string) => <li key={t}>{cap(t)}</li>)}{(r.limitations ?? []).map((t: string) => <li key={t}>{cap(t)}</li>)}</ul>
      <p className="note">Run again with <code>{r.reproduce}</code>. MotionProof {d.motionproof_version}, adapter {d.adapter_version}, {Object.keys(d.files ?? {}).length} files with checksums, {(r.evidence ?? []).length} evidence records.</p></Panel>
  </>);
}

export function ExternalValidationScreen() {
  const notify = useApp((s) => s.notify);
  const datasets = useAsync(() => ext.datasets(), []);
  const runs = useAsync(() => ext.runs(), []);
  const [jobId, setJobId] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [ds, setDs] = useState<string | null>(null);
  const rec = useAsync(open ? () => ext.run(open) : null, [open]);
  const job = useJob(jobId, (j) => {
    if (j.status === "cancelled") notify("info", "Stopped. Files already imported are kept; Import continues from there.");
    else if (j.status !== "completed") notify("error", j.error ?? `job ${j.status}`);
    datasets.reload(); runs.reload();
    const res = (j as unknown as { result?: AnyJson }).result;
    if (res?.id) setOpen(String(res.id));
  });
  const busy = isActive(job);
  const launch = (p: Promise<{ id: string }>) => p.then((j) => setJobId(j.id), (e: Error) => notify("error", e.message));
  const latest = useMemo(() => { const m: Record<string, AnyJson> = {}; for (const r of runs.data ?? []) m[r.protocol] = r; return Object.values(m); }, [runs.data]);
  const last = (p: string) => latest.find((r) => r.protocol === p);
  const passed = latest.filter((r) => r.status === "PASS").length;
  const d = open ? rec.data : null;
  return (
    <Screen title={d ? d.result.headline ?? `${cap(d.result.quantity) as string}: the model ${verdict(d.result.status)}` : latest.length ? `The model passes ${passed} of ${latest.length} tests on other people's robots` : "Test the model on other people's robots"}
      about={d ? <>{d.result.system}, {when(d.created_utc)}. <button className="linkish" onClick={() => setOpen(null)}>All datasets</button></> : "Public measurements of real robots. The acceptance limits were written down before each run, and what fails is shown too. They test the parts of the model, not your machine."}
      leftLabel="Runs" leftWidth={264} leftFlush left={<Load state={runs}>{(rows) => (<div className="list" style={{ paddingTop: 10 }}>
        <button className={`list-item ${open ? "" : "selected"}`} onClick={() => setOpen(null)}><span className="name">All datasets</span></button>
        {[...rows].reverse().map((r) => <button key={r.id} className={`list-item ${r.id === open ? "selected" : ""}`} aria-current={r.id === open} onClick={() => setOpen(r.id)}>
          <span className="name">{words(r.protocol.replace(/-/g, " "))}<small>{when(r.created_utc)}</small></span><Badge kind={tone(r.status)}>{verdict(r.status)}</Badge></button>)}</div>)}</Load>}>
      {busy && (job!.kind === "external-import" ? <JobLine job={job} noun="files" onCancel={() => void api.cancelJob(job!.id)} /> : <Spinner label="Running the validation" />)}
      {open ? <Load state={rec}>{(x) => <RunView d={x} />}</Load> : (
        <Load state={datasets}>{(rows) => (
          <div className="table-wrap"><table className="grid"><thead><tr><th>Dataset</th><th>Machine</th><th>Tests</th><th className="num">Files here</th><th><span className="sr-only">Details</span></th></tr></thead><tbody>{rows.map((x) => { const on = ds === x.key; return [
            <tr key={x.key} className={`click ${on ? "selected" : ""}`} tabIndex={0} aria-selected={on} onClick={() => setDs(on ? null : x.key)} onKeyDown={(e) => { if (e.key === "Enter") setDs(on ? null : x.key); }}>
              <td><b style={{ fontWeight: 600 }}>{x.key}</b><small>{x.licence}</small></td><td className="wrap">{x.system}</td>
              <td><div className="col" style={{ gap: 5 }}>{x.protocols.map((p: string) => <div key={p} className="row center" style={{ gap: 9 }}><button className="btn small" disabled={busy || !x.imported_files} title={x.imported_files ? "Run this test" : "Import the files first"} onClick={(e) => { e.stopPropagation(); void launch(ext.validate(p)); }}>{words(p.replace(/-/g, " "))}</button>{last(p) && <Badge kind={tone(last(p)!.status)}>{verdict(last(p)!.status)}</Badge>}</div>)}</div></td>
              <td className="num">{x.imported_files || "none"}</td><td className="num"><button className="btn ghost small" title="Downloads the files from the publisher and checks them" disabled={busy} onClick={(e) => { e.stopPropagation(); void launch(ext.importDataset(x.key)); }}>{x.imported_files ? "Import again" : "Import"}</button></td></tr>,
            on && <tr key={`${x.key}d`}><td colSpan={5} style={{ paddingBottom: 22 }}><div style={{ maxWidth: 900 }}><h3>{x.title}</h3>
              <p className="small">{x.publisher}. <a href={x.url} target="_blank" rel="noreferrer">{x.url}</a>{x.doi && <>, doi:{x.doi}</>}</p><p className="small muted" style={{ margin: "6px 0" }}>{x.citation}</p>
              <dl className="kv" style={{ gridTemplateColumns: "110px 1fr" }}><dt>Measured</dt><dd style={{ textAlign: "left" }}>{x.measured.join(", ")}</dd><dt>Not measured</dt><dd style={{ textAlign: "left" }}>{x.not_measured.join(", ")}</dd></dl>
              <ul className="notes" style={{ margin: "10px 0" }}>{x.notes.map((n: string) => <li key={n}>{cap(n)}</li>)}</ul><SignalMap ds={x.key} imported={x.imported_files > 0} /></div></td></tr>]; })}</tbody></table></div>)}</Load>)}
    </Screen>
  );
}

function SignalMap({ ds, imported }: { ds: string; imported: boolean }) {
  const sig = useAsync(imported ? () => ext.signals(ds) : null, [ds, imported]);
  if (!imported) return <p className="small muted">Import the files to see how their columns are read.</p>;
  return (
    <Load state={sig}>{(rows) => rows.length === 0 ? <Empty title="No signals" /> : (
      <table className="grid"><thead><tr><th>Signal</th><th>Unit</th><th>Read from</th><th>Converted by</th><th className="num">Samples</th></tr></thead>
        <tbody>{Object.entries(rows[0].signals as Record<string, AnyJson>).slice(0, 14).map(([k, v]) =>
          <tr key={k}><td>{words(k)}</td><td>{v.unit}</td><td className="small">{v.source_field}</td><td className="small">{v.conversion}</td><td className="num">{v.samples}</td></tr>)}</tbody></table>)}</Load>
  );
}
