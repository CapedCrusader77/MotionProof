import { useMemo, useRef, useState } from "react";
import { Eye, EyeOff, Focus, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useModel, usePose } from "../hooks/useModel";
import { useApp } from "../stores/app";
import type { Check, Component, Dict, Feature, ModelDetail, Readiness } from "../lib/types";
import { Alert, Badge, Empty, Field, Load, NeedSelection, Num, Panel, Screen, cap, fmt, signed } from "../components/ui";
import { Viewer, type Marker } from "../components/Viewer";
import { nameOf, unitText, words } from "../lib/names";
import { unitsOf } from "../lib/joints";
import { companions, fromDrop, fromInput, modelFiles, suffix, type Picked } from "../lib/upload";

const FORMATS = [".step", ".stp", ".stl", ".obj", ".urdf", ".xml"];
const FEATURE_TYPES = ["shaft", "bore", "bearing_seat", "mounting_hole", "datum_plane", "datum_axis", "mating_face", "joint_interface", "gear_interface"];
/** Names of an imported file stay as they are in the file; those of the reference design are made readable. */
const partName = (m: ModelDetail, c: Component) => (m.spec.synthetic ? nameOf(c.name) : c.name);
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

// ---------------------------------------------------------------- import

const EXAMPLES: [Parameters<typeof api.exampleFile>[0], string, string][] = [
  ["hinge.step", "Use the example hinge", "STEP, three parts: an arm that turns in two cheeks"],
  ["slide.step", "Use the example linear axis", "STEP, three parts: a ram that slides in its bushings"],
  ["arm.urdf", "Use the example robot arm", "URDF: a six-axis arm with its limits and masses"]];

