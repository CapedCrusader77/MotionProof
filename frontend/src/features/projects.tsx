import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useApp, type Route } from "../stores/app";
import { Menu } from "../components/Menu";
import { Delete, Describe, Extend } from "../components/Manage";
import { Badge, Empty, Field, Load, Modal, Panel, Screen, pct } from "../components/ui";
import { Rate } from "../components/charts";
import { rerun } from "../lib/rerun";
import { words } from "../lib/names";
import type { ExperimentRow, ModelRow, ProjectDetail } from "../lib/types";

const day = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { year: "numeric", month: "short", day: "numeric" });
const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;

export function statusBadge(status: string) {
  return <Badge kind={status === "completed" ? "ok" : status === "failed" ? "bad" : status === "running" || status === "queued" ? "run" : status === "interrupted" ? "warn" : "plain"}>{status}</Badge>;
}

/** What the project has to say in one sentence, and what to do next. */
function outlook(p: ProjectDetail): { text: string; action: string; route: Route; exp?: ExperimentRow } {
  if (p.models.length === 0) return { text: "There is no model yet. Import a CAD file or a robot, or add the reference design to look around.", action: "Import a model", route: "import" };
  const exps = [...p.experiments].sort((a, b) => b.created.localeCompare(a.created));
  const running = exps.find((e) => e.status === "running" || e.status === "queued");
  if (running) return { text: `“${running.name}” is running.`, action: "Watch it", route: "monitor", exp: running };
  const done = exps.find((e) => e.summary);
  if (done) { const s = done.summary!; return { text: s.all_constraints.pass_fraction === null ? `The latest experiment, “${done.name}”, has results.` : `In the latest experiment, “${done.name}”, ${s.scenarios.passed.toLocaleString("en-GB")} of ${s.all_constraints.n.toLocaleString("en-GB")} assemblies meet every requirement.`,
    action: "See what fails", route: "robustness", exp: done }; }
  return { text: "The model is ready for a first experiment: choose a task, how many assemblies to build and what they have to achieve.", action: "Build an experiment", route: "builder" };
}

