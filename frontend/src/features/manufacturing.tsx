import { useEffect, useMemo, useRef, useState } from "react";
import { Download, Plus, RefreshCw, Trash2 } from "lucide-react";
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useModel, usePose } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { AsMade, Distribution, Effect, Feature, GeometryEffect, GeometryParameter, ModelDetail, Tolerance, ToleranceReviewRow, Variant } from "../lib/types";
import { Alert, Badge, Empty, Field, Load, Modal, NeedSelection, Num, Panel, cap, fmt, pct, signed } from "../components/ui";
import { Viewer, type Marker } from "../components/Viewer";
import { drivenJoints, effectTargets, unitsOf } from "../lib/joints";

const CHARACTERISTICS = ["length", "diameter", "thickness", "centre_distance", "gear_dimension", "position_x", "position_y",
  "radial_position", "runout", "concentricity", "phase", "parallelism", "perpendicularity", "angularity", "flatness",
  "circularity", "offset", "angular_misalignment", "radial_clearance", "axial_clearance", "backlash", "efficiency",
  "friction", "stiffness", "torque_scale", "lead", "other"];
const confKind = { specified: "ok", measured: "ok", estimated: "info", assumed: "warn" } as const;

function defaultDistribution(type: Distribution["type"], t: Tolerance): Distribution {
  const lo = t.nominal + t.lower, hi = t.nominal + t.upper, mid = (lo + hi) / 2, sd = Math.max((hi - lo) / 6, 1e-9);
  switch (type) {
    case "uniform": return { type, low: lo, high: hi };
    case "normal": return { type, mean: mid, std: sd };
    case "truncated_normal": return { type, mean: mid, std: sd, low: lo, high: hi };
    case "lognormal": return { type, mu: Math.log(Math.max(mid, 1e-9)), sigma: 0.05 };
    case "discrete": return { type, values: [lo, mid, hi], probabilities: null };
    case "empirical": return { type, samples: [lo, mid, hi] };
  }
}

function DistributionEditor({ d, onChange }: { d: Distribution; onChange: (d: Distribution) => void }) {
  const num = (label: string, key: string) => (
    <Field label={label} key={key}><Num value={(d as unknown as Record<string, number>)[key]} onChange={(v) => onChange({ ...d, [key]: v } as Distribution)} /></Field>);
  const list = (label: string, key: "values" | "samples") => (
    <Field label={label} wide hint="Comma-separated numbers"><input className="input mono" defaultValue={((d as unknown as Record<string, number[]>)[key] ?? []).join(", ")}
      onBlur={(e) => onChange({ ...d, [key]: e.target.value.split(/[,\s]+/).filter(Boolean).map(Number).filter(Number.isFinite) } as Distribution)} /></Field>);
  switch (d.type) {
    case "uniform": return <>{num("Low", "low")}{num("High", "high")}</>;
    case "normal": return <>{num("Mean", "mean")}{num("Standard deviation", "std")}</>;
    case "truncated_normal": return <>{num("Mean", "mean")}{num("Standard deviation", "std")}{num("Lower truncation", "low")}{num("Upper truncation", "high")}</>;
    case "lognormal": return <>{num("mu (of ln x)", "mu")}{num("sigma (of ln x)", "sigma")}</>;
    case "discrete": return list("Values", "values");
    case "empirical": return list("Measured samples", "samples");
  }
}