export function ImportScreen() {
  const { projectId, setModel, go, notify } = useApp();
  const [files, setFiles] = useState<Picked[]>([]);
  const [models, setModels] = useState<string[]>([]);  // the files that can be imported
  const [main, setMain] = useState("");
  const [units, setUnits] = useState("");
  const [over, setOver] = useState(false);
  const [stage, setStage] = useState<"idle" | "uploading" | "done">("idle");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Awaited<ReturnType<typeof api.importModel>> | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const folder = useRef<HTMLInputElement>(null);
  const detail = useAsync(result ? () => api.model(result.id) : null, [result?.id]);
  const pose = usePose(result?.id ?? null, {});
  if (!projectId) return <NeedSelection what="project" />;

  const ext = suffix(main);
  const isMesh = ext === ".stl" || ext === ".obj";
  const supported = !main || FORMATS.includes(ext);
  const sent = companions(files, main);
  const size = sent.reduce((n, f) => n + f.file.size, 0);
  const pick = async (list: Picked[]) => {
    if (list.length === 0) return;
    const found = await modelFiles(list, FORMATS);
    setFiles(list); setModels(found); setMain(found[0] ?? ""); setError(null); setResult(null); setStage("idle");
  };
  const example = async (name: Parameters<typeof api.exampleFile>[0]) => {
    try { const file = await api.exampleFile(name); await pick([{ path: file.name, file }]); }
    catch (e) { setError((e as Error).message); }
  };
  const upload = async () => {
    setStage("uploading"); setError(null);
    try {
      const r = await api.importModel(projectId, sent, main, units);
      setResult(r); setStage("done"); setModel(r.id);
      notify("ok", `${r.name} imported`);
    } catch (e) { setError((e as Error).message); setStage("idle"); }
  };

  return (
    <Screen title={result ? `${result.name} is imported` : "Import a model"} about={result ? undefined : "STEP solids, STL or OBJ meshes, or a robot in URDF or MJCF with the folder it was published in."}
      actions={result && <><button className="btn" onClick={() => { setResult(null); setMain(""); setFiles([]); }}>Import another</button><button className="btn primary" onClick={() => go("workbench")}>Open in workbench</button></>}>
      {!result && <div className={`drop ${over ? "over" : ""}`} role="button" tabIndex={0} style={{ maxWidth: 860 }}
        onClick={() => input.current?.click()} onKeyDown={(e) => { if (e.key === "Enter") input.current?.click(); }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void fromDrop(e.dataTransfer).then(pick); }}>
        <p><b>Drop a file or a folder here</b>, or click to choose files.</p>
        <p style={{ marginTop: 4 }}>A robot needs its meshes: drop its whole folder, or <button className="linkish" onClick={(e) => { e.stopPropagation(); folder.current?.click(); }} onKeyDown={(e) => e.stopPropagation()}>choose the folder</button>.</p>
        <input ref={input} type="file" multiple hidden accept={FORMATS.join(",")} onChange={(e) => { if (e.target.files) void pick(fromInput(e.target.files)); e.target.value = ""; }} />
        <input ref={(el) => { folder.current = el; el?.setAttribute("webkitdirectory", ""); }} type="file" multiple hidden aria-label="Folder" onChange={(e) => { if (e.target.files) void pick(fromInput(e.target.files)); e.target.value = ""; }} />
      </div>}
      {!main && !result && <Panel title="No file at hand?" flush><table className="grid" style={{ maxWidth: 860 }}><tbody>{EXAMPLES.map(([file, label, what]) => (
        <tr key={file}><td><button className="linkish" onClick={() => void example(file)}>{label}</button></td><td className="muted">{what}. Synthetic.</td></tr>))}</tbody></table></Panel>}
      {main && !result && <Panel title="Chosen file">
        <div className="col" style={{ maxWidth: 520 }}>
          {models.length > 1 && <Field label="Model file" hint={`${models.length} files in this selection can be imported`}>
            <select value={main} onChange={(e) => { setMain(e.target.value); setError(null); }}>{models.map((m) => <option key={m}>{m}</option>)}</select></Field>}
          <dl className="kv"><dt>File</dt><dd>{main}</dd><dt>Size</dt><dd>{size < 1e6 ? `${(size / 1e3).toFixed(1)} kB` : `${(size / 1e6).toFixed(1)} MB`}</dd>
            <dt>Files sent with it</dt><dd>{sent.length - 1}</dd></dl>
          {!supported && <Alert kind="bad">Files of type “{ext || "unknown"}” are not supported. These are: {FORMATS.join(", ")}.</Alert>}
          {isMesh && (
            <Field label="Length unit of the mesh" hint="Mesh files carry no unit, and none is guessed. Left open, the dimensions are imported as unknown.">
              <select value={units} onChange={(e) => setUnits(e.target.value)}>
                <option value="">Not stated</option><option value="mm">mm</option><option value="cm">cm</option><option value="m">m</option><option value="in">inch</option>
              </select></Field>)}
          <div className="row center">
            <button className="btn primary" disabled={!supported || stage === "uploading"} onClick={upload}>{stage === "uploading" ? "Reading the geometry…" : "Import"}</button>
            {stage === "uploading" && <span className="muted">Large STEP files can take a minute or two.</span>}
          </div>
        </div></Panel>}
      {error && <Alert kind="bad"><b>Import failed.</b> {error}</Alert>}
      {result && (<>
        <dl className="kv" style={{ maxWidth: 420 }}><dt>Format</dt><dd>{result.inventory.format.toUpperCase()}</dd><dt>Parts</dt><dd>{result.inventory.components.length}</dd>
          <dt>Unit of the geometry</dt><dd>{result.inventory.units.geometry}</dd></dl>
        {result.inventory.format === "step" && <Alert kind="warn">A STEP file does not say what moves. <button className="btn small" onClick={() => go("mechanics")}>Build the moving model</button> from its parts: the shafts that sit in bores are found for you.</Alert>}
        {result.inventory.warnings.map((w, i) => <Alert key={i} kind="warn">{cap(w)}</Alert>)}
        {detail.data && <Viewer modelId={detail.data.id} stamp={detail.data.geometry_fingerprint} components={detail.data.components} pose={pose} height={500} />}
      </>)}
    </Screen>
  );
}

// ---------------------------------------------------------------- workbench

const TONE = { ok: "ok", warning: "warn", error: "bad", info: "info" } as const;
const AREA: Record<string, string> = { geometry: "Geometry", provenance: "Origin", features: "Features", tolerances: "Tolerances", dynamics: "Motion", mechanics: "Drives", import: "Import", units: "Units" };

function Readiness_({ r }: { r: Readiness }) {
  const rank = { error: 0, warning: 1, info: 2, ok: 3 };
  return (
    <ul className="checks">{[...r.checks].sort((a, b) => rank[a.status] - rank[b.status]).map((c: Check, i) => (
      <li key={i}><Badge kind={TONE[c.status]}><span className="sr-only">{c.status}</span></Badge><div><b>{AREA[c.area] ?? words(c.area)}</b><p>{cap(c.message)}.</p></div></li>))}</ul>
  );
}