export function ProjectsScreen() {
  const { projectId, setProject, setModel, setExperiment, go, notify } = useApp();
  const projects = useAsync(() => api.projects(), []);
  const detail = useAsync(projectId ? () => api.project(projectId) : null, [projectId]);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [dialog, setDialog] = useState<"edit" | "delete" | null>(null);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("");
  // the only project there is opens by itself: a fresh start would look empty otherwise
  useEffect(() => { if (!projectId && projects.data?.length === 1) setProject(projects.data[0].id); }, [projectId, projects.data, setProject]);
  // the first start makes a project in the background, and a running experiment comes to an end
  const looks = useRef(0);
  const making = projects.data?.length === 0, running = detail.data?.id === projectId && (detail.data?.experiments.some((e) => e.status === "running" || e.status === "queued") || (detail.data?.demo === 1 && detail.data.experiments.length === 0));
  useEffect(() => {
    if (!making && !running) return;
    const again = window.setInterval(() => { if (running) detail.reload(); else if (looks.current++ < 10) projects.reload(); }, 2000);
    return () => window.clearInterval(again);
  }, [making, running]); // eslint-disable-line react-hooks/exhaustive-deps

  const create = async () => {
    setBusy(true);
    try {
      const p = await api.createProject(name.trim(), description.trim());
      setProject(p.id);
      setCreating(false); setName(""); setDescription("");
      projects.reload();
      notify("ok", `Project ${p.name} created`);
    } catch (e) { notify("error", (e as Error).message); } finally { setBusy(false); }
  };
  const addReference = async () => {
    if (!projectId) return;
    setBusy(true);
    try {
      const m = await api.createReference(projectId);
      setModel(m.id);
      detail.reload(); projects.reload();
      notify("ok", "Reference design added. It is synthetic: its values are assumed.");
      go("workbench");
    } catch (e) { notify("error", (e as Error).message); } finally { setBusy(false); }
  };
  const file = useRef<HTMLInputElement>(null);
  const openFile = async (f: File) => {
    setBusy(true);
    try { const p = await api.importProject(f); setProject(p.id); projects.reload(); notify("ok", `${p.name} is opened as a new project`); }
    catch (e) { notify("error", (e as Error).message); } finally { setBusy(false); }
  };
  const changed = () => { detail.reload(); projects.reload(); };
  const openExp = (e: ExperimentRow, route: Route) => { setModel(e.model_id); setExperiment(e.id); go(route); };
  const p = projectId && detail.data?.id === projectId ? detail.data : null;
  const next = p ? outlook(p) : null;

  return (
    <>
      <Screen title={p ? p.name : "Projects"} about={p ? p.description || undefined : "A project holds the models of one mechanism, their tolerances and the experiments on them."}
        leftLabel="Projects" leftWidth={264} leftFlush
        leftFoot={<><button className="btn" onClick={() => setCreating(true)}>New project</button>
          <button className="btn ghost" disabled={busy} onClick={() => file.current?.click()}>{busy ? "Opening…" : "Open a project file"}</button>
          <input ref={file} type="file" accept=".zip" hidden aria-label="Project file" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void openFile(f); }} /></>}
        actions={p && <>
          <button className="btn" onClick={() => go("import")}>Import a model</button>
          <button className="btn" disabled={busy} onClick={addReference} title="A synthetic NEMA 17 planetary joint, generated by MotionProof">{busy ? "Adding…" : "Add reference design"}</button>
          <Menu label="Change this project" items={[{ label: "Rename and describe", act: () => setDialog("edit") }, { label: "Save as a file", act: () => { notify("info", "Packing the project…"); api.saveProject(p.id).catch((e: Error) => notify("error", e.message)); } }, { label: "Delete project", danger: true, act: () => setDialog("delete") }]} /></>}
        left={<>
          {(projects.data?.length ?? 0) > 6 && <div style={{ padding: "12px 14px 4px" }}><input className="input" placeholder="Filter projects" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter projects" /></div>}
          <Load state={projects}>{(all) => { const list = all.filter((x) => `${x.name} ${x.id}`.toLowerCase().includes(filter.toLowerCase())); return all.length === 0 ? (
            <Empty title="No projects yet" action={<button className="btn primary" onClick={() => setCreating(true)}>Create the first project</button>}>Start with one project per mechanism.</Empty>
          ) : list.length === 0 ? <p className="muted" style={{ padding: "8px 18px" }}>No project is called “{filter}”.</p> : (
            <div className="list" style={{ paddingTop: 10 }}>{list.map((x) => (
              <button key={x.id} className={`list-item ${x.id === projectId ? "selected" : ""}`} aria-current={x.id === projectId} onClick={() => setProject(x.id)}>
                <span className="name">{x.name}<small>{plural(Number(x.models), "model")}, {plural(Number(x.experiments), "experiment")}</small></span>
              </button>))}</div>
          ); }}</Load></>}>
        {!projectId ? <Empty title="No project open">Open one on the left, or create one.</Empty> : (
          <Load state={detail}>{(d) => (<>
            {next && <div className="row center wrap" style={{ gap: "10px 20px", background: "var(--accent-weak)", padding: "12px 16px", borderRadius: "var(--radius)" }}>
              <p className="grow" style={{ flexBasis: 320 }}>{next.text}</p>
              <button className="btn primary" onClick={() => (next.exp ? openExp(next.exp, next.route) : go(next.route))}>{next.action}</button></div>}
            {d.models.map((m) => <ModelSection key={m.id} m={m} exps={d.experiments.filter((e) => e.model_id === m.id)} open={openExp} changed={changed}
              enter={(route) => { setModel(m.id); go(route); }} />)}
          </>)}</Load>
        )}
      </Screen>
      {creating && (
        <Modal title="New project" onClose={() => setCreating(false)} foot={<>
          <button className="btn" onClick={() => setCreating(false)}>Cancel</button>
          <button className="btn primary" disabled={busy || name.trim().length === 0} onClick={create}>Create</button></>}>
          <div className="col">
            <Field label="Name"><input className="input" autoFocus value={name} maxLength={120} onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) void create(); }} /></Field>
            <Field label="Description (optional)"><textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
          </div>
        </Modal>
      )}
      {p && dialog === "edit" && <Describe title="Project" name={p.name} note={p.description ?? ""} noteLabel="Description (optional)" save={(name, description) => api.editProject(p.id, { name, description })} onClose={() => setDialog(null)} onSaved={changed} />}
      {p && dialog === "delete" && <Delete title="Delete project" keep="Keep project" act={() => api.deleteProject(p.id)} onClose={() => setDialog(null)} onDone={() => { setProject(null); projects.reload(); notify("ok", "Project deleted"); }}>
        This deletes {p.name} with all of its models, original CAD files, experiments and reports.</Delete>}
    </>
  );
}

