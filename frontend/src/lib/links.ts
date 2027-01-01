// The address says what is open: #/robustness?experiment=EXP_003&assembly=S000017. Such a link can be
// kept, sent to somebody with the same workspace, or opened in a second tab, and the back button
// returns to the experiment that was open before, not only to the screen.
import { api } from "./api";
import { useApp, routeOf, type Route } from "../stores/app";

/** Screens that are about the installation, not about a study. */
const APART: Route[] = ["benchmarks", "external", "settings"];
/** Screens that show one assembly. */
const SINGLE: Route[] = ["robustness", "investigate", "budget"];
const first = window.location.hash;

export function addressOf(s: Pick<ReturnType<typeof useApp.getState>, "route" | "projectId" | "modelId" | "experimentId" | "scenarioId">): string {
  const p = new URLSearchParams();
  // an experiment belongs to one model, and a model to one project: the innermost names them all
  if (!APART.includes(s.route)) {
    if (s.experimentId) p.set("experiment", s.experimentId); else if (s.modelId) p.set("model", s.modelId); else if (s.projectId) p.set("project", s.projectId);
    if (s.experimentId && s.scenarioId && SINGLE.includes(s.route)) p.set("assembly", s.scenarioId);
  }
  const q = p.toString();
  return `#/${s.route}${q ? `?${q}` : ""}`;
}

let turn = 0;
/** Open what an address names. Without names in it, whatever is open stays open. An answer that comes
 *  after the next address, or after something else was opened by hand, is too late and dropped. */
async function follow(hash: string): Promise<void> {
  const mine = ++turn;
  const p = new URLSearchParams(hash.split("?")[1] ?? "");
  const experiment = p.get("experiment"), model = p.get("model"), project = p.get("project");
  const s = useApp.getState();
  s.show(routeOf(hash));
  const late = () => { const n = useApp.getState(); return mine !== turn || (!!n.experimentId && n.experimentId !== s.experimentId) || (!!n.modelId && n.modelId !== s.modelId); };
  try {
    if (experiment) {
      if (experiment !== s.experimentId) { const e = await api.experiment(experiment); if (late()) return; s.setProject(e.project_id); s.setModel(e.model_id); s.setExperiment(e.id); }
      if (SINGLE.includes(routeOf(hash))) s.setScenario(p.get("assembly"));
    } else if (model) {
      if (model !== s.modelId) { const m = await api.model(model); if (late()) return; s.setProject(m.project_id); s.setModel(m.id); }
      s.setExperiment(null);
    } else if (project) {
      if (project !== s.projectId) { await api.project(project); if (late()) return; s.setProject(project); }
      s.setModel(null); s.setExperiment(null);
    }
  } catch { if (!late()) s.notify("error", `This link names ${experiment ?? model ?? project}, which is not in this workspace.`); }
}

/** Keep the address and what is open together, until the returned function is called. */
export function startLinks(): () => void {
  let timer = 0, following = 0;
  const write = (replace: boolean) => {
    const now = window.location.hash, want = addressOf(useApp.getState());
    if (now === want) return;
    // a screen that was just opened gets its names; opening another experiment is a step of its own
    const same = routeOf(now) === useApp.getState().route, named = now.includes("?");
    window.history[replace || !same || !named ? "replaceState" : "pushState"](null, "", want);
  };
  const later = () => { window.clearTimeout(timer); timer = window.setTimeout(() => { if (!following) write(false); }, 0); };
  const read = (hash: string) => { following++; void follow(hash).finally(() => { following--; if (!following) write(true); }); };
  const back = () => read(window.location.hash);
  // whoever had to sign in first arrives at the address they came with
  const here = window.location.hash;
  read(routeOf(here) === "projects" && !here.includes("?") && first.includes("?") ? first : here);
  const stop = useApp.subscribe(later);
  window.addEventListener("popstate", back);
  return () => { stop(); window.clearTimeout(timer); window.removeEventListener("popstate", back); };
}

export async function copyLink(): Promise<void> {
  const s = useApp.getState();
  try { await navigator.clipboard.writeText(window.location.href); s.notify("ok", "Link copied. It opens for whoever uses this workspace."); }
  catch { s.notify("info", window.location.href); }
}
