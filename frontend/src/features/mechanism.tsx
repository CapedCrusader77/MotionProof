// Build the moving model of a STEP import: which parts move, which cylinders carry the joint,
// what the parts are made of. Masses, inertias and the joint axis are computed on the backend.
import { useEffect, useMemo, useState } from "react";
import { Plus, Trash2, Wrench } from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { usePose } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Component, Dict, Feature, ModelDetail, MovingBody, PartMaterial, ShaftBorePair } from "../lib/types";
import { Alert, Badge, Empty, Field, Load, Num, Panel, fmt } from "../components/ui";
import { Viewer, type Marker } from "../components/Viewer";
import { unitsOf } from "../lib/joints";

/** Handbook densities in kg/m³. A preset is an estimate; a value of your own is taken as stated. */
const MATERIALS: [string, number][] = [["Steel", 7850], ["Stainless steel", 7950], ["Aluminium", 2700], ["Titanium", 4430],
  ["Brass", 8500], ["PLA", 1240], ["PETG", 1270], ["ABS", 1040], ["Nylon", 1140], ["POM", 1410]];
const BODY_COLORS = ["#d9773a", "#4f8fc0", "#7fa650", "#b07cc6"];

interface Draft extends MovingBody { pairs: string[] }

const sameCylinder = (f: Feature, side: ShaftBorePair["bore"]) =>
  f.component === side.component && f.geometry.kind === "cylinder"
  && [...(f.geometry.point ?? []), f.geometry.radius ?? 0, f.geometry.length ?? 0].every((v, i) =>
    Math.abs(v - [...(side.geometry.point ?? []), side.geometry.radius ?? 0, side.geometry.length ?? 0][i]) < 1e-5);

/** Pairs between a body and whatever it is mounted on. */
function candidates(pairs: ShaftBorePair[], body: Draft, bodies: Draft[]): ShaftBorePair[] {
  const own = new Set(body.components);
  const elsewhere = new Set(bodies.filter((b) => b.id !== body.id).flatMap((b) => b.components));
  const home = body.parent ? new Set(bodies.find((b) => b.id === body.parent)?.components ?? []) : null;
  return pairs.filter((p) => {
    const [a, b] = [p.bore.component, p.shaft.component];
    if (own.has(a) === own.has(b)) return false;
    const other = own.has(a) ? b : a;
    return home ? home.has(other) : !elsewhere.has(other);
  });
}

/** The snug pairs on the axis that most of them share: bearings, not parts that merely nest. */
function likely(found: ShaftBorePair[]): string[] {
  const snug = found.filter((p) => p.clearance_mm <= 0.01 * p.bore.diameter);
  const lines: ShaftBorePair[][] = [];
  for (const p of snug) {
    const line = lines.find(([q]) => {
      const d = p.centre.map((v, i) => v - q.centre[i]);
      const along = d.reduce((s, v, i) => s + v * q.direction[i], 0);
      return Math.hypot(...d.map((v, i) => v - along * q.direction[i])) < 0.05
        && Math.abs(p.direction.reduce((s, v, i) => s + v * q.direction[i], 0)) > 0.99999;
    });
    if (line) line.push(p); else lines.push([p]);
  }
  return (lines.sort((a, b) => b.length - a.length)[0] ?? []).map((p) => p.id);
}

const vec = (v: number[]) => v.map((x) => fmt(Math.abs(x) < 1e-9 ? 0 : x, 5)).join(", ");

/** An angle or a length that may be left empty; clearing either end removes the limits. */
function Travel({ label, hint, value, slides, onChange }: { label: string; hint?: string; value: number | undefined; slides: boolean; onChange: (si: number | null) => void }) {
  const [k, u] = unitsOf(slides).position;
  return (
    <Field label={`${label} (${u})`} hint={hint}>
      <input className="input num" type="number" step="any" placeholder="no limit" value={value === undefined ? "" : Number((value * k).toFixed(6))}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value) / k)} /></Field>);
}

