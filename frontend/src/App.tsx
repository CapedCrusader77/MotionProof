import { lazy, Suspense, useEffect, useState } from "react";
import { LogOut, Menu, Moon, Search, Settings, Sun, X } from "lucide-react";
import { api, auth } from "./lib/api";
import { useAsync } from "./hooks/useAsync";
import { factsOf, useApp, type Facts, type Route } from "./stores/app";
import { STAGES, screenOf, stageOf, type Need } from "./lib/stages";
import type { ProjectDetail } from "./lib/types";
import { Badge, ErrorBoundary, Spinner, pct } from "./components/ui";
import { CommandPalette, openPalette } from "./components/CommandPalette";
import { Mark } from "./components/Mark";
import { startLinks } from "./lib/links";
import { Shortcuts, useShortcuts } from "./components/Shortcuts";
import { StudySwitcher } from "./components/StudySwitcher";
import { ProjectsScreen } from "./features/projects";
import { PublicSite } from "./features/home";

// Every screen is loaded when it is opened; three.js comes only with the screens that draw in 3D.
// After a rebuild the chunk names change; a page loaded before that asks for files that no longer
// exist. Reload once to pick up the new build instead of showing a broken screen.
function chunk<T>(load: () => Promise<T>): () => Promise<T> {
  return () => load().then((m) => { sessionStorage.removeItem("mp-chunk-reload"); return m; }, (e: unknown) => {
    if (!sessionStorage.getItem("mp-chunk-reload")) { sessionStorage.setItem("mp-chunk-reload", "1"); window.location.reload(); }
    throw e;
  });
}
type Screens<K extends string> = Record<K, React.ComponentType>;
const part = <K extends string>(load: () => Promise<Screens<K>>, name: K) => lazy(() => load().then((m) => ({ default: m[name] })));
const models = chunk(() => import("./features/models"));
const manufacturing = chunk(() => import("./features/manufacturing"));
const asbuilt = chunk(() => import("./features/asbuilt"));
const mechanics = chunk(() => import("./features/mechanics"));
const experiments = chunk(() => import("./features/experiments"));
const robustness = chunk(() => import("./features/robustness"));
const analysis = chunk(() => import("./features/analysis"));
const reliability = chunk(() => import("./features/reliability"));
const lab = chunk(() => import("./features/lab"));
const calibration = chunk(() => import("./features/calibration"));
const reports = chunk(() => import("./features/reports"));
const external = chunk(() => import("./features/external"));
const procurement = chunk(() => import("./features/procurement"));
const gates = chunk(() => import("./features/gates"));
const budget = chunk(() => import("./features/budget"));
const versus = chunk(() => import("./features/versus"));
const explore = chunk(() => import("./features/explore"));
const tighter = chunk(() => import("./features/tighter"));

const SCREEN: Record<Route, React.ComponentType> = {
  projects: ProjectsScreen,
  import: part(models, "ImportScreen"), workbench: part(models, "WorkbenchScreen"), features: part(models, "FeaturesScreen"),
  tolerances: part(manufacturing, "TolerancesScreen"), virtual: part(manufacturing, "VirtualAssemblyScreen"),
  mechanics: part(mechanics, "MechanicsScreen"), asbuilt: part(asbuilt, "AsBuiltScreen"),
  builder: part(experiments, "BuilderScreen"), monitor: part(experiments, "MonitorScreen"),
  robustness: part(robustness, "RobustnessScreen"), sensitivity: part(analysis, "SensitivityScreen"), worstcase: part(analysis, "WorstCaseScreen"),
  optimisation: part(analysis, "OptimisationScreen"), comparison: part(analysis, "ComparisonScreen"),
  adaptive: part(reliability, "AdaptiveScreen"), workspace: part(reliability, "WorkspaceScreen"), degradation: part(reliability, "DegradationScreen"),
  fidelity: part(reliability, "FidelityScreen"), investigate: part(reliability, "InvestigationScreen"),
  process: part(lab, "ProcessScreen"), hardware: part(lab, "HardwareScreen"), challenge: part(lab, "ChallengeScreen"), trust: part(lab, "TrustScreen"), benchmarks: part(lab, "BenchmarksScreen"),
  calibration: part(calibration, "CalibrationScreen"), reports: part(reports, "ReportsScreen"), settings: part(reports, "SettingsScreen"),
  external: part(external, "ExternalValidationScreen"), parts: part(procurement, "ProcurementScreen"), gates: part(gates, "GatesScreen"), budget: part(budget, "BudgetScreen"),
  versus: part(versus, "VersusScreen"), tighter: part(tighter, "TighterScreen"), explore: part(explore, "ExploreScreen"),
};

const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;

