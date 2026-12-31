// The one place that says which project, model and experiment the screens are about, and changes it.
import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { api } from "../lib/api";
import { copyLink } from "../lib/links";
import { useApp } from "../stores/app";
import type { ProjectDetail } from "../lib/types";
import { Badge, Spinner, pct } from "./ui";

export function StudySwitcher({ project }: { project: ProjectDetail | null }) {
  const { projectId, modelId, experimentId, setProject, setModel, setExperiment, go } = useApp();
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState<ProjectDetail[] | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    api.projects().then((l) => Promise.all(l.map((p) => api.project(p.id)))).then(setAll, () => setAll([]));
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); box.current?.querySelector("button")?.focus(); } };
    window.addEventListener("mousedown", away); window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("mousedown", away); window.removeEventListener("keydown", esc); };
  }, [open]);
  const model = project?.models.find((m) => m.id === modelId);
  const exp = project?.experiments.find((e) => e.id === experimentId);
  const pick = (p: ProjectDetail, m: string | null, e: string | null) => { setProject(p.id); setModel(m); setExperiment(e); setOpen(false); };
  return (
    <div className="study" ref={box}>
      <button className="study-button" aria-expanded={open} aria-haspopup="true" onClick={() => setOpen(!open)} title="Change the project, model or experiment">
        <span>{!project ? "Choose a project" : <><b>{model?.name ?? project.name}</b>{exp ? `, ${exp.name}` : model ? "" : ", no model chosen"}</>}</span><ChevronDown aria-hidden="true" /></button>
      {open && (
        <div className="pop study-pop" role="group" aria-label="Projects, models and experiments">
          {!all ? <div style={{ padding: 14 }}><Spinner label="Reading the workspace" /></div> : all.length === 0 ? <p className="muted" style={{ padding: "8px 14px" }}>No projects yet.</p> : all.map((p) => (
            <div key={p.id}>
              <div className="study-project"><button onClick={() => { setProject(p.id); setOpen(false); go("projects"); }}>{p.name}</button></div>
              {p.models.length === 0 && <p className="small faint" style={{ padding: "2px 26px 6px" }}>No model yet.</p>}
              {p.models.map((m) => (
                <div key={m.id}>
                  <button className="study-row" aria-current={p.id === projectId && m.id === modelId && !experimentId} onClick={() => pick(p, m.id, null)}><span>{m.name}</span><span>{m.synthetic ? "synthetic" : m.kind}</span></button>
                  {p.experiments.filter((e) => e.model_id === m.id).map((e) => (
                    <button key={e.id} className="study-row exp" aria-current={e.id === experimentId} onClick={() => pick(p, m.id, e.id)}><span>{e.name}</span>
                      <span>{e.status === "running" ? <Badge kind="run">running</Badge> : e.summary?.all_constraints.pass_fraction != null ? `${pct(e.summary.all_constraints.pass_fraction)} pass` : e.status}</span></button>))}
                </div>))}
            </div>))}
          <div className="pop-foot"><button className="btn small" onClick={() => { setOpen(false); go("projects"); }}>Manage projects</button>
            {projectId && <button className="btn small" onClick={() => { setOpen(false); go("import"); }}>Import a model</button>}
            {modelId && <button className="btn small" onClick={() => { setOpen(false); go("builder"); }}>New experiment</button>}
            <span className="spacer" /><button className="btn ghost small" onClick={() => { setOpen(false); void copyLink(); }}>Copy link</button></div>
        </div>)}
    </div>
  );
}