export function MechanismBuilder({ model, onBuilt, onCancel }: { model: ModelDetail; onBuilt: () => void; onCancel?: () => void }) {
  const notify = useApp((s) => s.notify);
  const pairs = useAsync(() => api.pairs(model.id), [model.id]);
  const saved = model.spec.mechanism ?? null;
  const [bodies, setBodies] = useState<Draft[]>(() => saved
    ? saved.bodies.map((b) => ({ ...b, pairs: [] }))
    : [{ id: "arm", parent: null, joint: "joint_1", components: [], seats: [], journals: [], pairs: [], range: null, reverse: false }]);
  const [active, setActive] = useState(0);
  const [touched, setTouched] = useState<Set<number>>(new Set());
  const [named, setNamed] = useState(!!saved);   // until then the body is called after its first part
  const [materials, setMaterials] = useState<Dict<PartMaterial>>(saved?.materials ?? {});
  const ee = model.spec.end_effector;
  const [tip, setTip] = useState<{ body: string; point: number[] } | null>(saved && ee ? { body: ee.body, point: ee.offset.map((v) => v * 1e3) } : null);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pose = usePose(model.has_dynamics ? model.id : null, {});

  // an existing mechanism names features; show the pairs those features came from
  useEffect(() => {
    if (!saved || !pairs.data) return;
    const by = Object.fromEntries(model.spec.features.map((f) => [f.id, f]));
    setBodies((all) => all.map((b) => {
      const ids = [...b.seats, ...b.journals];
      const mine = pairs.data!.filter((p) => [p.bore, p.shaft].every((s) => ids.some((i) => by[i] && sameCylinder(by[i], s))));
      const covered = (i: string) => mine.some((p) => [p.bore, p.shaft].some((s) => by[i] && sameCylinder(by[i], s)));
      return { ...b, pairs: mine.map((p) => p.id), seats: b.seats.filter((i) => !covered(i)), journals: b.journals.filter((i) => !covered(i)) };
    }));
    setTouched(new Set(saved.bodies.map((_, i) => i)));
  }, [pairs.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const body = bodies[active];
  const patch = (p: Partial<Draft>) => setBodies(bodies.map((b, i) => (i === active ? { ...b, ...p } : b)));
  const owner = useMemo(() => Object.fromEntries(bodies.flatMap((b, i) => b.components.map((c) => [c, i]))) as Dict<number>, [bodies]);
  const moving = model.components.filter((c) => c.id in owner);
  const found = body && pairs.data ? candidates(pairs.data, body, bodies) : [];

  const toggle = (id: string) => {
    if (owner[id] !== undefined && owner[id] !== active) return;
    const components = body.components.includes(id) ? body.components.filter((c) => c !== id) : [...body.components, id];
    const first = model.components.find((c) => c.id === components[0])?.name;
    const next = { ...body, components, ...(!named && bodies.length === 1 && first && first !== "world" ? { id: first } : {}) };
    const all = bodies.map((b, i) => (i === active ? next : b));
    const list = pairs.data ? candidates(pairs.data, next, all) : [];
    // until the engineer has chosen, follow the parts; afterwards only drop what no longer applies
    next.pairs = touched.has(active) ? next.pairs.filter((p) => list.some((q) => q.id === p)) : likely(list);
    setBodies(all);
    if (next.id !== body.id && tip?.body === body.id) setTip({ ...tip, body: next.id }); // the point stays on this part
  };
  const pick = (id: string) => {
    setTouched(new Set(touched).add(active));
    patch({ pairs: body.pairs.includes(id) ? body.pairs.filter((p) => p !== id) : [...body.pairs, id] });
  };
  const material = (ids: string[], m: PartMaterial | null) => setMaterials((all) => {
    const next = { ...all };
    for (const id of ids) if (m) next[id] = { ...m, fill: m.fill ?? all[id]?.fill ?? 1 }; else delete next[id];
    return next;
  });
  const preset = (name: string): PartMaterial | null => {
    const density = MATERIALS.find(([n]) => n === name)?.[1];
    return density ? { density, source: `${name}, handbook density`, confidence: "estimated" } : null;
  };
  const nameOf = (m?: PartMaterial) => (m ? MATERIALS.find(([n, d]) => d === m.density && m.source.startsWith(n))?.[0] ?? "Other" : "");

  const problems = [
    ...bodies.filter((b) => b.range && b.range[0] >= b.range[1]).map((b) => `${b.id}: the travel must end above where it starts.`),
    ...bodies.flatMap((b) => [
      b.components.length === 0 && `${b.id || "The body"} has no parts yet: tick the parts that move.`,
      b.components.length > 0 && b.pairs.length + b.seats.length + b.journals.length === 0 && `${b.id}: choose the cylinders that carry ${b.joint}.`,
      (!b.id.trim() || !b.joint.trim()) && "Every body and joint needs a name."]),
    moving.some((c) => !materials[c.id]) && moving.length > 0 && `${moving.filter((c) => !materials[c.id]).length} moving parts have no material.`,
  ].filter(Boolean) as string[];

  const build = async () => {
    setBusy(true); setError(null);
    try {
      const used = Object.fromEntries(moving.map((c) => [c.id, materials[c.id]]));
      await api.buildMechanism(model.id, { bodies, materials: used, tip: tip ? { body: tip.body, point_mm: tip.point } : null });
      notify("ok", "Moving model built. Add a drive to simulate it."); onBuilt();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  const markers = useMemo<Marker[]>(() => (pairs.data ?? []).filter((p) => body?.pairs.includes(p.id))
    .flatMap((p) => [{ component: p.bore.component, geometry: p.bore.geometry, color: "#2e8b57" }]), [pairs.data, body]);
  const tint = Object.fromEntries(Object.entries(owner).map(([c, i]) => [c, BODY_COLORS[i % BODY_COLORS.length]]));
  const shown = model.components.filter((c) => c.name.toLowerCase().includes(filter.toLowerCase()));
  if (!body) return null;
  const slides = body.motion === "prismatic";

  return (
    <Panel title={saved ? "Change the moving model" : "Build the moving model"} actions={<>
      {onCancel && <button className="btn small" onClick={onCancel}>Cancel</button>}
      <button className="btn primary small" disabled={busy || problems.length > 0} onClick={build}><Wrench />{busy ? "Computing masses…" : "Build"}</button></>}>
      <p className="small muted" style={{ marginTop: 0 }}>STEP carries no motion and no material. State what moves, what carries the joint and what the parts are made of; the joint axis, masses and inertias are computed from the solids.</p>
      {error && <Alert kind="bad">{error}</Alert>}
      <div className="mech">
        <div className="mech-steps">
          {(bodies.length > 1 || model.components.length > 2) && (
            <div className="row center" style={{ flexWrap: "wrap", gap: 6 }}>
              {bodies.map((b, i) => <button key={i} className={`btn small ${i === active ? "primary" : ""}`} aria-pressed={i === active} onClick={() => setActive(i)}>
                <i className="swatch" style={{ background: BODY_COLORS[i % BODY_COLORS.length] }} />{b.id || "unnamed"}</button>)}
              <button className="btn ghost small" onClick={() => { setBodies([...bodies, { id: `body_${bodies.length + 1}`, parent: body.id, joint: `joint_${bodies.length + 1}`, components: [], seats: [], journals: [], pairs: [], range: null, reverse: false }]); setActive(bodies.length); }}><Plus />Another moving body</button>
              {bodies.length > 1 && <button className="btn ghost small" aria-label={`Remove ${body.id}`} onClick={() => { setBodies(bodies.filter((_, i) => i !== active).map((b) => (b.parent === body.id ? { ...b, parent: null } : b))); setActive(0); setTouched(new Set()); }}><Trash2 /></button>}
            </div>)}
          <h3>1. Parts that move together</h3>
          <div className="form">
            <Field label="Body name"><input className="input" value={body.id} onChange={(e) => { const id = e.target.value; setNamed(true); setBodies(bodies.map((b, i) => (i === active ? { ...b, id } : b.parent === body.id ? { ...b, parent: id } : b))); if (tip?.body === body.id) setTip({ ...tip, body: id }); }} /></Field>
            <Field label="Mounted on"><select value={body.parent ?? ""} onChange={(e) => patch({ parent: e.target.value || null, pairs: [] })}><option value="">The fixed parts</option>
              {bodies.filter((_, i) => i !== active).map((b) => <option key={b.id} value={b.id}>{b.id}</option>)}</select></Field>
          </div>
          {model.components.length > 8 && <input className="input" placeholder="Filter parts" aria-label="Filter parts" value={filter} onChange={(e) => setFilter(e.target.value)} />}
          <div className="mech-parts" role="group" aria-label="Moving parts">
            {shown.map((c) => { const other = owner[c.id] !== undefined && owner[c.id] !== active; return (
              <label key={c.id} className={`check ${other ? "dim" : ""}`} title={other ? `Already part of ${bodies[owner[c.id]].id}` : c.id}>
                <input type="checkbox" checked={owner[c.id] === active} disabled={other} onChange={() => toggle(c.id)} /><span>{c.name}</span></label>); })}
          </div>
          <h3>2. What carries the joint</h3>
          <div className="form">
            <Field label="Joint name"><input className="input" value={body.joint} onChange={(e) => patch({ joint: e.target.value })} /></Field>
            <Field label="The part"><select value={body.motion ?? "revolute"} onChange={(e) => patch({ motion: e.target.value as Draft["motion"], range: null })}>
              <option value="revolute">turns about this axis</option><option value="prismatic">slides along this axis</option></select></Field>
            <Travel label="Travel from" hint="Empty = no limit" slides={slides} value={body.range?.[0]} onChange={(v) => patch({ range: v === null ? null : [v, Math.max(body.range?.[1] ?? (slides ? 0.1 : Math.PI), v)] })} />
            <Travel label="Travel to" slides={slides} value={body.range?.[1]} onChange={(v) => patch({ range: v === null ? null : [Math.min(body.range?.[0] ?? (slides ? 0 : -Math.PI), v), v] })} />
          </div>
          <Load state={pairs} label="Looking for shafts in bores">{() => body.components.length === 0
            ? <p className="small muted">Tick the moving parts first: the shafts that sit in bores between them and the rest are listed here.</p>
            : found.length === 0 ? <Alert kind="warn">No shaft of these parts sits in a bore of the parts they are mounted on (or the other way round). Register the cylinders under Features and datums, or check which parts move.</Alert> : (
              <div className="table-wrap"><table className="grid"><thead><tr><th /><th>Bore</th><th>Shaft</th><th className="num">⌀ mm</th><th className="num">Clearance</th><th className="num">Axis through mm</th></tr></thead><tbody>
                {found.map((p) => (
                  <tr key={p.id} className="click" onClick={() => pick(p.id)}><td><input type="checkbox" aria-label={`Joint carried by ${p.bore.name} on ${p.shaft.name}`} checked={body.pairs.includes(p.id)} onClick={(e) => e.stopPropagation()} onChange={() => pick(p.id)} /></td>
                    <td>{p.bore.name}</td><td>{p.shaft.name}</td><td className="num">{fmt(p.bore.diameter, 5)}</td><td className="num">{fmt(p.clearance_mm * 1000, 3)} µm</td><td className="num">{vec(p.centre)}</td></tr>))}
              </tbody></table></div>)}</Load>
          {found.length > 0 && <p className="small muted">The snug ones on a common axis are ticked. Tick only what really guides the joint: the axis is the line through these seats, and their errors move it.{slides ? " A part that slides on two parallel rods is guided by the pairs of one of them; the other only keeps it from turning." : ""}
            {" "}<label className="nowrap"><input type="checkbox" checked={!!body.reverse} onChange={(e) => patch({ reverse: e.target.checked })} /> Turn the positive direction around</label></p>}
          {body.seats.length + body.journals.length > 0 && <p className="small muted">Also carried by {[...body.seats, ...body.journals].join(", ")} (registered features).</p>}
          <h3>3. Materials of the moving parts</h3>
          {moving.length === 0 ? <p className="small muted">The moving parts are listed here once chosen.</p> : (<>
            {moving.length > 1 && <Field label="Same material for all"><select value="" onChange={(e) => { const m = preset(e.target.value); if (m) material(moving.map((c) => c.id), m); }}>
              <option value="">Choose…</option>{MATERIALS.map(([n, d]) => <option key={n} value={n}>{n} ({d} kg/m³)</option>)}</select></Field>}
            <div className="table-wrap"><table className="grid"><thead><tr><th>Part</th><th>Material</th><th className="num">kg/m³</th><th className="num" title="Solid fraction of the volume; below 100 % for a 3D print with infill">Fill %</th><th className="num">Mass</th></tr></thead><tbody>
              {moving.map((c: Component) => { const m = materials[c.id]; return (
                <tr key={c.id}><td>{c.name}</td>
                  <td><select aria-label={`Material of ${c.name}`} value={nameOf(m)} onChange={(e) => material([c.id], e.target.value === "Other" ? { density: m?.density ?? NaN, source: "stated in the web app", confidence: "specified" } : preset(e.target.value))}>
                    <option value="">Choose…</option>{MATERIALS.map(([n]) => <option key={n}>{n}</option>)}<option>Other</option></select></td>
                  <td className="num" style={{ width: 90 }}>{m ? <Num ariaLabel={`Density of ${c.name}`} value={m.density} min={1} onChange={(v) => material([c.id], { ...m, density: v, source: "stated in the web app", confidence: "specified" })} /> : "–"}</td>
                  <td className="num" style={{ width: 74 }}>{m ? <Num ariaLabel={`Fill of ${c.name}`} value={(m.fill ?? 1) * 100} min={1} max={100} onChange={(v) => material([c.id], { ...m, fill: v / 100 })} /> : "–"}</td>
                  <td className="num">{m && c.volume_mm3 ? `${fmt(c.volume_mm3 * m.density * (m.fill ?? 1) * 1e-6, 4)} g` : "–"}</td></tr>); })}
            </tbody></table></div></>)}
          <h3>4. Point whose error is reported</h3>
          <div className="form">
            <Field label="Point"><select value={tip ? "given" : "auto"} onChange={(e) => setTip(e.target.value === "given" ? { body: body.id, point: [0, 0, 0] } : null)}>
              <option value="auto">Farthest from the joint axis</option><option value="given">A point I give</option></select></Field>
            {tip && <Field label="On body"><select value={tip.body} onChange={(e) => setTip({ ...tip, body: e.target.value })}>{bodies.map((b) => <option key={b.id}>{b.id}</option>)}</select></Field>}
          </div>
          {tip && <div className="form three">{["X", "Y", "Z"].map((a, i) => <Field key={a} label={`${a} (mm, assembly)`}><Num ariaLabel={`Point ${a}`} value={tip.point[i]} onChange={(v) => setTip({ ...tip, point: tip.point.map((q, j) => (j === i ? v : q)) })} /></Field>)}</div>}
          {problems.length > 0 && <ul className="small muted" style={{ paddingLeft: 18 }}>{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
        </div>
        <div className="mech-view">
          <Viewer modelId={model.id} stamp={model.geometry_fingerprint} components={model.components} pose={pose} tint={tint} markers={markers} height={520}
            onSelect={(id) => { if (id) toggle(id); }} legend="Click a part to add it to the moving body or take it off · green: seats that carry the joint" />
        </div>
      </div>
    </Panel>
  );
}

/** What was built, with a way back into the builder. */
export function MechanismSummary({ model, onEdit }: { model: ModelDetail; onEdit: () => void }) {
  const m = model.spec.mechanism;
  if (!m) return null;
  const names = Object.fromEntries(model.components.map((c) => [c.id, c.name]));
  const mass = (b: MovingBody) => model.components.filter((c) => c.body === b.id).reduce((s, c) => s + (c.mass_kg ?? 0), 0);
  return (
    <Panel title="Moving model built from the STEP parts" actions={<button className="btn small" onClick={onEdit}><Wrench />Change</button>} flush>
      <div className="table-wrap"><table className="grid"><thead><tr><th>Joint</th><th>Motion</th><th>Moves</th><th>Carried by</th><th className="num">Mass</th><th>Material data</th></tr></thead><tbody>
        {m.bodies.map((b) => { const weak = b.components.some((c) => !["specified", "measured"].includes(m.materials[c]?.confidence)); return (
          <tr key={b.id}><td>{b.joint}</td><td>{b.motion === "prismatic" ? "slides" : "turns"}</td><td className="wrap">{b.components.map((c) => names[c] ?? c).join(", ")}</td><td className="wrap">{[...b.seats, ...b.journals].join(", ")}</td>
            <td className="num">{fmt(mass(b) * 1000, 4)} g</td><td><Badge kind={weak ? "warn" : "ok"}>{weak ? "estimated" : "stated"}</Badge></td></tr>); })}
      </tbody></table></div>
    </Panel>
  );
}

/** Shown in place of the drive editor when a model has geometry but nothing that moves. */
export function NoDynamics({ model, onBuilt }: { model: ModelDetail; onBuilt: () => void }) {
  if (model.format === "step") return <MechanismBuilder model={model} onBuilt={onBuilt} />;
  return <Panel><Empty title="Geometry-only model">This model has no dynamics description. Import a STEP assembly to build one from its parts, import a URDF or MJCF model, or use the reference design.</Empty></Panel>;
}