function DensityChart({ row, t }: { row: ToleranceReviewRow; t: Tolerance }) {
  const data = row.curve.x.map((x, i) => ({ x, density: row.curve.density[i] }));
  return (
    <ResponsiveContainer width="100%" height={150}>
      <AreaChart data={data} margin={{ top: 14, right: 12, bottom: 12, left: 0 }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="x" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(v: number) => fmt(v, 6)} label={{ value: t.unit, position: "insideBottom", offset: -6 }} />
        <YAxis width={10} tick={false} />
        <Tooltip formatter={(v) => fmt(Number(v))} labelFormatter={(v) => `${fmt(Number(v), 7)} ${t.unit}`} contentStyle={{ background: "var(--surface)", border: "1px solid var(--border-strong)", fontSize: 12 }} />
        <Area dataKey="density" stroke="var(--accent)" fill="var(--accent-weak)" isAnimationActive={false} />
        <ReferenceLine x={row.lower_limit} stroke="var(--bad)" strokeDasharray="4 3" label={{ value: "LSL", fontSize: 10, fill: "var(--bad)", position: "top" }} />
        <ReferenceLine x={row.upper_limit} stroke="var(--bad)" strokeDasharray="4 3" label={{ value: "USL", fontSize: 10, fill: "var(--bad)", position: "top" }} />
        <ReferenceLine x={row.design_value} stroke="var(--ok)" label={{ value: "design", fontSize: 10, fill: "var(--ok)", position: "top" }} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

// ---------------------------------------------------------------- real features (Level B)

const GEOMETRY_LABEL: Record<GeometryParameter, string> = { diameter: "its diameter", offset_x: "axis position, x", offset_y: "axis position, y",
  tilt_x: "axis tilt about x", tilt_y: "axis tilt about y" };
/** What a characteristic usually means for a cylinder; the engineer can choose otherwise. */
const USUAL: Record<string, GeometryParameter> = { diameter: "diameter", position_x: "offset_x", position_y: "offset_y", offset: "offset_x",
  parallelism: "tilt_x", perpendicularity: "tilt_x", angularity: "tilt_x", angular_misalignment: "tilt_x" };

/** x and y of a cylinder's axis, as the backend defines them: axis × up and axis × x. */
function axisFrame(axis: number[]): [number[], number[]] {
  const n = Math.hypot(...axis);
  const a = axis.map((v) => v / n);
  const up = Math.abs(a[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
  const cross = (p: number[], q: number[]) => [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
  const c = cross(a, up), m = Math.hypot(...c);
  const x = c.map((v) => v / m);
  return [x, cross(a, x)];
}
/** A direction as an engineer says it: "+X", or its components when it is oblique. */
function say(d: number[]): string {
  const i = d.findIndex((v) => Math.abs(v) > 0.99999);
  return i >= 0 ? `${d[i] > 0 ? "+" : "−"}${"XYZ"[i]}` : `(${d.map((v) => fmt(Math.abs(v) < 1e-9 ? 0 : v, 3)).join(", ")})`;
}
const onSolid = (m: ModelDetail | null | undefined, f: Feature | undefined) => m?.format === "step" && f?.geometry.kind === "cylinder" && !!f.geometry.radius;

function GeometryField({ model, feature, tolerance, value, onChange }: { model: ModelDetail; feature: Feature; tolerance: Tolerance;
  value: GeometryParameter | ""; onChange: (v: GeometryParameter | "") => void }) {
  const [x, y] = axisFrame(feature.geometry.direction ?? [0, 0, 1]);
  const carried = model.spec.joint_axes.find((a) => a.seats.includes(feature.id) || a.journals.includes(feature.id));
  const drawn = 2 * (feature.geometry.radius ?? 0);
  const implied = tolerance.characteristic === "diameter";
  return (<>
    <Field label="Changes on the solid" wide hint={implied ? `The part is given the actual diameter. Drawn: ${fmt(drawn, 7)} mm.`
      : `x is ${say(x)}, y is ${say(y)}. ${value.startsWith("tilt") ? "An angle, or a length taken over the length of the feature." : "The deviation from the nominal value moves the axis."}`}>
      <select value={implied ? "diameter" : value} disabled={implied} onChange={(e) => onChange(e.target.value as GeometryParameter | "")}>
        <option value="">Nothing (a number only)</option>{Object.entries(GEOMETRY_LABEL).map(([k, v]) => <option key={k} value={k}>{cap(v) as string}</option>)}</select></Field>
    {carried && (implied || value) && <p className="small muted wide">{implied ? `${feature.id} carries joint ${carried.joint}: with a fit, its diameter decides whether the shaft still turns.` : `${feature.id} carries joint ${carried.joint}: this moves the joint axis in every simulation.`}</p>}
    {!carried && value && !implied && <p className="small muted wide">{feature.id} carries no joint, so this changes the solid and its fits but not the motion.</p>}
  </>);
}

// ---------------------------------------------------------------- drive parameters (Level C)

/** What a target usually means: the drive takes the actual value, or its deviation is added. */
const ADDED = ["tilt_x", "tilt_y", "offset_x", "offset_y", "offset_z", "zero_offset", "radial_play"];
const spelled: Record<string, string> = { "N*m": "N·m", "N*m/rad": "N·m/rad", "N*m*s/rad": "N·m·s/rad", "N*s/m": "N·s/m", um: "µm", "um/m": "µm/m", "um/mm": "µm/mm", "-": "no unit" };

/** One size of tolerance for the drives of several joints: a robot has six gearboxes, not one. */
function SeveralJoints({ model, onClose, onDone }: { model: ModelDetail; onClose: () => void; onDone: (n: number) => void }) {
  const all = drivenJoints(model);
  const slides = all.every((j) => j.slides);
  const joints = all.filter((j) => j.slides === slides); // metres and radians do not share a tolerance
  const targets = effectTargets(slides);
  const [f, setF] = useState({ target: "backlash", unit: targets[0].units[slides ? 0 : 2], nominal: 0, lower: 0, upper: NaN, distribution: "uniform", source: "", confidence: "specified" });
  const [on, setOn] = useState<string[]>(joints.map((j) => j.name));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const target = targets.find((t) => t.key === f.target) ?? targets[0];
  const ok = on.length > 0 && f.source.trim() !== "" && [f.nominal, f.lower, f.upper].every(Number.isFinite) && f.upper > f.lower;
  const save = async () => {
    setBusy(true); setError(null);
    try { await api.createJointTolerances(model.id, { ...f, joints: on }); onDone(on.length); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  };
  return (
    <Modal title="Tolerance for several joints" onClose={onClose} foot={<>
      <button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" disabled={!ok || busy} onClick={() => void save()}>Add {on.length} tolerance{on.length === 1 ? "" : "s"}</button></>}>
      <div className="form">
        <Field label="Acts on" wide><select value={f.target} onChange={(e) => { const t = targets.find((x) => x.key === e.target.value)!; setF({ ...f, target: t.key, unit: t.units.includes(f.unit) ? f.unit : t.units[0] }); }}>
          {targets.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}</select></Field>
        <Field label="Nominal value"><Num value={f.nominal} onChange={(v) => setF({ ...f, nominal: v })} /></Field>
        <Field label="Unit"><select value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })}>{target.units.map((u) => <option key={u} value={u}>{spelled[u] ?? u}</option>)}</select></Field>
        <Field label="Lower deviation"><Num value={f.lower} onChange={(v) => setF({ ...f, lower: v })} /></Field>
        <Field label="Upper deviation"><Num value={f.upper} onChange={(v) => setF({ ...f, upper: v })} /></Field>
        <Field label="Distribution"><select value={f.distribution} onChange={(e) => setF({ ...f, distribution: e.target.value })}><option value="uniform">uniform between the limits</option><option value="normal">normal, limits at 3 sigma</option></select></Field>
        <Field label="Data confidence"><select value={f.confidence} onChange={(e) => setF({ ...f, confidence: e.target.value })}>{["specified", "measured", "estimated", "assumed"].map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Source" wide><input className="input" value={f.source} placeholder="Catalogue page, test report…" onChange={(e) => setF({ ...f, source: e.target.value })} /></Field>
      </div>
      <div className="row wrap" style={{ gap: 12, margin: "10px 0" }}>{joints.map((j) => <label key={j.name} className="check"><input type="checkbox" checked={on.includes(j.name)}
        onChange={(e) => setOn(joints.map((q) => q.name).filter((q) => (q === j.name ? e.target.checked : on.includes(q))))} />{j.name}</label>)}</div>
      {error && <Alert kind="bad">{error}</Alert>}
      <p className="small muted">Each joint gets a tolerance of its own, so the joints vary independently. Every one can be edited afterwards.</p>
    </Modal>);
}

function EffectsEditor({ model, tolerance, effects, onChange, onUnit }: { model: ModelDetail; tolerance: Tolerance; effects: Effect[];
  onChange: (e: Effect[]) => void; onUnit: (unit: string) => void }) {
  const joints = drivenJoints(model);
  if (joints.length === 0) return null;
  const set = (i: number, p: Partial<Effect>) => onChange(effects.map((e, j) => (j === i ? { ...e, ...p } : e)));
  return (
    <div className="col" style={{ gap: 8 }}>
      {effects.map((e, i) => {
        const targets = effectTargets(joints.find((j) => j.name === e.joint)?.slides ?? false);
        const target = targets.find((t) => t.key === e.target);
        const what = target?.label.split(/[,(]/)[0].trim().toLowerCase() ?? e.target;
        const fits = !target || target.units.includes(tolerance.unit.trim());
        return (
          <div key={i} className="form effect">
            <Field label="Acts on"><select value={e.target} onChange={(x) => { const t = x.target.value; set(i, { target: t, mode: ADDED.includes(t) ? "add" : "set" }); }}>
              {targets.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}</select></Field>
            <Field label="Of joint"><select value={e.joint} onChange={(x) => set(i, { joint: x.target.value })}>{joints.map((j) => <option key={j.name}>{j.name}</option>)}</select></Field>
            <Field label="How"><select value={e.mode} onChange={(x) => set(i, { mode: x.target.value as Effect["mode"] })}>
              <option value="set">takes the actual value</option><option value="add">adds the deviation from nominal</option><option value="scale">scales by 1 + deviation</option></select></Field>
            <Field label="Factor" hint="1 = as it is"><div className="row" style={{ gap: 6 }}><Num ariaLabel="Factor" value={e.gain} onChange={(v) => set(i, { gain: v })} />
              <button className="btn ghost small" aria-label={`Remove the effect on ${what}`} onClick={() => onChange(effects.filter((_, j) => j !== i))}><Trash2 /></button></div></Field>
            <p className="small muted wide">{e.mode === "set" ? `In every simulated assembly the ${what} of ${e.joint} is this tolerance's actual value${["lead_error", "periodic_error"].includes(e.target) ? "" : ", in place of the one in the drive"}.`
              : e.mode === "add" ? `The deviation from nominal is added to the ${what} of ${e.joint}.` : `The ${what} of ${e.joint} is multiplied by 1 + the deviation from nominal.`}</p>
            {!fits && target && <div className="wide"><Alert kind="warn">The {what} of {e.joint} is given in {target.units.map((u) => spelled[u] ?? u).join(", ")}, this tolerance in {tolerance.unit || "nothing"}.{" "}
              <button className="btn small" onClick={() => onUnit(target.units[0])}>Use {spelled[target.units[0]] ?? target.units[0]}</button></Alert></div>}
          </div>); })}
      <div><button className="btn small" onClick={() => onChange([...effects, { tolerance: tolerance.id, joint: joints[0].name, target: "backlash", mode: "set", gain: 1 }])}><Plus />{effects.length ? "Another effect" : "Act on a drive parameter"}</button></div>
    </div>);
}

/** Mating features whose diameters are both toleranced but not yet compared by a fit. */
function missingFits(m: ModelDetail, tolerances: Tolerance[]) {
  const sized = new Map(tolerances.filter((t) => t.characteristic === "diameter" && t.feature).map((t) => [t.feature as string, t.id]));
  return m.spec.features.filter((f) => f.mates_with && ["bore", "bearing_seat", "mounting_hole"].includes(f.type) && sized.has(f.id) && sized.has(f.mates_with))
    .map((f) => ({ bore: sized.get(f.id)!, shaft: sized.get(f.mates_with!)! }))
    .filter((p) => !m.spec.fits.some((q) => q.bore === p.bore && q.shaft === p.shaft));
}

// ---------------------------------------------------------------- tolerances

export function TolerancesScreen() {
  const { modelId, go, notify } = useApp();
  const model = useModel();
  const list = useAsync(modelId ? () => api.tolerances(modelId) : null, [modelId]);
  const pose = usePose(modelId, {});
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState<Tolerance | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [several, setSeveral] = useState(false);
  const made = useRef<string | null>(null);  // a new tolerance that is stored although saving it all failed
  // a form that was filled in for one model is not saved into another
  useEffect(() => { made.current = null; setIsNew(false); setSelected(null); setDraft(null); setSeveral(false); }, [modelId]); // eslint-disable-line react-hooks/exhaustive-deps
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [geo, setGeo] = useState<GeometryParameter | "">("");
  const [acts, setActs] = useState<Effect[]>([]);
  useEffect(() => {
    if (isNew) return;
    const t = list.data?.tolerances.find((x) => x.id === selected);
    setDraft(t ? structuredClone(t) : null);
    setGeo(model.data?.spec.geometry_effects.find((e) => e.tolerance === selected)?.parameter ?? "");
    setActs(structuredClone(model.data?.spec.effects.filter((e) => e.tolerance === selected) ?? []));
  }, [selected, list.data, model.data, isNew]);
  const markers = useMemo<Marker[]>(() => {
    const f = model.data?.spec.features.find((x) => x.id === draft?.feature);
    return f && f.geometry.kind !== "none" ? [{ component: f.component, geometry: f.geometry }] : [];
  }, [model.data, draft?.feature]);
  if (!modelId) return <NeedSelection what="model" action={<button className="btn primary" onClick={() => go("projects")}>Open projects</button>} />;

  const save = async () => {
    if (!draft) return;
    setBusy(true);
    try {
      if (isNew && made.current !== draft.id) {
        // a first try may have stored it, under another id, before its effects were refused
        if (made.current) { await api.deleteTolerance(modelId, made.current); made.current = null; }
        await api.createTolerance(modelId, draft);
        made.current = draft.id;
      } else await api.updateTolerance(modelId, draft);
      const now = (await api.model(modelId)).spec; // the screen may lag behind the last save
      const feature = model.data?.spec.features.find((f) => f.id === draft.feature);
      const before: GeometryEffect[] = now.geometry_effects;
      // a diameter needs no entry: its meaning is clear from the tolerance itself
      const wanted = onSolid(model.data, feature) && draft.characteristic !== "diameter" && geo && feature
        ? [{ tolerance: draft.id, feature: feature.id, parameter: geo }] : [];
      const after = [...before.filter((e) => e.tolerance !== draft.id), ...wanted];
      const effects = now.effects;
      const acting = [...effects.filter((e) => e.tolerance !== draft.id), ...acts.map((e) => ({ ...e, tolerance: draft.id }))];
      const changed = { ...(JSON.stringify(after) !== JSON.stringify(before) ? { geometry_effects: after } : {}),
        ...(JSON.stringify(acts) !== JSON.stringify(effects.filter((e) => e.tolerance === draft.id)) ? { effects: acting } : {}) };
      if (Object.keys(changed).length) await api.configureMechanics({ model_id: modelId, ...changed });
      notify("ok", `Tolerance ${draft.id} saved. Existing experiments keep their own snapshot.`);
      made.current = null; setIsNew(false); setSelected(draft.id); list.reload(); model.reload();
    } catch (e) { notify("error", (e as Error).message); } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!draft) return;
    try { await api.deleteTolerance(modelId, draft.id); notify("ok", `Tolerance ${draft.id} deleted`); setSelected(null); list.reload(); model.reload(); }
    catch (e) { notify("error", (e as Error).message); }
  };
  const create = () => {
    const comp = model.data?.components[0]?.id ?? "";
    made.current = null; setIsNew(true); setSelected(null); setGeo(""); setActs([]);
    // a blank entry: every value must be supplied by the engineer, nothing is pre-filled as if specified
    setDraft({ id: "", component: comp, feature: null, parameter: "", characteristic: "diameter", category: "dimensional", nominal: NaN, upper: NaN, lower: NaN,
      unit: "mm", datum: null, zone_group: null, distribution: { type: "uniform", low: NaN, high: NaN }, correlation_group: null, source: "", confidence: "estimated",
      verification: "unverified", process: null, note: null });
  };
  const patch = (p: Partial<Tolerance>) => draft && setDraft({ ...draft, ...p });
  const setFits = async (fits: ModelDetail["spec"]["fits"], done: string) => {
    try { await api.configureMechanics({ model_id: modelId, fits }); notify("ok", done); list.reload(); model.reload(); }
    catch (e) { notify("error", (e as Error).message); }
  };
  const feature = model.data?.spec.features.find((f) => f.id === draft?.feature);
  const draftValid = draft !== null && draft.id.trim() !== "" && draft.parameter.trim() !== "" && draft.source.trim() !== ""
    && [draft.nominal, draft.upper, draft.lower].every(Number.isFinite) && draft.upper >= draft.lower;

  return (
    <div className="page">
      <div className="page-head"><h1>Manufacturing tolerances</h1><span className="sub">{model.data?.name}</span><span className="spacer" />
        <input className="input" style={{ width: 200 }} placeholder="Filter by id or component" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter tolerances" />
        {model.data && drivenJoints(model.data).length > 1 && <button className="btn" onClick={() => setSeveral(true)}><Plus />For several joints</button>}
        <button className="btn primary" onClick={create}><Plus />Add tolerance</button></div>
      {several && model.data && <SeveralJoints model={model.data} onClose={() => setSeveral(false)}
        onDone={(n) => { setSeveral(false); notify("ok", `${n} tolerances added, each acting on its own joint`); list.reload(); model.reload(); }} />}
      <Load state={list}>{(data) => {
        const rows = data.tolerances.filter((t) => `${t.id} ${t.component} ${t.parameter}`.toLowerCase().includes(filter.toLowerCase()));
        const review = Object.fromEntries(data.review.map((r) => [r.id, r]));
        const rev = draft ? review[draft.id] : undefined;
        const mine = data.findings.filter((f) => f.tolerance === draft?.id);
        return (
          <div className="split two" style={{ gridTemplateColumns: "minmax(0, 1fr) 400px" }}>
            <div className="col">
              <Panel title={`Tolerance table (${rows.length} of ${data.tolerances.length})`} flush style={{ maxHeight: 430 }}>
                {data.tolerances.length === 0 ? <Empty title="No tolerances defined" action={<button className="btn primary" onClick={create}>Add the first tolerance</button>}>
                  MotionProof never invents tolerances: enter them from your drawings or process data.</Empty> : (
                  <div className="table-wrap"><table className="grid"><thead><tr><th>Id</th><th>Component</th><th>Parameter</th><th className="num">Nominal</th><th className="num">Lower</th><th className="num">Upper</th><th>Unit</th><th>Datum</th><th>Distribution</th><th className="num">Out of spec</th><th>Confidence</th></tr></thead><tbody>
                    {rows.map((t) => (
                      <tr key={t.id} className={`click ${selected === t.id ? "selected" : ""}`} onClick={() => { setIsNew(false); setSelected(t.id); }}>
                        <td>{t.id}</td><td className="muted">{t.component}</td><td>{t.parameter}</td><td className="num">{fmt(t.nominal, 6)}</td>
                        <td className="num">{signed(t.lower)}</td><td className="num">{signed(t.upper)}</td><td>{t.unit}</td><td>{t.datum ?? "–"}</td>
                        <td>{t.distribution.type.replace("_", " ")}</td><td className="num">{pct(review[t.id]?.fraction_out_of_spec, 2)}</td>
                        <td><Badge kind={confKind[t.confidence]}>{t.confidence}</Badge></td></tr>))}
                  </tbody></table></div>)}
              </Panel>
              <div className="grid2">
                <Panel title="Validation" flush style={{ maxHeight: 260 }}>
                  {data.findings.length === 0 ? <Empty title="No findings" /> : (
                    <table className="grid"><tbody>{data.findings.map((f, i) => (
                      <tr key={i} className={f.tolerance ? "click" : ""} onClick={() => { if (f.tolerance) { setIsNew(false); setSelected(f.tolerance); } }}>
                        <td><Badge kind={f.severity === "error" ? "bad" : f.severity === "warning" ? "warn" : "info"}>{f.severity}</Badge></td>
                        <td className="mono">{f.tolerance ?? "model"}</td><td className="wrap">{f.message}</td></tr>))}</tbody></table>)}
                </Panel>
                <Panel title="Fits and correlations" flush style={{ maxHeight: 260 }}>
                  <table className="grid"><thead><tr><th>Fit</th><th>Class</th><th className="num">Min clearance</th><th className="num">Max clearance</th></tr></thead><tbody>
                    {data.fits.length === 0 && <tr><td colSpan={4} className="muted">No fits defined. Two mating features with diameter tolerances can be compared as a fit.</td></tr>}
                    {model.data && missingFits(model.data, data.tolerances).map((p) => <tr key={`${p.bore}|${p.shaft}`}><td colSpan={4}>
                      <button className="btn small" onClick={() => void setFits([...model.data!.spec.fits, { id: `${p.shaft}_in_${p.bore}`, shaft: p.shaft, bore: p.bore, role: "generic" }], "Fit added")}><Plus />Add fit: {p.shaft} in {p.bore}</button></td></tr>)}
                    {data.fits.map((f) => <tr key={f.fit}><td>{f.fit}</td><td><Badge kind={f.class === "clearance" ? "ok" : f.class === "transition" ? "warn" : "info"}>{f.class}</Badge></td>
                      <td className="num">{signed(f.min_clearance * 1000)} µm</td><td className="num">{signed(f.max_clearance * 1000)} µm</td></tr>)}
                  </tbody></table>
                  <table className="grid"><thead><tr><th>Correlated pair</th><th className="num">Coefficient</th><th>Basis</th></tr></thead><tbody>
                    {data.correlations.length === 0 && <tr><td colSpan={3} className="muted">No correlations: variables are sampled independently.</td></tr>}
                    {data.correlations.map((c, i) => <tr key={i}><td>{c.parameters.join(" ~ ")}</td><td className="num">{c.coefficient}</td><td><Badge kind={c.basis === "measured" ? "ok" : "warn"}>{c.basis}</Badge></td></tr>)}
                  </tbody></table>
                </Panel>
              </div>
            </div>
            <div className="col">
              <Panel title={isNew ? "New tolerance" : draft ? draft.id : "Tolerance editor"} actions={draft && <>
                {!isNew && <button className="btn small danger" onClick={remove} aria-label="Delete tolerance"><Trash2 /></button>}
                <button className="btn primary small" disabled={!draftValid || busy} onClick={save}>Save</button></>}>
                {!draft ? <Empty title="No tolerance selected">Select a row to edit its specification and distribution.</Empty> : (
                  <div className="col">
                    <div className="form">
                      <Field label="Id"><input className="input" value={draft.id} disabled={!isNew} onChange={(e) => patch({ id: e.target.value })} /></Field>
                      <Field label="Parameter"><input className="input" value={draft.parameter} onChange={(e) => patch({ parameter: e.target.value })} /></Field>
                      <Field label="Component"><select value={draft.component} onChange={(e) => patch({ component: e.target.value })}>
                        {[...new Set([draft.component, ...(model.data?.components.map((c) => c.id) ?? [])])].filter(Boolean).map((c) => <option key={c}>{c}</option>)}</select></Field>
                      <Field label="Feature"><select value={draft.feature ?? ""} onChange={(e) => {
                        // the feature says which part it is on and, for a cylinder, how large it is drawn
                        const f = model.data?.spec.features.find((q) => q.id === e.target.value);
                        patch({ feature: e.target.value || null, ...(f ? { component: f.component } : {}) });
                        if (isNew) setGeo(USUAL[draft.characteristic] ?? "");
                      }}><option value="">None</option>
                        {model.data?.spec.features.map((f) => <option key={f.id}>{f.id}</option>)}</select></Field>
                      <Field label="Category"><select value={draft.category} onChange={(e) => patch({ category: e.target.value as Tolerance["category"] })}>
                        {["dimensional", "geometric", "assembly", "mechanical"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                      <Field label="Characteristic"><select value={draft.characteristic} onChange={(e) => { patch({ characteristic: e.target.value }); if (isNew) setGeo(USUAL[e.target.value] ?? ""); }}>
                        {CHARACTERISTICS.map((c) => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}</select></Field>
                      {model.data && feature && onSolid(model.data, feature) && <GeometryField model={model.data} feature={feature} tolerance={draft} value={geo} onChange={setGeo} />}
                    </div>
                    <div className="form three">
                      <Field label="Nominal"><Num value={draft.nominal} onChange={(v) => patch({ nominal: v })} /></Field>
                      <Field label="Lower deviation"><Num value={draft.lower} onChange={(v) => patch({ lower: v })} /></Field>
                      <Field label="Upper deviation"><Num value={draft.upper} onChange={(v) => patch({ upper: v })} /></Field>
                      <Field label="Unit"><input className="input" value={draft.unit} onChange={(e) => patch({ unit: e.target.value })} /></Field>
                      <Field label="Datum"><select value={draft.datum ?? ""} onChange={(e) => patch({ datum: e.target.value || null })}><option value="">None</option>
                        {model.data?.spec.datums.map((d) => <option key={d.id}>{d.id}</option>)}</select></Field>
                      <Field label="Zone group"><input className="input" value={draft.zone_group ?? ""} onChange={(e) => patch({ zone_group: e.target.value || null })} /></Field>
                    </div>
                    {Number.isFinite(draft.nominal) && <p className="small muted">Limits: {fmt(draft.nominal + draft.lower, 7)} … {fmt(draft.nominal + draft.upper, 7)} {draft.unit}</p>}
                    {model.data && Object.keys(model.data.spec.drives).length > 0 && <><h3>Effect on the drive train</h3>
                      <EffectsEditor model={model.data} tolerance={draft} effects={acts} onChange={setActs} onUnit={(unit) => patch({ unit })} /></>}
                    <h3>Distribution</h3>
                    <div className="form">
                      <Field label="Type" wide><select value={draft.distribution.type} onChange={(e) => patch({ distribution: defaultDistribution(e.target.value as Distribution["type"], draft) })}>
                        {["uniform", "normal", "truncated_normal", "lognormal", "discrete", "empirical"].map((t) => <option key={t} value={t}>{t.replace("_", " ")}</option>)}</select></Field>
                      <DistributionEditor d={draft.distribution} onChange={(d) => patch({ distribution: d })} />
                    </div>
                    {rev && !isNew && <><DensityChart row={rev} t={draft} />
                      <dl className="kv"><dt>Mean</dt><dd>{fmt(rev.mean, 7)}</dd><dt>Standard deviation</dt><dd>{fmt(rev.std)}</dd>
                        <dt>Outside limits</dt><dd>{pct(rev.fraction_out_of_spec, 3)}</dd>
                        {rev.capability && <><dt>Cp / Cpk ({rev.capability.basis})</dt><dd>{fmt(rev.capability.cp, 3)} / {fmt(rev.capability.cpk, 3)}</dd></>}</dl>
                      <p className="small faint">Chart reflects the saved definition; save to refresh.</p></>}
                    <h3>Provenance</h3>
                    <div className="form">
                      <Field label="Source" wide><input className="input" value={draft.source} placeholder="Drawing number, standard, measurement report…" onChange={(e) => patch({ source: e.target.value })} /></Field>
                      <Field label="Confidence"><select value={draft.confidence} onChange={(e) => patch({ confidence: e.target.value as Tolerance["confidence"] })}>
                        {["specified", "measured", "estimated", "assumed"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                      <Field label="Verification"><select value={draft.verification} onChange={(e) => patch({ verification: e.target.value as Tolerance["verification"] })}>
                        {["unverified", "measured", "inspected"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                      <Field label="Correlation group" wide><input className="input" value={draft.correlation_group ?? ""} onChange={(e) => patch({ correlation_group: e.target.value || null })} /></Field>
                    </div>
                    {mine.map((f, i) => <Alert key={i} kind={f.severity === "error" ? "bad" : f.severity === "warning" ? "warn" : "info"}>{f.message}</Alert>)}
                  </div>)}
              </Panel>
              {model.data && markers.length > 0 && <Viewer modelId={model.data.id} stamp={model.data.geometry_fingerprint} components={model.data.components}
                pose={pose} markers={markers} selected={markers[0].component} height={230} legend="Mapped feature" />}
            </div>
          </div>);
      }}</Load>
    </div>
  );
}

// ---------------------------------------------------------------- virtual assembly

export function VirtualAssemblyScreen() {
  const { modelId, go, notify } = useApp();
  const model = useModel();
  const [method, setMethod] = useState("monte_carlo");
  const [samples, setSamples] = useState(20);
  const [seed, setSeed] = useState(1);
  const [request, setRequest] = useState(0);
  const set = useAsync(modelId && request > 0 ? () => api.generateVariants(modelId, method, samples, seed) : null, [modelId, request]);
  const [picked, setPicked] = useState<Variant | null>(null);
  const detail = useAsync(modelId && picked ? () => api.variantDetail(modelId, picked.values) : null, [modelId, picked?.id]);
  const [mode, setMode] = useState<"overlay" | "nominal" | "variant" | "solids">("overlay");
  const [magnify, setMagnify] = useState(200);
  const levelB = detail.data?.geometry?.level === "B" ? (detail.data.geometry as AsMade) : null;
  const [exaggerate, setExaggerate] = useState(50);
  // the changed solids are drawn from their own meshes; a few micrometres only show when enlarged
  const solids = useAsync(modelId && picked && mode === "solids" ? () => api.asMade(modelId, picked.values, exaggerate) : null, [modelId, picked?.id, mode, exaggerate]);
  const [exporting, setExporting] = useState(false);
  const download = async () => {
    if (!modelId || !picked) return;
    setExporting(true);
    try {
      const made = await api.asMade(modelId, picked.values, 1, true);
      for (const part of made.parts) {
        const a = Object.assign(document.createElement("a"), { href: api.asMadeUrl(modelId, made.key, part, "step"), download: `${picked.id}_${part}.step` });
        document.body.appendChild(a); a.click(); a.remove();
      }
    } catch (e) { notify("error", (e as Error).message); } finally { setExporting(false); }
  };
  const nominalPose = usePose(modelId, {});
  const variantPose = usePose(picked ? modelId : null, {}, picked?.values);
  useEffect(() => { if (set.error) notify("error", set.error); }, [set.error, notify]);
  if (!modelId) return <NeedSelection what="model" action={<button className="btn primary" onClick={() => go("projects")}>Open projects</button>} />;
  const hasTol = (model.data?.spec.tolerances.length ?? 0) > 0;
  const joint = (v: Variant) => Object.values(v.joints)[0];

  const hasAxes = (model.data?.spec.joint_axes.length ?? 0) > 0;
  const hasGaps = !!set.data?.variants[0]?.running_gaps?.length;
  const gapOf = (v: Variant) => Math.min(...(v.running_gaps ?? []).map((g) => g.gap_mm));
  const isStep = model.data?.format === "step";
  const slides = drivenJoints(model.data)[0]?.slides;
  const tiltOf = (v: Variant) => Math.max(0, ...Object.values(v.axes ?? {}).map((a) => a.tilt));
  // the variant furthest from the design, by what this model is about
  const [badness, worstTitle] = hasGaps ? [(v: Variant) => -gapOf(v), "Smallest gap in this set"]
    : hasAxes ? [tiltOf, "Largest axis tilt in this set"] : [(v: Variant) => joint(v)?.backlash ?? 0, "Largest backlash in this set"];
  const worst = set.data ? [...set.data.variants].sort((a, b) => badness(b) - badness(a))[0] : null;

  const changed = new Set<string>([...(detail.data?.geometry?.changed_components.map((c) => c.component) ?? []),
    ...(detail.data?.deviations.slice(0, 8).map((d) => d.component) ?? [])]);
  const hasPlay = (set.data?.variants ?? []).some((v) => (joint(v)?.radial_play ?? 0) !== 0);
  const tint: Record<string, string> = {};
  if (mode !== "nominal") changed.forEach((c) => { tint[c] = "#d9773a"; });

  return (
    <div className="page">
      <div className="page-head"><h1>Virtual as-manufactured assemblies</h1><span className="sub">{model.data?.name}</span><span className="spacer" />
        <Field label="Sampling"><select value={method} onChange={(e) => setMethod(e.target.value)} style={{ width: 150 }}>
          <option value="monte_carlo">Monte Carlo</option><option value="latin_hypercube">Latin hypercube</option><option value="boundary">Boundary values</option><option value="corners">Worst-case corners</option></select></Field>
        <Field label="Variants"><div style={{ width: 80 }}><Num value={samples} min={1} max={500} step={1} onChange={setSamples} /></div></Field>
        <Field label="Seed"><div style={{ width: 80 }}><Num value={seed} step={1} onChange={setSeed} /></div></Field>
        <button className="btn primary" disabled={!hasTol || set.loading || !(samples >= 1 && samples <= 500)} onClick={() => { setPicked(null); setRequest((r) => r + 1); }}><RefreshCw />Generate</button>
      </div>
      {!hasTol && <Alert kind="warn">This model has no tolerances. Define them in Manufacturing before generating variants.</Alert>}
      <div className="split" style={{ gridTemplateColumns: `${hasAxes ? 372 : 330}px minmax(0, 1fr) 340px` }}>
        <Panel title="Variants" flush foot={set.data ? `${set.data.method}, seed ${set.data.seed}${set.data.note ? " · " + set.data.note : ""}` : undefined}>
          {request === 0 ? <Empty title="No variants generated">Choose a sampling method and generate virtual manufactured assemblies from the tolerance distributions.</Empty> : (
            <Load state={set} label="Generating variants">{(d) => (
              <table className="grid"><thead><tr><th>Variant</th>{hasAxes ? <><th className="num" title="Tilt of the joint axis from the real position of its seats">Axis tilt mrad</th>{hasGaps && <th className="num" title="Smallest radial gap of a journal over a full turn; negative: it binds">Gap µm</th>}</>
                : <><th className="num">Backlash {unitsOf(!!slides).small[1]}</th>{hasPlay && <th className="num">Play µm</th>}</>}<th>Status</th></tr></thead><tbody>
                {d.variants.map((v) => { const j = joint(v); return (
                  <tr key={v.id} className={`click ${picked?.id === v.id ? "selected" : ""}`} onClick={() => setPicked(v)}>
                    <td>{v.id}{worst?.id === v.id && <> <Badge kind="info" title={worstTitle}>worst</Badge></>}</td>
                    {hasAxes ? <><td className="num">{fmt(tiltOf(v) * 1e3)}</td>{hasGaps && <td className={`num ${gapOf(v) < 0 ? "neg" : ""}`}>{signed(gapOf(v) * 1e3, 3)}</td>}</>
                      : <><td className="num">{j ? fmt(j.backlash * unitsOf(!!j.slides).small[0]) : "–"}</td>{hasPlay && <td className="num">{j ? fmt(j.radial_play * 1e6) : "–"}</td>}</>}
                    <td>{v.violations.length > 0 ? <Badge kind="bad">{v.violations[0].category.replace(/_/g, " ")}</Badge> : v.out_of_spec.length > 0 ? <Badge kind="warn">out of spec</Badge> : <Badge kind="ok">assembles</Badge>}</td></tr>); })}
              </tbody></table>)}</Load>)}
        </Panel>
        <div className="col">
          <div className="row center wrap">
            <div className="steps views">{((isStep ? ["overlay", "nominal", "variant", "solids"] : ["overlay", "nominal", "variant"]) as (typeof mode)[]).map((k) => (
              <button key={k} className={`step ${mode === k ? "active" : ""}`} onClick={() => setMode(k)}>{{ overlay: "Overlay", nominal: "Nominal", variant: "Variant", solids: "Real solids" }[k]}</button>))}</div>
            {mode === "solids" ? <label className="row center muted small" style={{ gap: 6 }}>Deviations drawn
              <select value={exaggerate} onChange={(e) => setExaggerate(Number(e.target.value))} style={{ width: 130 }} aria-label="Deviations drawn">
                {[1, 5, 20, 50, 100].map((k) => <option key={k} value={k}>{k === 1 ? "true size" : `${k} times larger`}</option>)}</select>
              {solids.loading && "Changing the solids…"}</label>
              : <label className="row center muted small" style={{ gap: 6 }}>Deviation magnification ×{magnify}
              <input type="range" min={1} max={1000} step={1} value={magnify} onChange={(e) => setMagnify(Number(e.target.value))} aria-label="Deviation magnification" /></label>}
          </div>
          {mode === "solids" && solids.error && <Alert kind="bad">{solids.error}</Alert>}
          {mode === "solids" && solids.data && solids.data.not_applied.length > 0 && <Alert kind="warn">Drawn nominal, because the change was not possible{exaggerate > 1 ? " at this enlargement" : ""}: {solids.data.not_applied.join(", ")}.</Alert>}
          {model.data && <Viewer modelId={model.data.id} stamp={model.data.geometry_fingerprint} components={model.data.components}
            pose={mode === "variant" && variantPose ? variantPose : nominalPose} tint={tint}
            meshes={mode === "solids" && modelId && solids.data ? Object.fromEntries(solids.data.parts.map((c) => [c, api.asMadeUrl(modelId, solids.data!.key, c, "stl")])) : undefined}
            overlay={mode === "overlay" && picked && variantPose ? { pose: variantPose, magnify, changed } : null}
            legend={picked && mode === "solids" ? `Orange: the real parts of this variant${exaggerate > 1 ? `, deviations drawn ${exaggerate} times larger` : ", at true size"}` : picked ? `Orange: components with deviating features · overlay wireframe shows the variant pose magnified ×${magnify} (Level C misalignment)` : "Select a variant to compare it with the nominal assembly"} />}
        </div>
        <Panel title={picked ? `Variant ${picked.id}` : "Feature deviations"} flush>
          {!picked ? <Empty title="No variant selected">Select a variant to see exactly what changed.</Empty> : (
            <Load state={detail} label="Regenerating geometry">{(d) => (
              <div>
                {d.variant.violations.map((v, i) => <div key={i} style={{ padding: 8 }}><Alert kind="bad"><b>{v.subject}</b>: {v.message}</Alert></div>)}
                <div className="tree-group">Fits</div>
                <table className="grid"><tbody>{d.variant.fits.map((f) => <tr key={f.fit}><td>{f.fit}</td><td><Badge kind={f.state === "clearance" ? "ok" : "warn"}>{f.state}</Badge></td><td className="num">{signed(f.clearance * 1000)} µm</td></tr>)}</tbody></table>
                {d.variant.axes && Object.entries(d.variant.axes).map(([j, a]) => <div key={j}><div className="tree-group">Axis of {j}, from its real seats</div>
                  <table className="grid"><tbody><tr><td>Moved sideways</td><td className="num">{fmt(a.offset * 1e6)} µm</td></tr><tr><td>Tilted</td><td className="num">{fmt(a.tilt * 1e3)} mrad</td></tr>
                    {(d.variant.running_gaps ?? []).filter((g) => g.joint === j).map((g) => <tr key={g.fit}><td>Smallest gap, {g.fit}</td><td className={`num ${g.gap_mm < 0 ? "neg" : ""}`}>{signed(g.gap_mm * 1e3)} µm</td></tr>)}</tbody></table></div>)}
                {levelB && <><div className="tree-group">Real solids of this variant (Level B, measured)</div>
                  <table className="grid"><thead><tr><th>Feature</th><th className="num">⌀ mm</th><th className="num">Axis moved µm</th></tr></thead><tbody>
                    {levelB.features.map((f) => <tr key={f.feature} title={f.component}><td className="wrap">{f.feature}</td>
                      {f.measured ? <><td className="num">{f.measured.diameter_mm.toFixed(4)}</td><td className="num">{f.measured.offset_mm.map((v) => signed(Math.abs(v) < 5e-7 ? 0 : v * 1e3, 3)).join(", ")}</td></>
                        : <td colSpan={2} className="wrap neg">{f.reason}</td>}</tr>)}
                    {levelB.changed_components.map((c) => <tr key={c.component}><td className="wrap">{c.name}: material</td><td className="num" colSpan={2}>{signed(c.volume_change_mm3, 3)} mm³{c.mass_change_kg != null ? `, ${signed(c.mass_change_kg * 1e6, 3)} mg` : ""}</td></tr>)}
                  </tbody></table>
                  <div style={{ padding: 8 }}><button className="btn small" disabled={exporting || levelB.changed_components.length === 0} onClick={() => void download()}><Download />{exporting ? "Writing STEP…" : `Changed parts as STEP (${levelB.changed_components.length})`}</button></div></>}
                {d.geometry?.level === "A" && <><div className="tree-group">Regenerated geometry (Level A, measured)</div>
                  <table className="grid"><tbody>
                    {Object.entries(d.geometry.measured_dimensions_mm).map(([k, v]) => <tr key={k}><td>{k.replace(/_/g, " ")}</td><td className="num">{fmt(v, 8)} mm</td></tr>)}
                    {Object.entries(d.geometry.interfaces).map(([k, v]) => <tr key={k}><td>{k.replace(/_/g, " ")} radial clearance</td><td className="num">{signed(v.radial_clearance_mm * 1000)} µm</td></tr>)}
                    {Object.entries(d.geometry.interfaces).filter(([, v]) => v.interference_mm3 > 1e-9).map(([k, v]) => <tr key={`${k}i`}><td>{k.replace(/_/g, " ")} interference volume</td><td className="num neg">{fmt(v.interference_mm3)} mm³</td></tr>)}
                  </tbody></table></>}
                {d.variant.stages.length > 0 && <><div className="tree-group">Gear stages (Level C, reduced order)</div>
                <table className="grid"><tbody>{d.variant.stages.map((s) => <tr key={s.stage}><td>{s.stage}</td><td className="num">{fmt(s.backlash_angle * 1e3)} mrad</td>
                  <td className="num">{fmt(s.min_mesh_backlash_mm * 1e3)} µm mesh</td><td>{s.binding ? <Badge kind="bad">binds</Badge> : <Badge kind="ok">free</Badge>}</td></tr>)}</tbody></table></>}
                <div className="tree-group">Dimension deviations</div>
                <table className="grid"><thead><tr><th>Tolerance</th><th className="num">Nominal</th><th className="num">Actual</th><th className="num">Δ</th><th /></tr></thead><tbody>
                  {d.deviations.map((x) => <tr key={x.tolerance}><td title={x.component}>{x.tolerance}</td><td className="num">{fmt(x.nominal, 6)}</td><td className="num">{fmt(x.actual, 6)}</td>
                    <td className="num">{signed(x.deviation, 3)}</td><td>{x.in_spec ? "" : <Badge kind="warn">out</Badge>}</td></tr>)}
                </tbody></table>
                <p className="small faint" style={{ padding: 8 }}>{d.levels_note}</p>
              </div>)}</Load>)}
        </Panel>
      </div>
    </div>
  );
}