/** Where the study stands, one figure per stage. */
function factOf(stage: string, p: ProjectDetail | null, f: Facts | null, experimentId: string | null, modelId: string | null): { text: string; bad?: boolean } {
  const e = p?.experiments.find((x) => x.id === experimentId);
  const s = e?.summary;
  switch (stage) {
    case "projects": return { text: p?.name ?? "none open" };
    case "model": return { text: f ? `${count(f.parts, "part")}, ${count(f.drives, "drive")}` : modelId ? "…" : p?.models.length ? "none chosen" : "none yet" };
    case "tolerances": return { text: !f ? "–" : f.tolerances ? count(f.tolerances, "dimension") : "none yet" };
    case "experiment": return { text: e?.status === "running" || e?.status === "queued" ? "running" : s ? count(s.scenarios.completed, "assembly", "assemblies") : e ? "not run" : p?.experiments.length ? "none chosen" : "none yet" };
    case "results": return s?.all_constraints.pass_fraction == null ? { text: s ? `${s.scenarios.failed} fail` : "–" } : { text: `${pct(s.all_constraints.pass_fraction, 0)} pass` };
    case "improve": return { text: s ? (s.scenarios.failed ? `${s.scenarios.failed} still fail` : "nothing fails") : "–" };
    case "evidence": return { text: !f ? "–" : f.measured ? `${f.measured} of ${f.tolerances} measured` : "nothing measured" };
    default: return { text: "" };
  }
}

