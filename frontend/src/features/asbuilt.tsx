import { useEffect, useMemo, useRef, useState } from "react";
import { Upload } from "lucide-react";
import { adv, api, type AnyJson } from "../lib/api";
import { isActive, useAsync, useJob } from "../hooks/useAsync";
import { useModel } from "../hooks/useModel";
import { useApp } from "../stores/app";
import { nameOf, unitText } from "../lib/names";
import { Coming } from "../components/Sketch";
import { Alert, Badge, Field, Load, NeedSelection, Num, Panel, Screen, Spinner, cap, fmt, pct, signed } from "../components/ui";
import { CameraLink, DeviationLegend, ScanView } from "../components/ScanViewer";
import { Histogram, ZoneMark } from "../components/charts";

const DOF: [string, string][] = [["tx", "shift x"], ["ty", "shift y"], ["tz", "shift z"], ["rx", "turn x"], ["ry", "turn y"], ["rz", "turn z"]];

export function AsBuiltScreen() {
  const { modelId, notify } = useApp();
  const model = useModel();
  const scans = useAsync(modelId ? () => adv.artifacts("scan", undefined, modelId) : null, [modelId]);
  const built = useAsync(modelId ? () => adv.asBuilt(modelId) : null, [modelId]);
  const [scanId, setScanId] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const scan = useAsync(scanId ? () => adv.scan(scanId) : null, [scanId, tick]);
  const file = useRef<HTMLInputElement>(null);
  const [units, setUnits] = useState("");
  const [scanner, setScanner] = useState("");
  const [component, setComponent] = useState("");
  const [lock, setLock] = useState<string[]>([]);
  const [acceptRms, setAcceptRms] = useState(0.05);
  const [limit, setLimit] = useState(0.02);
  const [feature, setFeature] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId, (j) => {
    if (j.status !== "completed") notify("error", j.error ?? "job failed");
    setTick((t) => t + 1); scans.reload(); built.reload();
  });
  const link = useMemo(() => new CameraLink(), [scanId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!scanId && scans.data?.length) setScanId(scans.data[0].id); }, [scans.data, scanId]);
  useEffect(() => { const c = scan.data?.registration?.component; if (c) setComponent(c); }, [scan.data]);
  if (!modelId) return <NeedSelection what="model" />;

  const upload = async (f: File | undefined) => {
    if (!f) return;
    try {
      const r = await adv.importScan(modelId, f, units, scanner, "");
      notify(r.units ? "ok" : "info", r.units ? `Scan ${r.id} imported` : `Scan ${r.id} imported without a unit: state the unit and re-import before alignment`);
      setScanId(r.id); scans.reload();
    } catch (e) { notify("error", (e as Error).message); }
  };
  const register = async () => {
    if (!scanId) return;
    try { setJobId((await adv.registerScan(scanId, { component: component || null, lock, accept_rms: acceptRms })).id); }
    catch (e) { notify("error", (e as Error).message); }
  };
  const feats = (model.data?.spec.features ?? []).filter((f) => f.geometry.kind === "cylinder" && (!component || f.component === component));
  const analyse = async () => {
    if (!scanId) return;
    const f = model.data?.spec.features.find((x) => x.id === feature);
    const cylinders = f && f.geometry.point && f.geometry.direction && f.geometry.radius ? [{
      feature: f.id, tolerance: model.data?.spec.tolerances.find((t) => t.feature === f.id)?.id ?? null,
      axis_point: f.geometry.point, axis_direction: f.geometry.direction, radius: f.geometry.radius,
      band: Math.max(0.2, f.geometry.radius * 0.05), start: f.geometry.length ? 1 : null,
      length: f.geometry.length ? Math.max(f.geometry.length - 2, 1) : null }] : [];
    try { setJobId((await adv.analyseScan(scanId, { limit, cylinders })).id); }
    catch (e) { notify("error", (e as Error).message); }
  };
  const decide = async (mid: string, status: "approved" | "rejected") => {
    if (!scanId) return;
    try { await adv.decide(scanId, mid, status); notify("ok", `Measurement ${status}`); setTick((t) => t + 1); built.reload(); }
    catch (e) { notify("error", (e as Error).message); }
  };
  const busy = isActive(job);
  const d = scan.data;
  const reg = d?.registration?.registration as AnyJson | undefined;
  const ana = d?.analysis as AnyJson | null | undefined;
  const usedLimit: number = ana?.deviation?.specification?.limit_mm ?? limit;
  const meshUrl = component && model.data ? api.meshUrl(model.data.id, component, model.data.geometry_fingerprint) : null;
  const devHist = useMemo(() => {
    const v: number[] = ana?.deviation?.heatmap?.deviation ?? [];
    if (!v.length) return null;
    const lo = Math.min(...v), hi = Math.max(...v), n = 30, w = (hi - lo) / n || 1e-9;
    const count = new Array(n).fill(0);
    v.forEach((x) => { count[Math.min(n - 1, Math.floor((x - lo) / w))] += 1; });
    return { x: count.map((_, i) => lo + (i + 0.5) * w), count, width: w };
  }, [ana]);

  const dev = ana?.deviation as AnyJson | undefined, spec = dev?.specification as AnyJson | undefined;
  const pending = ((ana?.measured ?? []) as AnyJson[]).filter((m) => m.status === "pending").length;
  const parts = (model.data?.spec.tolerances ?? []).filter((t) => !component || t.component === component);
  return (
    <Screen title={reg && !reg.valid_for_inspection ? "The scan does not fit the design well enough to measure" : spec ? `${pct(spec.fraction_within)} of the scanned surface lies within ±${fmt(spec.limit_mm)} mm` : reg ? "The scan is aligned with the design" : "Compare a real part with the design"}
      about="Lays a point cloud over the drawn part, measures how far it is off, and lets approved measurements replace the tolerances of that part in the simulation. It is a comparison by fitted geometry, not a GD&T inspection to a standard."
      leftWidth={300} left={<>
        <Panel title="Scan">
          <div className="form"><Field label="Unit of the file"><select value={units} onChange={(e) => setUnits(e.target.value)} aria-label="Scan unit"><option value="">Not stated</option><option>mm</option><option>cm</option><option>m</option><option value="in">inch</option></select></Field>
            <Field label="Scanner"><input className="input" value={scanner} placeholder="optional" onChange={(e) => setScanner(e.target.value)} /></Field></div>
          <button className={`btn ${scans.data?.length ? "" : "primary"}`} style={{ marginTop: 10 }} onClick={() => file.current?.click()}><Upload />Import point cloud</button>
          <input ref={file} type="file" hidden accept=".ply,.pcd,.xyz,.txt,.csv,.stl,.obj" onChange={(e) => void upload(e.target.files?.[0])} />
          <Load state={scans}>{(list) => list.length === 0 ? <p className="note">PLY, PCD, XYZ, CSV, STL or OBJ. Say which unit it is in: none is assumed.</p> : (
            <div className="list" style={{ marginTop: 12 }}>{list.map((s) => <button key={s.id} className={`list-item ${s.id === scanId ? "selected" : ""}`} aria-current={s.id === scanId} onClick={() => setScanId(s.id)}>
              <span className="name">{s.name}<small>{s.summary?.points ? `${(s.summary.points as number).toLocaleString("en-GB")} points` : s.status}{s.summary?.synthetic ? ", synthetic" : ""}</small></span></button>)}</div>)}</Load></Panel>
        {scanId && <Panel title="Align"><div className="col" style={{ gap: 12 }}>
          {d && !d.scan?.units && <Alert kind="bad">This scan has no unit, so it cannot be compared with the design.</Alert>}
          <Field label="With the part"><select value={component} onChange={(e) => setComponent(e.target.value)} aria-label="Nominal component"><option value="">Whole assembly</option>{model.data?.components.filter((c) => c.mesh).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
          <div className="field"><span>Held by the datums</span><div className="checks two">{DOF.map(([x, n]) => <label key={x} className="check"><input type="checkbox" checked={lock.includes(x)} onChange={(e) => setLock(e.target.checked ? [...lock, x] : lock.filter((y) => y !== x))} /><span>{n}</span></label>)}</div>
            {!lock.length && <span className="hint">With nothing held, a best fit spreads errors of form over the whole part.</span>}</div>
          <Field label="Accept up to (mm RMS)"><Num value={acceptRms} min={0.0001} onChange={setAcceptRms} /></Field>
          <button className={`btn ${reg ? "" : "primary"}`} disabled={busy || !d?.scan?.units} onClick={() => void register()}>Align</button></div></Panel>}
        {reg && <Panel title="Measure"><div className="col" style={{ gap: 12 }}>
          <Field label="Deviation limit (± mm)"><Num value={limit} min={0.0001} onChange={setLimit} /></Field>
          <Field label="Cylinder to measure" hint={feats.length === 0 ? "This part has no cylinder under Features and datums." : undefined}><select value={feature} onChange={(e) => setFeature(e.target.value)}><option value="">None, only the deviation</option>{feats.map((f) => <option key={f.id} value={f.id}>{nameOf(f.id)}</option>)}</select></Field>
          <button className={`btn ${ana ? "" : "primary"}`} disabled={busy || !reg} onClick={() => void analyse()}>Analyse</button></div></Panel>}
        {busy && <Spinner label="Working" />}</>}
      rightWidth={320} right={scanId ? <>
        {reg && <Panel title="Alignment"><p style={{ marginBottom: 10 }}><Badge kind={reg.valid_for_inspection ? "ok" : "bad"}>{reg.valid_for_inspection ? "good enough to measure" : "not good enough to measure"}</Badge></p>
          <dl className="kv"><dt>Left over, RMS</dt><dd>{fmt(reg.rms)} mm</dd><dt>At most</dt><dd>{fmt(reg.max_residual)} mm</dd><dt>Points used</dt><dd>{reg.inliers.toLocaleString("en-GB")} of {reg.points.toLocaleString("en-GB")}</dd><dt>Held</dt><dd>{reg.locked.length ? (reg.locked as string[]).map((x) => DOF.find(([k]) => k === x)?.[1] ?? x).join(", ") : "nothing"}</dd></dl>
          {reg.diagnostics.length > 0 && <ul className="notes" style={{ marginTop: 8 }}>{reg.diagnostics.map((x: string, i: number) => <li key={i}>{cap(x)}</li>)}</ul>}
          <p className="note" title={(d?.registration?.processing ?? []).join(", ")}>{cap(reg.method)}, {reg.iterations} rounds.</p></Panel>}
        {ana && ana.measured.length > 0 && <Panel title={pending ? `${pending} to review` : "Measured"}>{ana.measured.map((m: AnyJson) => (
          <div key={m.id} className="measured"><div className="row center"><b className="grow" style={{ fontWeight: 600 }}>{nameOf(m.feature ?? m.id)}</b>{m.status !== "pending" && <Badge kind={m.status === "approved" ? "ok" : "bad"}>{m.status}</Badge>}</div>
            {m.value !== undefined && <dl className="kv"><dt>Diameter</dt><dd>{fmt(m.value, 7)} mm</dd><dt>Standard error</dt><dd>{fmt(m.uncertainty, 2)} mm</dd><dt>From</dt><dd>{m.points} points over {fmt(m.fit?.arc_coverage_deg, 3)}°</dd>{m.tolerance && <><dt>Would replace</dt><dd>{nameOf(m.tolerance)}</dd></>}</dl>}
            {(m.notes ?? []).map((n: string, i: number) => <p key={i} className="note">{cap(n)}</p>)}
            {m.status === "pending" && <div className="row" style={{ marginTop: 10, gap: 8 }}><button className="btn small primary" onClick={() => void decide(m.id, "approved")}>Approve</button><button className="btn small" onClick={() => void decide(m.id, "rejected")}>Reject</button></div>}</div>))}</Panel>}
        <Panel title="The machine as built"><Load state={built}>{(b) => b.used.length === 0 ? <p className="muted">No approved measurement yet: every dimension still comes from its tolerance.</p> : (<>
          <table className="grid"><tbody>{b.used.map((u: AnyJson) => <tr key={u.id}><td>{nameOf(u.tolerance)}</td><td className="num">{fmt(u.value, 7)} {unitText(u.unit)}</td><td><Badge kind={u.in_spec ? "ok" : "bad"}>{u.in_spec ? "in limits" : "outside"}</Badge></td></tr>)}</tbody></table>
          {(b.variant?.violations ?? []).map((v: AnyJson, i: number) => <Alert key={i} kind="bad">{nameOf(v.subject)}: {v.message}</Alert>)}<p className="note">{cap(b.representation)}</p></>)}</Load></Panel></> : undefined}>
      {!scanId ? <Coming title="No scan yet" kind="deviation" sees="how far the real surface lies off the drawn one, point by point">Import a point cloud on the left and say which unit it is in.</Coming> : (<>
        <div className="grid2" style={{ gap: 12 }}>
          <ScanView id="nominal" link={link} meshUrl={meshUrl} caption="As drawn" height={380} empty="Choose the part to compare with." />
          <ScanView id="asbuilt" link={link} meshUrl={meshUrl} meshOpacity={0.18} points={dev?.heatmap?.points} values={dev?.heatmap?.deviation} limit={usedLimit} missing={dev?.missing} height={380} caption="As scanned" empty={reg ? "Analyse the scan to see how far it is off." : "Align the scan first."} /></div>
        {ana && <DeviationLegend limit={usedLimit} />}
        {devHist && dev && <Panel title="Distance from the design"><Histogram hist={devHist} unit="mm" zone={[-usedLimit, usedLimit]} height={220} count="points" name="Distance from the design" />
          <p className="note">Mean {signed(dev.mean, 3)} mm, standard deviation {fmt(dev.std, 3)} mm. 90 % lie between {signed(dev.percentiles.p05, 3)} and {signed(dev.percentiles.p95, 3)} mm; the ends are {signed(dev.min, 3)} and {signed(dev.max, 3)} mm. The scan covers {pct(dev.coverage.fraction_of_nominal_surface, 0)} of the drawn surface.</p></Panel>}
        {parts.length > 0 && <Panel title={component ? "What the tolerances of this part allow" : "What the tolerances allow"}><div className="table-wrap" style={{ maxHeight: 340 }}><table className="grid"><thead><tr><th>Dimension</th><th className="num">Between</th><th className="num">And</th><th><span className="sr-only">Details</span></th><th className="num">Measured</th><th>In its zone</th></tr></thead><tbody>
          {parts.map((t) => { const u = (built.data?.used as AnyJson[] | undefined)?.find((x) => x.tolerance === t.id); return <tr key={t.id}><td title={t.id}>{nameOf(t.id)}</td><td className="num">{fmt(t.nominal + t.lower, 7)}</td><td className="num">{fmt(t.nominal + t.upper, 7)}</td><td className="muted">{unitText(t.unit)}</td><td className="num">{u ? fmt(u.value, 7) : "–"}</td><td className="mid" style={{ width: 90 }}>{u && <ZoneMark at={(u.value - t.nominal - t.lower) / (t.upper - t.lower || 1)} ok={u.in_spec} />}</td></tr>; })}</tbody></table></div></Panel>}
      </>)}
    </Screen>
  );
}
