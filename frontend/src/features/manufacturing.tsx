import { useEffect, useMemo, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useModel, usePose } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { AsMade, Distribution, Effect, Feature, GeometryEffect, GeometryParameter, ModelDetail, Tolerance, Variant } from "../lib/types";
import { History } from "../components/History";
import { Alert, Badge, Basis, Empty, Field, Load, Modal, NeedSelection, Num, Panel, Screen, Spinner, cap, fmt, pct, signed } from "../components/ui";
import { Density, Zone } from "../components/charts";
import { ToleranceTable } from "../components/ToleranceTable";
import { nameOf, plainName, unitText, words } from "../lib/names";
import { Viewer, type Marker } from "../components/Viewer";
import { drivenJoints, effectTargets, unitsOf } from "../lib/joints";

const CHARACTERISTICS = ["length", "diameter", "thickness", "centre_distance", "gear_dimension", "position_x", "position_y",
  "radial_position", "runout", "concentricity", "phase", "parallelism", "perpendicularity", "angularity", "flatness",
  "circularity", "offset", "angular_misalignment", "radial_clearance", "axial_clearance", "backlash", "efficiency",
  "friction", "stiffness", "torque_scale", "lead", "other"];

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

/** Limits from an ISO tolerance class, as it stands on the drawing: g6, H7. */
function IsoClass({ t, onLimits }: { t: Tolerance; onLimits: (lower: number, upper: number) => void }) {
  const [code, setCode] = useState(""), [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { setCode(""); setSaid(null); }, [t.id]);
  const use = async () => {
    if (!code.trim()) return;
    try { const r = await api.isoClass(t.nominal, code.trim()); onLimits(r.lower, r.upper); setSaid({ ok: true, text: `${fmt(t.nominal)} ${r.name}, a ${r.hole ? "hole" : "shaft"}: ${signed(1000 * r.upper)} / ${signed(1000 * r.lower)} µm.` }); }
    catch (e) { setSaid({ ok: false, text: (e as Error).message }); }
  };
  return (<div className="wide">
    <div className="row" style={{ gap: 8, alignItems: "flex-end" }}><div className="grow"><Field label="ISO class (g6, H7…)"><input className="input" value={code} maxLength={8} onChange={(e) => setCode(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void use(); } }} /></Field></div>
      <button className="btn" disabled={!code.trim() || !(t.nominal > 0)} onClick={() => void use()}>Take its limits</button></div>
    {said && <p className={`small ${said.ok ? "muted" : "neg"}`} role="status" style={{ marginTop: 4 }}>{cap(said.text) as string}</p>}</div>);
}