function Inspector({ c, model }: { c: Component; model: ModelDetail }) {
  const bb = c.bbox_mm ?? c.bbox;
  const feats = model.spec.features.filter((f) => f.component === c.id);
  const tols = model.spec.tolerances.filter((t) => t.component === c.id);
  return (<>
    <Panel>
      <dl className="kv">
        <dt>Moves with</dt><dd>{c.body === "world" ? "nothing, it is fixed" : c.body}</dd>
        {bb && <><dt>Extents</dt><dd>{bb[0].map((v, i) => fmt(bb[1][i] - v, 4)).join(" × ")} {c.mesh_units}</dd></>}
        <dt>Volume</dt><dd>{c.volume_mm3 == null ? "not known" : `${fmt(c.volume_mm3, 6)} mm³`}</dd>
        <dt>Mass</dt><dd>{c.mass_kg == null ? "not known, no density" : `${fmt(c.mass_kg * 1000, 5)} g`}</dd>
        {c.density_kg_m3 != null && <><dt>Density</dt><dd>{c.density_kg_m3} kg/m³</dd></>}
        {c.com_m && <><dt>Centre of mass</dt><dd>{c.com_m.map((v) => fmt(v * 1000, 4)).join(", ")} mm</dd></>}
        <dt>Origin of the data</dt><dd>{c.source ?? "not stated"}</dd>
      </dl>
      {c.note && <p className="small muted" style={{ marginTop: 10 }}>{cap(c.note)}</p>}
    </Panel>
    {tols.length > 0 && <Panel title="Tolerances"><table className="grid"><tbody>{tols.map((t) => <tr key={t.id}><td>{cap(t.parameter)}</td><td className="num">{fmt(t.nominal, 6)} <span className="faint">{signed(t.lower, 3)}, {signed(t.upper, 3)}</span> {unitText(t.unit)}</td></tr>)}</tbody></table></Panel>}
    {feats.length > 0 && <Panel title="Features"><table className="grid"><tbody>{feats.map((f) => <tr key={f.id}><td>{nameOf(f.id)}</td><td className="muted">{words(f.type)}</td><td>{f.datum && <span className="datum">{f.datum}</span>}</td></tr>)}</tbody></table></Panel>}
    {c.inertia_com_kgm2 && <Panel title="Inertia about the centre of mass, kg·m²">
      <table className="grid"><tbody>{c.inertia_com_kgm2.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className="num">{v.toExponential(2)}</td>)}</tr>)}</tbody></table></Panel>}
  </>);
}