export default function App() {
  const s = useApp();
  const [map, setMap] = useState(false);
  useEffect(() => { document.documentElement.dataset.theme = s.theme; }, [s.theme]);
  useEffect(() => { setMap(false); }, [s.route]);
  const health = useAsync(() => api.health(), []);
  const project = useAsync(s.projectId ? () => api.project(s.projectId as string) : null, [s.projectId, s.route]);
  // the figures in the header follow a run until it ends
  const running = project.data?.experiments.some((e) => e.status === "running" || e.status === "queued");
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(project.reload, 2500);
    return () => window.clearInterval(t);
  }, [running, project.reload]);
  // screens that load the model report its figures; without such a screen they are fetched here
  const known = s.facts?.id === s.modelId ? s.facts : null;
  useEffect(() => {
    if (!s.modelId || known) return;
    let live = true;
    api.model(s.modelId).then((m) => { if (live) s.setFacts(factsOf(m)); }, () => undefined);
    return () => { live = false; };
  }, [s.modelId, known]); // eslint-disable-line react-hooks/exhaustive-deps
  // forget ids that no longer exist (for example after the workspace was replaced)
  useEffect(() => {
    if (project.error && s.projectId) s.setProject(null);
    if (project.data && project.data.id === s.projectId) {
      if (s.modelId && !project.data.models.some((m) => m.id === s.modelId)) s.setModel(null);
      if (s.experimentId && !project.data.experiments.some((e) => e.id === s.experimentId)) s.setExperiment(null);
    }
  }, [project.data, project.error]); // eslint-disable-line react-hooks/exhaustive-deps
  // an experiment belongs to one model: opening another model leaves it behind
  useEffect(() => {
    const exp = project.data?.experiments.find((e) => e.id === s.experimentId);
    if (exp && s.modelId && exp.model_id !== s.modelId) s.setExperiment(null);
  }, [project.data, s.modelId]); // eslint-disable-line react-hooks/exhaustive-deps
  const has: Record<Exclude<Need, null>, boolean> = { project: !!s.projectId, model: !!s.modelId, experiment: !!s.experimentId };
  const here = screenOf(s.route), stage = stageOf(s.route);
  useEffect(() => { document.title = s.user ? `${here.label}, MotionProof` : "MotionProof"; }, [here, s.user]);
  const Screen = SCREEN[s.route];
  // The saved email only remembers who was here; the server decides whether the session is valid.
  const session = useAsync(s.user ? () => auth.me() : null, [s.user]);
  useEffect(() => {
    if (session.data && session.data.user.email !== s.user) s.login(session.data.user.email);
  }, [session.data, session.error]); // eslint-disable-line react-hooks/exhaustive-deps
  const signedIn = !!session.data;
  useEffect(() => (signedIn ? startLinks() : undefined), [signedIn]);
  const keys = useShortcuts(signedIn);
  // A server on this computer needs no sign-in: it answers as the owner of the workspace.
  const local = useAsync(() => auth.config(), []);
  useEffect(() => {
    if (local.data?.local && !s.user) auth.me().then((r) => s.login(r.user.email), () => undefined);
  }, [local.data, s.user]); // eslint-disable-line react-hooks/exhaustive-deps
  const noSignIn = !!local.data?.local;
  if (!s.user) return noSignIn || (!local.data && !local.error)
    ? <div className="page"><p className="muted" role="status">Opening your workspace…</p></div>
    : <PublicSite />;
  // a 401 signs out inside the API client; any other failure (backend down) is shown here
  if (!session.data) return (
    <div className="page"><p className="muted" role="status">
      {session.error ? <>{session.error} <button className="btn" onClick={session.reload}>Try again</button></> : "Checking your session…"}
    </p></div>);

  // the last screen used in a stage opens again with it
  const enter = (key: string) => { const g = STAGES.find((x) => x.key === key)!; s.go(s.last[key] ?? g.screens[0].route); };
  return (
    <div className="shell">
      <header className="bar">
        <button className="brand" onClick={() => s.go("projects")} aria-label="MotionProof, to the projects"><Mark />MotionProof</button>
        <nav className="stages" aria-label="Main navigation">
          {STAGES.map((g) => { const f = factOf(g.key, project.data, known, s.experimentId, s.modelId); return (
            <button key={g.key} className={`stage ${stage?.key === g.key ? "active" : ""}`} aria-current={stage?.key === g.key ? "true" : undefined} onClick={() => enter(g.key)}>
              <b>{g.label}</b><small className={f.bad ? "neg" : ""}>{f.text}</small></button>); })}
        </nav>
        <span className="spacer" />
        <div className="bar-tools">
          {health.error ? <Badge kind="bad" title={health.error}>server offline</Badge> : null}
          <button className="find" onClick={openPalette} title="Find a screen, a model or an experiment (Ctrl+K)" aria-label="Find Ctrl K: a screen, a model or an experiment"><Search aria-hidden="true" /><span>Find</span> <kbd>Ctrl K</kbd></button>
          <button className="btn ghost" onClick={s.toggleTheme} title={`Switch to ${s.theme === "light" ? "dark" : "light"} theme`} aria-label={`Switch to ${s.theme === "light" ? "dark" : "light"} theme`}>{s.theme === "light" ? <Moon /> : <Sun />}</button>
          <button className="btn ghost" onClick={() => s.go("settings")} title="Settings" aria-label="Settings" aria-current={s.route === "settings" ? "page" : undefined}><Settings /></button>
          {!noSignIn && <button className="btn ghost" onClick={() => { auth.logout().catch(() => undefined).finally(s.logout); }} aria-label={`Sign out ${s.user}`} title={`Sign out ${s.user}`}><LogOut /></button>}
          <button className="btn ghost menu-button" onClick={() => setMap(true)} aria-label="All screens" aria-expanded={map}><Menu /></button>
        </div>
      </header>
      <div className="screens">
        <span className="here">{here.label}</span>
        <nav className="screen-tabs" aria-label={stage ? `Screens of ${stage.label}` : "Screens"}>
          {stage && stage.key !== "projects" ? stage.screens.map((x) => (
            <button key={x.route} className={`screen-tab ${s.route === x.route ? "active" : ""}`} onClick={() => s.go(x.route)} data-needs={x.need && !has[x.need] ? x.need : undefined}
              title={x.need && !has[x.need] ? `Choose ${x.need === "experiment" ? "an" : "a"} ${x.need} first` : x.about} aria-current={s.route === x.route ? "page" : undefined}>{x.label}</button>))
            : <span className="screen-tab active">{here.label}</span>}
        </nav>
        <span className="spacer" />
        <StudySwitcher project={project.data} />
      </div>
      <main className="main">
        <ErrorBoundary name={s.route}><Suspense fallback={<div className="page"><Spinner label="Opening" /></div>}><Screen /></Suspense></ErrorBoundary>
      </main>
      {map && (
        <div className="sitemap" role="dialog" aria-modal="true" aria-label="All screens">
          <div className="sitemap-head"><span className="brand"><Mark />MotionProof</span><button className="btn ghost" onClick={() => setMap(false)} aria-label="Close"><X /></button></div>
          {STAGES.map((g) => (
            <section key={g.key}><h2>{g.label}<small>{factOf(g.key, project.data, known, s.experimentId, s.modelId).text}</small></h2>
              <ul>{g.screens.map((x) => <li key={x.route}><button aria-current={s.route === x.route ? "page" : undefined} onClick={() => { setMap(false); s.go(x.route); }}>{x.label}</button></li>)}</ul></section>))}
        </div>)}
      <CommandPalette />
      {keys.open && <Shortcuts onClose={keys.close} />}
      <div className="toasts" aria-live="polite">
        {s.toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`} role="status" onClick={() => s.dismiss(t.id)}>{t.text}</div>)}
      </div>
    </div>
  );
}