/** Mean and spread from the capability indices that a supplier states. */
function FromCapability({ t, onChange }: { t: Tolerance; onChange: (mean: number, std: number) => void }) {
  const [cp, setCp] = useState(NaN), [cpk, setCpk] = useState(NaN), [high, setHigh] = useState(false);
  const width = t.upper - t.lower, ok = cp > 0 && Number.isFinite(cpk) && cpk <= cp && width > 0;
  return (
    <details className="fold wide"><summary>From Cp and Cpk</summary><div className="form three">
      <Field label="Cp"><Num value={cp} min={0} step={0.01} onChange={setCp} /></Field><Field label="Cpk"><Num value={cpk} step={0.01} onChange={setCpk} /></Field>
      <Field label="Mean lies"><select value={high ? "high" : "low"} disabled={cp === cpk} onChange={(e) => setHigh(e.target.value === "high")}><option value="low">low</option><option value="high">high</option></select></Field>
      <p className="small muted wide">{Number.isFinite(cp) && Number.isFinite(cpk) && cpk > cp ? "Cpk cannot be larger than Cp." : "The spread is the width of the zone over 6 Cp. Cpk says how far the mean lies off the middle, not to which side. The distribution becomes normal and is not cut, because the indices count the parts outside the limits."}</p>
      <div className="wide"><button className="btn small" disabled={!ok} onClick={() => onChange(Number((t.nominal + (t.lower + t.upper) / 2 + (high ? 1 : -1) * (1 - cpk / cp) * width / 2).toPrecision(9)), Number((width / (6 * cp)).toPrecision(6)))}>Take them</button></div></div></details>);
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
const spelled = (u: string) => unitText(u) || "no unit";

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
        <Field label="Unit"><select value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })}>{target.units.map((u) => <option key={u} value={u}>{spelled(u)}</option>)}</select></Field>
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
            {!fits && target && <div className="wide"><Alert kind="warn">The {what} of {e.joint} is given in {target.units.map(spelled).join(", ")}, this tolerance in {tolerance.unit || "nothing"}.{" "}
              <button className="btn small" onClick={() => onUnit(target.units[0])}>Use {spelled(target.units[0])}</button></Alert></div>}
          </div>); })}
      <div><button className="btn small" onClick={() => onChange([...effects, { tolerance: tolerance.id, joint: joints[0].name, target: "backlash", mode: "set", gain: 1 }])}>{effects.length ? "Another effect" : "Act on a drive parameter"}</button></div>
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
  const { modelId, notify } = useApp();
  const model = useModel();
  const list = useAsync(modelId ? () => api.tolerances(modelId) : null, [modelId]);
  const pose = usePose(modelId, {});
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState<Tolerance | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [several, setSeveral] = useState(false);
  const [asTable, setAsTable] = useState(false);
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
  if (!modelId) return <NeedSelection what="model" />;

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

  const m = model.data;
  const readable = (id: string) => (m?.spec.synthetic ? nameOf(id) : id);
  return (<>
    {asTable && modelId && <ToleranceTable modelId={modelId} onClose={() => setAsTable(false)} onDone={() => { made.current = null; setIsNew(false); setSelected(null); setDraft(null); list.reload(); model.reload(); }} />}
    {several && m && <SeveralJoints model={m} onClose={() => setSeveral(false)}
      onDone={(n) => { setSeveral(false); notify("ok", `${n} tolerances added, each acting on its own joint`); list.reload(); model.reload(); }} />}
    <Load state={list}>{(data) => {
      const rows = data.tolerances.filter((t) => `${t.id} ${t.component} ${t.parameter} ${nameOf(t.id)}`.toLowerCase().includes(filter.toLowerCase()));
      const review = Object.fromEntries(data.review.map((r) => [r.id, r]));
      const rev = draft ? review[draft.id] : undefined;
      const mine = data.findings.filter((f) => f.tolerance === draft?.id);
      const basis = (["measured", "specified", "estimated", "assumed"] as const).map((k) => [k, data.tolerances.filter((t) => t.confidence === k).length] as const).filter(([, n]) => n > 0);
      // the same remark on many dimensions is one remark
      const remarks = Object.values(data.findings.reduce((all, f) => { const k = `${f.severity}|${f.message}`; (all[k] ??= { ...f, on: [] }).on.push(f.tolerance); return all; }, {} as Record<string, { severity: string; message: string; on: (string | null)[] }>))
        .sort((x, y) => Number(y.severity === "error") - Number(x.severity === "error") || x.on.length - y.on.length);
      const open = (id: string) => { setIsNew(false); setSelected(id); };
      return (
        <Screen title="Tolerances" about={data.tolerances.length === 0 ? "How far every dimension of a part may be from the drawing, and how it is spread." : <>
          {data.tolerances.length} {data.tolerances.length === 1 ? "dimension varies" : "dimensions vary"} from part to part. <span style={{ display: "inline-flex", gap: 14, marginLeft: 6, flexWrap: "wrap" }}>{basis.map(([k, n]) => <span key={k} className="row center" style={{ gap: 5, display: "inline-flex" }}><Basis value={k} /> {n}</span>)}</span></>}
          actions={<>
            {data.tolerances.length > 8 && <input className="input" style={{ width: 180 }} placeholder="Filter" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter tolerances" />}
            {m && drivenJoints(m).length > 1 && <button className="btn" onClick={() => setSeveral(true)}>For several joints</button>}
            {modelId && <History modelId={modelId} onRestored={() => { made.current = null; setIsNew(false); setSelected(null); setDraft(null); list.reload(); model.reload(); }} />}
            <button className="btn" onClick={() => setAsTable(true)}>As a table</button>
            <button className="btn" onClick={create}>Add tolerance</button></>}
          rightLabel="Tolerance" rightWidth={392}
          rightFoot={draft && <button className="btn primary" disabled={!draftValid || busy} onClick={save}>Save</button>}
          right={!draft ? <><h2>No dimension chosen</h2><p className="muted">Choose a row to see and change its limits, its distribution and what it acts on.</p>
            {remarks.length > 0 && <Panel title="What to know about these values"><ul className="checks">{remarks.map((r, i) => <li key={i}><Badge kind={r.severity === "error" ? "bad" : r.severity === "warning" ? "warn" : "info"}><span className="sr-only">{r.severity}</span></Badge>
              <div><p style={{ color: "var(--text)" }}>{cap(r.message)}.</p><p>{r.on.length > 3 ? `${r.on.length} dimensions` : r.on.map((t, k) => <span key={k}>{k > 0 && ", "}{t ? <button className="linkish" onClick={() => open(t)}>{readable(t)}</button> : "The model"}</span>)}</p></div></li>)}</ul></Panel>}</>
            : <>
              <div className="row center"><h2 className="grow">{isNew ? "New tolerance" : readable(draft.id)}</h2>
                {!isNew && <button className="btn ghost small danger" onClick={remove} aria-label="Delete tolerance" title="Delete"><Trash2 /></button>}
                <button className="btn ghost small" onClick={() => { setIsNew(false); setSelected(null); setDraft(null); }}>Close</button></div>
              {mine.map((f, i) => <Alert key={i} kind={f.severity === "error" ? "bad" : f.severity === "warning" ? "warn" : "info"}>{cap(f.message)}.</Alert>)}
              <Panel>
                <div className="form three">
                  <Field label="Nominal"><Num value={draft.nominal} onChange={(v) => patch({ nominal: v })} /></Field>
                  <Field label="Lower deviation"><Num value={draft.lower} onChange={(v) => patch({ lower: v })} /></Field>
                  <Field label="Upper deviation"><Num value={draft.upper} onChange={(v) => patch({ upper: v })} /></Field>
                  {draft.unit.trim() === "mm" && ["diameter", "length", "thickness"].includes(draft.characteristic) && <IsoClass t={draft} onLimits={(lower, upper) => { const next = { ...draft, lower, upper }; const kind = draft.distribution.type;
                    patch({ lower, upper, ...(["uniform", "normal", "truncated_normal"].includes(kind) ? { distribution: defaultDistribution(kind, next) } : {}) }); }} />}
                  <Field label="Unit"><input className="input" value={draft.unit} onChange={(e) => patch({ unit: e.target.value })} /></Field>
                  <Field label="Datum"><select value={draft.datum ?? ""} onChange={(e) => patch({ datum: e.target.value || null })}><option value="">None</option>
                    {m?.spec.datums.map((d) => <option key={d.id}>{d.id}</option>)}</select></Field>
                  <Field label="Zone group"><input className="input" value={draft.zone_group ?? ""} onChange={(e) => patch({ zone_group: e.target.value || null })} /></Field>
                </div>
                {Number.isFinite(draft.nominal) && Number.isFinite(draft.lower) && Number.isFinite(draft.upper) && <p className="small muted" style={{ marginTop: 8 }}>From {fmt(draft.nominal + draft.lower, 7)} to {fmt(draft.nominal + draft.upper, 7)} {unitText(draft.unit)}.</p>}
              </Panel>
              <Panel title="Distribution">
                <div className="form">
                  <Field label="Type" wide><select value={draft.distribution.type} onChange={(e) => patch({ distribution: defaultDistribution(e.target.value as Distribution["type"], draft) })}>
                    {["uniform", "normal", "truncated_normal", "lognormal", "discrete", "empirical"].map((t) => <option key={t} value={t}>{words(t)}</option>)}</select></Field>
                  <DistributionEditor d={draft.distribution} onChange={(d) => patch({ distribution: d })} />
                  {(draft.distribution.type === "normal" || draft.distribution.type === "truncated_normal") && <FromCapability key={draft.id} t={draft} onChange={(mean, std) => patch({ distribution: { type: "normal", mean, std } })} />}
                </div>
                {rev && !isNew && <div style={{ marginTop: 10 }}><Density x={rev.curve.x} y={rev.curve.density} lower={rev.lower_limit} upper={rev.upper_limit} design={rev.design_value} unit={unitText(draft.unit)} name={draft.id} />
                  <dl className="kv"><dt>Outside the limits</dt><dd>{pct(rev.fraction_out_of_spec, 2)}</dd><dt>Mean, standard deviation</dt><dd>{fmt(rev.mean, 6)}, {fmt(rev.std, 3)}</dd>
                    {rev.capability && <><dt>Cp, Cpk <span className="faint">({rev.capability.basis})</span></dt><dd>{fmt(rev.capability.cp, 3)}, {fmt(rev.capability.cpk, 3)}</dd></>}</dl>
                  <p className="small faint" style={{ marginTop: 4 }}>As saved. Dash-dot: the design value.</p></div>}
              </Panel>
              {m && Object.keys(m.spec.drives).length > 0 && <Panel title="Effect on the drive train">
                <EffectsEditor model={m} tolerance={draft} effects={acts} onChange={setActs} onUnit={(unit) => patch({ unit })} /></Panel>}
              <Panel title="What it is">
                <div className="form">
                  <Field label="Id"><input className="input" value={draft.id} disabled={!isNew} onChange={(e) => patch({ id: e.target.value })} /></Field>
                  <Field label="Parameter"><input className="input" value={draft.parameter} onChange={(e) => patch({ parameter: e.target.value })} /></Field>
                  <Field label="Component"><select value={draft.component} onChange={(e) => patch({ component: e.target.value })}>
                    {[...new Set([draft.component, ...(m?.components.map((c) => c.id) ?? [])])].filter(Boolean).map((c) => <option key={c}>{c}</option>)}</select></Field>
                  <Field label="Feature"><select value={draft.feature ?? ""} onChange={(e) => {
                    // the feature says which part it is on and, for a cylinder, how large it is drawn
                    const f = m?.spec.features.find((q) => q.id === e.target.value);
                    patch({ feature: e.target.value || null, ...(f ? { component: f.component } : {}) });
                    if (isNew) setGeo(USUAL[draft.characteristic] ?? "");
                  }}><option value="">None</option>
                    {m?.spec.features.map((f) => <option key={f.id}>{f.id}</option>)}</select></Field>
                  <Field label="Category"><select value={draft.category} onChange={(e) => patch({ category: e.target.value as Tolerance["category"] })}>
                    {["dimensional", "geometric", "assembly", "mechanical"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                  <Field label="Characteristic"><select value={draft.characteristic} onChange={(e) => { patch({ characteristic: e.target.value }); if (isNew) setGeo(USUAL[e.target.value] ?? ""); }}>
                    {CHARACTERISTICS.map((c) => <option key={c} value={c}>{words(c)}</option>)}</select></Field>
                  {m && feature && onSolid(m, feature) && <GeometryField model={m} feature={feature} tolerance={draft} value={geo} onChange={setGeo} />}
                </div>
                {m && markers.length > 0 && <div style={{ marginTop: 12 }}><Viewer modelId={m.id} stamp={m.geometry_fingerprint} components={m.components} pose={pose} markers={markers} selected={markers[0].component} height={230} plain /></div>}
              </Panel>
              <Panel title="Where the values come from">
                <div className="form">
                  <Field label="Source" wide><input className="input" value={draft.source} placeholder="Drawing number, standard, measurement report" onChange={(e) => patch({ source: e.target.value })} /></Field>
                  <Field label="Confidence"><select value={draft.confidence} onChange={(e) => patch({ confidence: e.target.value as Tolerance["confidence"] })}>
                    {["specified", "measured", "estimated", "assumed"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                  <Field label="Verification"><select value={draft.verification} onChange={(e) => patch({ verification: e.target.value as Tolerance["verification"] })}>
                    {["unverified", "measured", "inspected"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                  <Field label="Correlation group" wide><input className="input" value={draft.correlation_group ?? ""} onChange={(e) => patch({ correlation_group: e.target.value || null })} /></Field>
                </div></Panel>
            </>}>
          {data.tolerances.length === 0 ? <Empty title="No tolerance yet" action={<button className="btn primary" onClick={create}>Add the first tolerance</button>}>
            Enter them from your drawings or from process data. None is ever made up for you.</Empty> : (
            <div className="table-wrap" style={{ flexShrink: 0 }}><table className="grid"><thead><tr><th>Dimension</th><th>Part</th><th className="num">Size</th><th><span className="sr-only">Details</span></th><th>Zone and spread</th><th className="num">Outside limits</th><th>Datum</th><th>Values are</th></tr></thead><tbody>
              {rows.map((t) => (
                <tr key={t.id} className={`click ${selected === t.id ? "selected" : ""}`} tabIndex={0} onClick={() => open(t.id)} onKeyDown={(e) => { if (e.key === "Enter") open(t.id); }}>
                  <td><b style={{ fontWeight: 600 }}>{cap(t.parameter)}</b><small>{t.id}</small></td><td className="muted">{m?.spec.synthetic ? nameOf(t.component) : t.component}</td>
                  <td className="num"><Limits t={t} /></td><td className="muted">{unitText(t.unit)}</td>
                  <td className="mid" title={words(t.distribution.type)}><Zone nominal={t.nominal} lower={t.lower} upper={t.upper} curve={review[t.id]?.curve} /><span className="sr-only">{words(t.distribution.type)}</span></td>
                  <td className="num">{review[t.id]?.fraction_out_of_spec ? pct(review[t.id].fraction_out_of_spec, 2) : <span className="faint">none</span>}</td><td>{t.datum && <span className="datum">{t.datum}</span>}</td>
                  <td className="muted"><Basis value={t.confidence} /></td></tr>))}
              {rows.length === 0 && <tr><td colSpan={8} className="muted">Nothing matches “{filter}”.</td></tr>}
            </tbody></table></div>)}
          {data.tolerances.length > 0 && <div className="grid2">
            <Panel title="Fits" flush>
              <table className="grid"><thead><tr><th>Fit</th><th>Kind</th><th className="num">Clearance</th></tr></thead><tbody>
                {data.fits.map((f) => <tr key={f.fit}><td>{readable(f.fit)}</td><td>{words(f.class)}</td><td className="num">{signed(f.min_clearance * 1000, 3)} to {signed(f.max_clearance * 1000, 3)} µm</td></tr>)}
                {m && missingFits(m, data.tolerances).map((p) => <tr key={`${p.bore}|${p.shaft}`}><td colSpan={3}>
                  <button className="btn small" onClick={() => void setFits([...m.spec.fits, { id: `${p.shaft}_in_${p.bore}`, shaft: p.shaft, bore: p.bore, role: "generic" }], "Fit added")}>Add fit: {p.shaft} in {p.bore}</button></td></tr>)}
                {data.fits.length === 0 && (!m || missingFits(m, data.tolerances).length === 0) && <tr><td colSpan={3} className="muted">None. Two mating features with diameter tolerances can be compared as a fit.</td></tr>}
              </tbody></table></Panel>
            <Panel title="Dimensions that vary together" flush>
              <table className="grid"><thead><tr><th>Pair</th><th className="num">Correlation</th><th>Value is</th></tr></thead><tbody>
                {data.correlations.length === 0 && <tr><td colSpan={3} className="muted">None: every dimension varies on its own.</td></tr>}
                {data.correlations.map((c, i) => <tr key={i}><td>{c.parameters.map(readable).join(" and ")}</td><td className="num">{c.coefficient}</td><td className="muted"><Basis value={c.basis} /></td></tr>)}
              </tbody></table></Panel>
          </div>}
        </Screen>);
    }}</Load></>
  );
}

/** A size with its limits stacked behind it, as on a drawing. */
const Limits = ({ t }: { t: Tolerance }) => { const same = Math.abs(t.upper + t.lower) < 1e-12; return (
  <span className="dim">{t.characteristic === "diameter" && "Ø"}{fmt(t.nominal, 7)}{same ? ` ±${fmt(t.upper)}` : <span><span>{t.upper === 0 ? "\u20070" : signed(t.upper).replace("-", "−")}</span><span>{t.lower === 0 ? "\u20070" : signed(t.lower).replace("-", "−")}</span></span>}</span>); };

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
  if (!modelId) return <NeedSelection what="model" />;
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
  if (mode !== "nominal") changed.forEach((c) => { tint[c] = "fail"; });

  const m = model.data;
  const readable = (id: string) => (m?.spec.synthetic ? nameOf(id) : id);
  const d = detail.data;
  const small = unitsOf(!!slides).small[1];
  return (
    <Screen title={picked ? `Assembly ${picked.id}` : "Virtual assemblies"} bleed about={picked ? <>{picked.violations.length > 0 ? <span className="neg">It does not go together: {picked.violations[0].message}.</span> : picked.out_of_spec.length > 0 ? `It goes together, although ${picked.out_of_spec.length === 1 ? "one dimension is" : `${picked.out_of_spec.length} dimensions are`} outside the limits.` : "It goes together, and every dimension is within its limits."}</>
      : "Single assemblies as they would come off the machines, drawn from the tolerances. Choose one to see where it differs from the drawing."}
      actions={picked && <><div className="seg views" role="group" aria-label="What is drawn">{((isStep ? ["overlay", "nominal", "variant", "solids"] : ["overlay", "nominal", "variant"]) as (typeof mode)[]).map((k) => (
          <button key={k} className={mode === k ? "on" : ""} aria-pressed={mode === k} onClick={() => setMode(k)}>{{ overlay: "Against the drawing", nominal: "Drawing", variant: "As made", solids: "Real solids" }[k]}</button>))}</div>
        {mode === "solids" ? <label className="row center muted" style={{ gap: 7 }}>Deviations
          <select value={exaggerate} onChange={(e) => setExaggerate(Number(e.target.value))} style={{ width: 120 }} aria-label="Deviations drawn">
            {[1, 5, 20, 50, 100].map((k) => <option key={k} value={k}>{k === 1 ? "true size" : `${k} × larger`}</option>)}</select>{solids.loading && <Spinner />}</label>
          : mode === "overlay" && <label className="row center muted" style={{ gap: 7 }}>Deviations {magnify} × larger
            <input type="range" min={1} max={1000} step={1} value={magnify} onChange={(e) => setMagnify(Number(e.target.value))} aria-label="Deviation magnification" /></label>}</>}
      leftLabel="Assemblies" leftWidth={hasAxes ? 336 : 304} leftFlush
      leftFoot={<button className="btn primary" disabled={!hasTol || set.loading || !(samples >= 1 && samples <= 500)} onClick={() => { setPicked(null); setRequest((r) => r + 1); }}>{set.loading ? "Building…" : "Generate"}</button>}
      left={<>
        <div className="form" style={{ padding: "16px 18px 12px" }}>
          <Field label="Sampling" wide><select value={method} onChange={(e) => setMethod(e.target.value)}>
            <option value="monte_carlo">Monte Carlo</option><option value="latin_hypercube">Latin hypercube</option><option value="boundary">One dimension at its limit</option><option value="corners">Every dimension at a limit</option></select></Field>
          <Field label="Variants"><Num value={samples} min={1} max={500} step={1} onChange={setSamples} /></Field>
          <Field label="Seed"><Num value={seed} step={1} onChange={setSeed} /></Field></div>
        {request === 0 ? null : (
          <Load state={set} label="Building assemblies">{(q) => (<>
            <table className="grid"><thead><tr><th style={{ paddingLeft: 18 }}>Assembly</th>{hasAxes ? <><th className="num" title="Tilt of the joint axis from the real position of its seats">Tilt, mrad</th>{hasGaps && <th className="num" title="Smallest radial gap of a journal over a full turn; negative: it binds">Gap, µm</th>}</>
              : <><th className="num">Backlash, {small}</th>{hasPlay && <th className="num">Play, µm</th>}</>}</tr></thead><tbody>
              {q.variants.map((v) => { const j = joint(v); const bad = v.violations.length > 0; return (
                <tr key={v.id} className={`click ${picked?.id === v.id ? "selected" : ""}`} tabIndex={0} onClick={() => setPicked(v)} onKeyDown={(e) => { if (e.key === "Enter") setPicked(v); }}>
                  <td style={{ paddingLeft: 18 }}><Badge kind={bad ? "bad" : v.out_of_spec.length ? "warn" : "ok"} title={bad ? words(v.violations[0].category) : v.out_of_spec.length ? "a dimension is out of its limits" : "goes together"}>{v.id}</Badge>{worst?.id === v.id && <small title={worstTitle}>furthest out</small>}</td>
                  {hasAxes ? <><td className="num">{fmt(tiltOf(v) * 1e3)}</td>{hasGaps && <td className={`num ${gapOf(v) < 0 ? "neg" : ""}`}>{signed(gapOf(v) * 1e3, 3)}</td>}</>
                    : <><td className="num">{j ? fmt(j.backlash * unitsOf(!!j.slides).small[0]) : "–"}</td>{hasPlay && <td className="num">{j ? fmt(j.radial_play * 1e6) : "–"}</td>}</>}</tr>); })}
            </tbody></table>
            {q.note && <p className="small faint" style={{ padding: "10px 18px" }}>{cap(q.note)}.</p>}</>)}</Load>)}
      </>}
      rightLabel="What differs" rightWidth={352} right={picked && (
        <Load state={detail} label="Measuring the parts">{(x) => (<>
          {x.variant.violations.map((v, i) => <Alert key={i} kind="bad"><b>{readable(v.subject)}</b>: {v.message}</Alert>)}
          {x.variant.fits.length > 0 && <Panel title="Fits"><table className="grid"><tbody>{x.variant.fits.map((f) => <tr key={f.fit}><td>{readable(f.fit)}</td><td className="muted">{words(f.state)}</td><td className="num">{signed(f.clearance * 1000, 3)} µm</td></tr>)}</tbody></table></Panel>}
          {x.variant.axes && Object.entries(x.variant.axes).map(([j, a]) => <Panel key={j} title={`Axis of ${j}, from its real seats`}>
            <table className="grid"><tbody><tr><td>Moved sideways</td><td className="num">{fmt(a.offset * 1e6)} µm</td></tr><tr><td>Tilted</td><td className="num">{fmt(a.tilt * 1e3)} mrad</td></tr>
              {(x.variant.running_gaps ?? []).filter((g) => g.joint === j).map((g) => <tr key={g.fit}><td>Smallest gap, {plainName(g.fit)}</td><td className={`num ${g.gap_mm < 0 ? "neg" : ""}`}>{signed(g.gap_mm * 1e3)} µm</td></tr>)}</tbody></table></Panel>)}
          {levelB && <Panel title="Measured on the real solids">
            <table className="grid"><thead><tr><th>Feature</th><th className="num">Ø mm</th><th className="num">Axis moved µm</th></tr></thead><tbody>
              {levelB.features.map((f) => <tr key={f.feature} title={f.component}><td className="wrap">{nameOf(f.feature)}</td>
                {f.measured ? <><td className="num">{f.measured.diameter_mm.toFixed(4)}</td><td className="num">{f.measured.offset_mm.map((v) => signed(Math.abs(v) < 5e-7 ? 0 : v * 1e3, 3)).join(", ")}</td></>
                  : <td colSpan={2} className="wrap neg">{f.reason}</td>}</tr>)}
              {levelB.changed_components.map((c) => <tr key={c.component}><td className="wrap">{nameOf(c.name)}: material</td><td className="num" colSpan={2}>{signed(c.volume_change_mm3, 3)} mm³{c.mass_change_kg != null ? `, ${signed(c.mass_change_kg * 1e6, 3)} mg` : ""}</td></tr>)}
            </tbody></table>
            <button className="btn small" style={{ marginTop: 10 }} disabled={exporting || levelB.changed_components.length === 0} onClick={() => void download()}>{exporting ? "Writing STEP…" : `Changed parts as STEP (${levelB.changed_components.length})`}</button></Panel>}
          {x.geometry?.level === "A" && <Panel title="Measured on the regenerated parts">
            <table className="grid"><tbody>
              {Object.entries(x.geometry.measured_dimensions_mm).map(([k, v]) => <tr key={k}><td>{words(k)}</td><td className="num">{fmt(v, 7)} mm</td></tr>)}
              {Object.entries(x.geometry.interfaces).map(([k, v]) => <tr key={k}><td>{words(k)}, radial clearance</td><td className="num">{signed(v.radial_clearance_mm * 1000, 3)} µm</td></tr>)}
              {Object.entries(x.geometry.interfaces).filter(([, v]) => v.interference_mm3 > 1e-9).map(([k, v]) => <tr key={`${k}i`}><td>{words(k)}, overlap</td><td className="num neg">{fmt(v.interference_mm3)} mm³</td></tr>)}
            </tbody></table></Panel>}
          {x.variant.stages.length > 0 && <Panel title="Gear stages"><table className="grid"><thead><tr><th>Stage</th><th className="num">Backlash</th><th className="num">Tightest mesh</th></tr></thead>
            <tbody>{x.variant.stages.map((s) => <tr key={s.stage}><td>{readable(s.stage)}</td><td className="num">{fmt(s.backlash_angle * 1e3)} mrad</td><td className={`num ${s.binding ? "neg" : ""}`}>{fmt(s.min_mesh_backlash_mm * 1e3)} µm{s.binding ? ", binds" : ""}</td></tr>)}</tbody></table></Panel>}
          <Panel title="Dimensions, furthest from the middle first"><table className="grid"><thead><tr><th>Dimension</th><th className="num">Actual</th><th className="num">Off by</th></tr></thead><tbody>
            {x.deviations.map((v) => <tr key={v.tolerance} title={`${v.tolerance} on ${v.component}, designed ${fmt(v.nominal, 6)} ${unitText(v.unit)}`}><td>{readable(v.tolerance)}</td><td className="num">{fmt(v.actual, 6)}</td>
              <td className={`num ${v.in_spec ? "" : "neg"}`}>{signed(v.deviation, 2)} {unitText(v.unit)}</td></tr>)}
          </tbody></table></Panel>
          <p className="small faint">{x.levels_note}.</p>
        </>)}</Load>)}>
      {!hasTol && m && <div style={{ padding: 28 }}><Empty title="This model has no tolerance" action={<button className="btn primary" onClick={() => go("tolerances")}>Define tolerances</button>}>Without them every assembly is the same.</Empty></div>}
      {hasTol && m && <div style={{ height: "100%", position: "relative" }}>
        {mode === "solids" && solids.error && <div className="hud top" style={{ top: 50 }}><Alert kind="bad">{solids.error}</Alert></div>}
        {mode === "solids" && solids.data && solids.data.not_applied.length > 0 && <div className="hud top" style={{ top: 50 }}><Alert kind="warn">Drawn nominal, because the change was not possible{exaggerate > 1 ? " at this enlargement" : ""}: {solids.data.not_applied.join(", ")}.</Alert></div>}
        <Viewer modelId={m.id} stamp={m.geometry_fingerprint} components={m.components}
          pose={mode === "variant" && variantPose ? variantPose : nominalPose} tint={tint}
          meshes={mode === "solids" && modelId && solids.data ? Object.fromEntries(solids.data.parts.map((c) => [c, api.asMadeUrl(modelId, solids.data!.key, c, "stl")])) : undefined}
          overlay={mode === "overlay" && picked && variantPose ? { pose: variantPose, magnify, changed } : null}
          legend={picked && mode === "solids" ? `Red: the real parts of this variant${exaggerate > 1 ? `, deviations drawn ${exaggerate} times larger` : ", at true size"}.` : picked && d ? `Red: parts with the largest deviations.${mode === "overlay" ? ` Blue outline: the drawing. The distance between them is drawn ${magnify} times larger.` : ""}` : "Generate assemblies, then choose one to compare it with the drawing."} /></div>}
    </Screen>
  );
}