/** A model with its experiments under it: what was asked of it and how it did. */
function ModelSection({ m, exps, open, enter, changed }: { m: ModelRow; exps: ExperimentRow[]; open: (e: ExperimentRow, route: Route) => void; enter: (route: Route) => void; changed: () => void }) {
  const { modelId, experimentId, setModel, setExperiment, setTemplate, notify } = useApp();
  const [dialog, setDialog] = useState<{ what: "model" | "delete-model" } | { what: "exp" | "delete-exp" | "extend"; e: ExperimentRow } | null>(null);
  const shut = () => setDialog(null);
  const rows = [...exps].sort((a, b) => b.created.localeCompare(a.created));
  return (
    <Panel title={<button className="linkish" style={{ color: "inherit", textDecorationColor: "var(--border-strong)" }} onClick={() => enter("workbench")}>{m.name}</button>}
      actions={<><span className="faint small">{m.synthetic ? "synthetic reference" : m.kind.toUpperCase()}, {day(m.created)}</span>
        <button className="btn small" onClick={() => enter("tolerances")}>Tolerances</button><button className="btn small" onClick={() => enter("builder")}>New experiment</button>
        <Menu label={`Change ${m.name}`} items={[{ label: "Rename and note", act: () => setDialog({ what: "model" }) }, { label: "Delete model", danger: true, act: () => setDialog({ what: "delete-model" }) }]} /></>} flush>
      {m.note && <p className="note" style={{ marginBottom: 10 }}>{m.note}</p>}
      {rows.length === 0 ? <Empty title="No experiment yet">An experiment builds virtual copies of this model from its tolerances and moves every one of them.</Empty> : (
        <div className="table-wrap"><table className="grid"><thead><tr><th>Experiment</th><th className="num">Assemblies</th><th className="num">Pass</th><th className="wide-only" style={{ width: "24%", minWidth: 130 }}>with 95 % interval, 0 to 100 %</th><th className="wide-only">What fails</th><th><span className="sr-only">Details</span></th></tr></thead>
          <tbody>{rows.map((e) => { const s = e.summary?.scenarios, a = e.summary?.all_constraints; const fails = Object.entries(e.summary?.failure_categories ?? {}).sort((x, y) => Number(y[1]) - Number(x[1])); return (
            <tr key={e.id} className="click" tabIndex={0} onClick={() => open(e, e.summary ? "robustness" : "monitor")} onKeyDown={(k) => { if (k.key === "Enter" && k.target === k.currentTarget) open(e, e.summary ? "robustness" : "monitor"); }}>
              <td><b style={{ fontWeight: 600 }}>{e.name}</b><small>{day(e.created)}</small>{e.note && <span className="row-note">{e.note}</span>}</td>
              <td className="num">{s ? s.completed.toLocaleString("en-GB") : "–"}</td>
              <td className="num">{a ? pct(a.pass_fraction) : "–"}</td>
              <td className="mid wide-only">{a?.pass_fraction != null ? <Rate value={a.pass_fraction} interval={a.interval} /> : e.status === "completed" ? <span className="faint">no estimate: {e.summary ? "a probe design" : "no results"}</span> : statusBadge(e.status)}</td>
              <td className="wide-only">{!s ? "" : fails.length === 0 ? <span className="muted">nothing</span> : fails.slice(0, 3).map(([k, v]) => `${words(k)} ${v}`).join(", ")}</td>
              <td className="nowrap" style={{ textAlign: "right" }}>{s && s.failed > 0 && <button className="btn ghost small wide-only" onClick={(k) => { k.stopPropagation(); open(e, "sensitivity"); }}>Sensitivity</button>}
                {s && <button className="btn ghost small" onClick={(k) => { k.stopPropagation(); open(e, "reports"); }}>Report</button>}
                <Menu label={`Change ${e.name}`} items={[{ label: "Rename and note", act: () => setDialog({ what: "exp", e }) }, { label: "Run again on the model as it is now", act: () => void rerun(e.id) }, { label: "New experiment like this", act: () => { setModel(e.model_id); setTemplate(e.id); enter("builder"); } }, { label: "More assemblies", hidden: a?.pass_fraction == null || !a.interval || s?.completed !== s?.total, act: () => setDialog({ what: "extend", e }) },
                  { label: "Before and after", hidden: !s || rows.length < 2, act: () => open(e, "versus") }, { label: "Delete experiment", danger: true, act: () => setDialog({ what: "delete-exp", e }) }]} /></td></tr>); })}
          </tbody></table></div>)}
      {dialog?.what === "model" && <Describe title="Model" name={m.name} note={m.note} noteLabel="Note (optional)" save={(name, note) => api.describeModel(m.id, { name, note })} onClose={shut} onSaved={changed} />}
      {dialog?.what === "delete-model" && <Delete title="Delete model" keep="Keep model" act={() => api.deleteModel(m.id)} onClose={shut} onDone={() => { if (modelId === m.id) { setExperiment(null); setModel(null); } changed(); notify("ok", "Model deleted"); }}>
        This deletes {m.name} with its original files{exps.length ? ` and the ${plural(exps.length, "experiment")} made from it` : ""}.</Delete>}
      {dialog?.what === "exp" && <Describe title="Experiment" name={dialog.e.name} note={dialog.e.note} noteLabel="Note (optional)" hint="What it was for, or what it showed. The stored run is not touched." save={(name, note) => api.describeExperiment(dialog.e.id, { name, note })} onClose={shut} onSaved={changed} />}
      {dialog?.what === "delete-exp" && <Delete title="Delete experiment" keep="Keep experiment" act={() => api.deleteExperiment(dialog.e.id)} onClose={shut} onDone={() => { if (experimentId === dialog.e.id) setExperiment(null); changed(); notify("ok", "Experiment deleted"); }}>
        This deletes “{dialog.e.name}” with all its results and analyses.</Delete>}
      {dialog?.what === "extend" && <Extend exp={dialog.e} onClose={shut} />}
    </Panel>
  );
}