export function WorkbenchScreen() {
  const model = useModel();
  const modelId = useApp((s) => s.modelId);
  const go = useApp((s) => s.go);
  const [selected, setSelected] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [isolate, setIsolate] = useState<string | null>(null);
  const [q, setQ] = useState<Dict>({});
  const pose = usePose(modelId, q);
  const readiness = useAsync(modelId ? () => api.validateModel(modelId) : null, [modelId, model.data?.fingerprint]);
  if (!modelId) return <NeedSelection what="model" />;

  const toggle = (id: string) => setHidden((h) => { const n = new Set(h); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <Load state={model}>{(m) => {
      const groups = Array.from(new Set(m.components.map((c) => c.group)));
      const sel = m.components.find((c) => c.id === selected) ?? null;
      const joints = pose?.joints ?? [];
      const r = readiness.data;
      const open = r?.checks.filter((c) => c.status === "warning" || c.status === "error").length ?? 0;
      return (
        <Screen title={m.name} bleed viewFirst about={<>{count(m.components.length, "part")}, {count(m.joints.length, "joint")}. {r && (r.status === "ready" ? "Ready for an experiment." : r.status === "blocked" ? <span className="neg">Not ready for an experiment: see the checks on the right.</span> : `Ready for an experiment, with ${count(open, "thing")} to know.`)}{m.spec.synthetic && " Synthetic reference design, not hardware."}</>}
          actions={<><button className="btn" onClick={() => go("mechanics")}>Mechanical model</button><button className="btn" onClick={() => go("tolerances")}>Tolerances</button></>}
          leftLabel="Parts and joints" leftWidth={272} leftFlush left={<>
            {joints.length > 0 && <div className="tree-group">Joints</div>}
            {joints.map((j) => {
              // a drive's end stops narrow the travel shown on the slider
              const stops = m.spec.drives[j.name]?.limits ?? null;
              const slides = j.type === "prismatic";
              const [k, u] = unitsOf(slides).position;
              const lo = stops ? stops[0] : j.range ? j.range[0] : slides ? -0.2 : -3.14;
              const at = (j.follows ? j.value : q[j.name] ?? m.spec.held_joints[j.name]) ?? 0;
              const hi = stops ? stops[1] : j.range ? j.range[1] : slides ? 0.2 : 3.14;
              return (
                <div key={j.name} style={{ padding: "5px 18px 8px" }}>
                  <div className="row" style={{ gap: 8 }}><span className="grow">{j.name} <span className="faint small" title={j.follows ? "The model file ties this joint to others: it moves with them" : stops ? `End stops at ${fmt(stops[0] * k, 3)} and ${fmt(stops[1] * k, 3)} ${u}` : undefined}>{j.follows ? "follows" : j.driven ? stops ? "driven, with end stops" : "driven" : ""}</span></span>
                    <span style={{ fontVariantNumeric: "tabular-nums" }}>{fmt(at * k, 3)}{slides ? " " : ""}{u}</span></div>
                  <input type="range" disabled={j.follows} style={{ width: "100%" }} aria-label={`${j.name} ${slides ? "position" : "angle"}`} min={lo} max={hi} step={slides ? (hi - lo) / 200 : 0.01}
                    value={at} onChange={(e) => setQ({ ...q, [j.name]: Number(e.target.value) })} />
                </div>); })}
            {joints.length === 0 && <><div className="tree-group">Joints</div><p className="muted small" style={{ padding: "2px 18px 8px" }}>None. {m.format === "step" ? <button className="linkish" onClick={() => go("mechanics")}>Say what moves</button> : "This model is geometry only."}</p></>}
            {groups.map((g) => (<div key={g}><div className="tree-group">{words(g)}</div>
              {m.components.filter((c) => c.group === g).map((c) => (
                <div key={c.id} className={`list-item part ${selected === c.id ? "selected" : ""} ${hidden.has(c.id) ? "dim" : ""}`} onClick={() => setSelected(c.id)}>
                  <button className="name linkish plain" onClick={(e) => { e.stopPropagation(); setSelected(selected === c.id ? null : c.id); }}>{partName(m, c)}</button>
                  <button className="btn ghost small" aria-pressed={isolate === c.id} onClick={(e) => { e.stopPropagation(); setIsolate(isolate === c.id ? null : c.id); }} aria-label={`Show only ${c.name}`} title="Show only this part"><Focus /></button>
                  <button className="btn ghost small" aria-pressed={hidden.has(c.id)} onClick={(e) => { e.stopPropagation(); toggle(c.id); }} aria-label={hidden.has(c.id) ? `Show ${c.name}` : `Hide ${c.name}`} title={hidden.has(c.id) ? "Show" : "Hide"}>{hidden.has(c.id) ? <EyeOff /> : <Eye />}</button>
                </div>))}</div>))}
          </>}
          rightLabel={sel ? "Selected part" : "Readiness"} rightWidth={336} right={sel ? <><div className="row center"><h2 className="grow">{partName(m, sel)}</h2><button className="btn ghost small" onClick={() => setSelected(null)}>Close</button></div><Inspector c={sel} model={m} /></>
            : <><h2>What this model stands on</h2><Load state={readiness}>{(d) => <Readiness_ r={d} />}</Load></>}>
          <Viewer modelId={m.id} stamp={m.geometry_fingerprint} components={m.components} pose={pose} selected={selected}
            onSelect={setSelected} hidden={hidden} isolate={isolate}
            legend="Drag to turn, right-drag to move, scroll to zoom. Click a part to read it." />
        </Screen>);
    }}</Load>
  );
}

// ---------------------------------------------------------------- features

const blank = (component: string): Feature => ({ id: "", component, type: "shaft", nominal: {}, unit: "mm", datum: null, mates_with: null,
  geometry: { kind: "none" }, source: "manual registration", status: "confirmed", note: null });

export function FeaturesScreen() {
  const model = useModel();
  const { modelId, notify } = useApp();
  const suggestions = useAsync(modelId ? () => api.suggestions(modelId) : null, [modelId]);
  const pose = usePose(modelId, {});
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState<Feature | null>(null);
  const [component, setComponent] = useState<string | null>(null);
  const markers = useMemo<Marker[]>(() => {
    const list: Marker[] = [];
    const feats = model.data?.spec.features ?? [];
    for (const f of feats) if (f.id === selected && f.geometry.kind !== "none") list.push({ component: f.component, geometry: f.geometry });
    if (draft && draft.geometry.kind !== "none") list.push({ component: draft.component, geometry: draft.geometry });
    return list;
  }, [model.data, selected, draft]);
  if (!modelId) return <NeedSelection what="model" />;

  const save = async () => {
    if (!draft) return;
    try {
      await api.saveFeature(modelId, { ...draft, id: draft.id.trim() });
      notify("ok", `Feature ${draft.id} saved`); setSelected(draft.id.trim()); setDraft(null); model.reload();
    } catch (e) { notify("error", (e as Error).message); }
  };
  const remove = async (id: string) => {
    try { await api.deleteFeature(modelId, id); notify("ok", `Feature ${id} removed`); setSelected(null); model.reload(); }
    catch (e) { notify("error", (e as Error).message); }
  };

  return (
    <Load state={model}>{(m) => {
      const comp = component ?? m.components[0]?.id ?? "";
      // a cylinder interrupted along its axis (two bearing seats in one housing) is several features
      const sug = (suggestions.data?.[comp] ?? []).flatMap((s) => (s.segments && s.segments.length > 1 ? s.segments.map((g) => ({ ...s, ...g })) : [s]));
      const nominalDia = draft?.nominal.diameter;
      const f = m.spec.features.find((x) => x.id === selected);
      const part = (id: string) => { const c = m.components.find((x) => x.id === id); return c ? partName(m, c) : id; };
      return (
        <Screen title="Features and datums" bleed viewFirst about="The shafts, bores, seats and planes that tolerances and fits refer to."
          actions={<button className="btn" onClick={() => setDraft(blank(comp))}>Register a feature</button>}
          leftLabel="Registered features" leftWidth={272} leftFlush left={<>
            {m.spec.features.length === 0 ? <Empty title="No feature yet">Register the shafts, bores, seats and planes of this model, so that tolerances can refer to them.</Empty>
              : <div className="list" style={{ paddingTop: 10 }}>{m.spec.features.map((x) => (
                <button key={x.id} className={`list-item ${selected === x.id ? "selected" : ""}`} aria-current={selected === x.id} onClick={() => { setSelected(x.id); setDraft(null); }}>
                  <span className="name">{m.spec.synthetic ? nameOf(x.id) : x.id}<small>{words(x.type)} on {part(x.component)}</small></span>
                  {x.status === "suggested" && <span className="faint small">unconfirmed</span>}{x.datum && <span className="datum" title={`Refers to datum ${x.datum}`}>{x.datum}</span>}
                </button>))}</div>}
            {m.spec.datums.length > 0 && <div className="tree-group">Datums</div>}
            {m.spec.datums.map((d) => <div key={d.id} className="list-item" style={{ cursor: "default" }}><span className="datum">{d.id}</span><span className="name">{m.spec.synthetic ? nameOf(d.feature) : d.feature} <span className="faint">({d.type})</span></span></div>)}
          </>}
          rightLabel="Feature" rightWidth={344} right={<>
            {draft ? (
              <Panel title="Feature" actions={<button className="btn ghost small" onClick={() => setDraft(null)}>Cancel</button>}>
                <div className="form">
                  <Field label="Feature id" wide><input className="input" value={draft.id} onChange={(e) => setDraft({ ...draft, id: e.target.value })} /></Field>
                  <Field label="Type"><select value={draft.type} onChange={(e) => setDraft({ ...draft, type: e.target.value })}>{FEATURE_TYPES.map((t) => <option key={t} value={t}>{words(t)}</option>)}</select></Field>
                  <Field label="Component"><select value={draft.component} onChange={(e) => { setDraft({ ...draft, component: e.target.value }); setComponent(e.target.value); }}>{m.components.map((c) => <option key={c.id} value={c.id}>{partName(m, c)}</option>)}</select></Field>
                  <Field label="Nominal diameter" hint="Empty if it has none"><Num value={nominalDia ?? NaN} onChange={(v) => { const n = { ...draft.nominal }; if (Number.isFinite(v)) n.diameter = v; else delete n.diameter; setDraft({ ...draft, nominal: n }); }} /></Field>
                  <Field label="Unit"><select value={draft.unit} onChange={(e) => setDraft({ ...draft, unit: e.target.value })}><option>mm</option><option>cm</option><option>m</option><option>in</option></select></Field>
                  <Field label="Datum reference"><select value={draft.datum ?? ""} onChange={(e) => setDraft({ ...draft, datum: e.target.value || null })}><option value="">None</option>{m.spec.datums.map((d) => <option key={d.id}>{d.id}</option>)}</select></Field>
                  <Field label="Mates with"><select value={draft.mates_with ?? ""} onChange={(e) => setDraft({ ...draft, mates_with: e.target.value || null })}><option value="">None</option>{m.spec.features.map((x) => <option key={x.id}>{x.id}</option>)}</select></Field>
                </div>
                <p className="small muted" style={{ margin: "10px 0" }}>{draft.geometry.kind === "none" ? "No geometry is attached. Use a cylinder found below to attach one." : `Attached to a ${draft.geometry.kind} of radius ${fmt(draft.geometry.radius ?? NaN)} mm.`}</p>
                <button className="btn primary" disabled={!draft.id.trim() || !draft.component} onClick={save}>Save</button>
              </Panel>
            ) : f ? (
              <Panel title={m.spec.synthetic ? nameOf(f.id) : f.id}>
                <dl className="kv"><dt>Id</dt><dd>{f.id}</dd><dt>Type</dt><dd>{words(f.type)}</dd><dt>On</dt><dd>{part(f.component)}</dd>
                  {Object.entries(f.nominal).map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt>{words(k)}</dt><dd>{v} {f.unit}</dd></div>)}
                  <dt>Datum</dt><dd>{f.datum ? <span className="datum">{f.datum}</span> : "none"}</dd><dt>Mates with</dt><dd>{f.mates_with ? (m.spec.synthetic ? nameOf(f.mates_with) : f.mates_with) : "nothing"}</dd>
                  <dt>Geometry</dt><dd>{f.geometry.kind === "none" ? "not attached" : words(f.geometry.kind)}</dd><dt>Source</dt><dd>{f.source}</dd></dl>
                <div className="row" style={{ marginTop: 12 }}><button className="btn small" onClick={() => setDraft({ ...f })}>Edit</button>
                  <button className="btn small danger" onClick={() => remove(f.id)}><Trash2 />Remove</button></div>
              </Panel>) : <p className="muted">Choose a feature on the left, or click a part to see the cylinders on it.</p>}
            <Panel title="Cylinders on this part" foot={sug.length ? "Found on the solid. A STEP file does not say what they are for, so confirm before use." : undefined}>
              <select value={comp} onChange={(e) => setComponent(e.target.value)} aria-label="Component for suggestions">{m.components.map((c) => <option key={c.id} value={c.id}>{partName(m, c)}</option>)}</select>
              {sug.length === 0 ? <p className="small muted" style={{ marginTop: 8 }}>{m.format === "step" ? "None found on this part." : "They are found on imported STEP solids. Features of other models are registered by hand."}</p> : (
                <table className="grid" style={{ marginTop: 6 }}><thead><tr><th>Kind</th><th className="num">Ø mm</th><th className="num">Length mm</th><th /></tr></thead><tbody>
                  {sug.map((s, i) => (<tr key={i}><td>{s.external ? "shaft" : "bore"}</td><td className="num">{fmt(s.diameter, 6)}</td><td className="num">{fmt(s.length, 5)}</td>
                    <td><button className="btn small" onClick={() => setDraft({ ...blank(comp), type: s.suggested_type, id: `${comp}_${s.suggested_type}_${i + 1}`,
                      nominal: { diameter: Number(s.diameter.toFixed(6)) }, source: "detected cylinder, confirmed by user",
                      geometry: { kind: "cylinder", point: s.axis_start, direction: s.axis_direction, radius: s.radius, length: s.length, face_index: s.faces[0] } })}>Use</button></td></tr>))}
                </tbody></table>)}
            </Panel></>}>
          <Viewer modelId={m.id} stamp={m.geometry_fingerprint} components={m.components} pose={pose} markers={markers}
            selected={draft?.component ?? f?.component ?? component}
            onSelect={(id) => { if (id) { setComponent(id); setSelected(null); if (draft) setDraft({ ...draft, component: id }); } }}
            legend="Click a part to see the cylinders on it. The chosen feature is drawn over the part." />
        </Screen>);
    }}</Load>
  );
}
