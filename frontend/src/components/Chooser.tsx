// Shown by any screen that needs a project, model or experiment before it can work. Instead of a
// dead end, it lists what exists in the workspace (real backend data) so one click selects it,
// and offers the labelled reference design as a quick start.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { SCREENS, screenOf } from "../lib/stages";
import { words } from "../lib/names";
import { useApp } from "../stores/app";
import type { ProjectDetail } from "../lib/types";
import { Alert, Panel, Screen, Spinner, pct } from "./ui";

type What = "project" | "model" | "experiment";
interface Pick { id: string; name: string; about: string; use: () => void }

export function Chooser({ what }: { what: What }) {
  const { route, setProject, setModel, setExperiment, go, notify } = useApp();
  const [projects, setProjects] = useState<ProjectDetail[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    api.projects()
      .then((list) => Promise.all(list.map((p) => api.project(p.id))))
      .then((d) => { if (live) setProjects(d); })
      .catch((e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, []);
  const quickStart = async () => {
    setBusy(true);
    try {
      const target = projects?.[0] ?? await api.createProject("Sandbox", "Created from the quick start to explore the labelled reference design.");
      const m = await api.createReference(target.id);
      setProject(target.id); setModel(m.id);
      notify("ok", `Reference design added to ${target.name}`);
    } catch (e) { notify("error", (e as Error).message); } finally { setBusy(false); }
  };
  const screen = SCREENS.some((s) => s.route === route) ? screenOf(route).label : "This screen";
  const several = (projects?.length ?? 0) > 1;
  const picks: Pick[] = what === "project" ? (projects ?? []).map((p) => ({ id: p.id, name: p.name, about: `${p.models.length} ${p.models.length === 1 ? "model" : "models"}, ${p.experiments.length} ${p.experiments.length === 1 ? "experiment" : "experiments"}`, use: () => setProject(p.id) }))
    : what === "model" ? (projects ?? []).flatMap((p) => p.models.map((m) => ({ id: m.id, name: m.name, about: `${several ? `${p.name}, ` : ""}${m.synthetic ? "synthetic reference design" : words(m.kind).toLowerCase()}`, use: () => { setProject(p.id); setModel(m.id); } })))
      : (projects ?? []).flatMap((p) => p.experiments.map((e) => ({ p, e }))).sort((a, b) => b.e.created.localeCompare(a.e.created)).map(({ p, e }) => ({ id: e.id, name: e.name,
        about: `${several ? `${p.name}, ` : ""}${e.summary ? `${e.summary.scenarios.completed.toLocaleString("en-GB")} assemblies, ${e.summary.all_constraints.pass_fraction === null ? `${e.summary.scenarios.failed} fail` : `${pct(e.summary.all_constraints.pass_fraction, 0)} pass`}` : words(e.status).toLowerCase()}`, use: () => { setProject(p.id); setModel(e.model_id); setExperiment(e.id); } }));
  return (
    <Screen title={`${screen} needs ${what === "experiment" ? "an experiment" : `a ${what}`}`} about={picks.length ? "Choose one to go on." : projects ? { project: "There is no project yet.", model: "There is no model yet. Import your own under Model, or try the reference design.", experiment: "There is no experiment yet. Build one first." }[what] : undefined}>
      {error && <Alert kind="bad">{error}</Alert>}
      {!projects && !error && <Spinner label="Reading the workspace" />}
      {picks.length > 0 && <Panel flush><ul className="choices">{picks.map((p) => <li key={p.id}><button onClick={p.use}><b>{p.name}</b><span>{p.about}</span></button></li>)}</ul></Panel>}
      {projects && <div className="row wrap" style={{ gap: 10 }}>
        {what === "experiment" ? <button className={`btn ${picks.length ? "" : "primary"}`} onClick={() => go("builder")}>Build an experiment</button>
          : <button className={`btn ${picks.length ? "" : "primary"}`} disabled={busy} onClick={quickStart} title="Adds the synthetic NEMA 17 planetary joint that MotionProof generates (labelled synthetic)">{busy ? "Adding…" : "Start with the reference design"}</button>}
        <button className="btn ghost" onClick={() => go("projects")}>Projects</button></div>}
    </Screen>
  );
}
