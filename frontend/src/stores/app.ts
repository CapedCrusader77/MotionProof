import { create } from "zustand";
import { stageOf } from "../lib/stages";
import type { ModelDetail } from "../lib/types";

export type Route =
  | "projects" | "import" | "workbench" | "features" | "virtual" | "tolerances" | "mechanics"
  | "builder" | "monitor" | "robustness" | "sensitivity" | "worstcase" | "optimisation"
  | "comparison" | "calibration" | "reports" | "settings" | "asbuilt" | "process" | "hardware"
  | "adaptive" | "workspace" | "degradation" | "fidelity" | "investigate" | "challenge"
  | "trust" | "benchmarks" | "external" | "parts" | "gates" | "budget" | "versus" | "tighter" | "explore";

/** The figures of the open model that the header shows. */
export interface Facts { id: string; parts: number; drives: number; tolerances: number; measured: number }
export const factsOf = (m: ModelDetail): Facts => ({
  id: m.id, parts: m.components.length, drives: Object.keys(m.spec.drives).length, tolerances: m.spec.tolerances.length,
  measured: m.spec.tolerances.filter((t) => t.confidence === "measured" || t.verification !== "unverified").length,
});

export interface Toast { id: number; kind: "ok" | "error" | "info"; text: string }

interface AppState {
  route: Route;
  projectId: string | null;
  modelId: string | null;
  experimentId: string | null;
  /** the assembly looked at last, so that the next screen opens on it */
  scenarioId: string | null;
  /** the experiment whose set-up the builder starts with */
  template: string | null;
  theme: "light" | "dark";
  /** the theme follows the computer until one is chosen */
  themeChosen: boolean;
  facts: Facts | null;
  /** the screen last used in each stage */
  last: Record<string, Route>;
  toasts: Toast[];
  user: string | null;
  login: (email: string) => void;
  logout: () => void;
  go: (route: Route) => void;
  /** the same without a new address */
  show: (route: Route) => void;
  setProject: (id: string | null) => void;
  setModel: (id: string | null) => void;
  setExperiment: (id: string | null) => void;
  setScenario: (id: string | null) => void;
  setTemplate: (id: string | null) => void;
  setFacts: (f: Facts) => void;
  setTheme: (t: "light" | "dark" | "system") => void;
  toggleTheme: () => void;
  notify: (kind: Toast["kind"], text: string) => void;
  dismiss: (id: number) => void;
}

const KEY = "motionproof.ui";
type Saved = Pick<AppState, "projectId" | "modelId" | "experimentId" | "last" | "user"> & { theme?: "light" | "dark" };

function load(): Partial<Saved> {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Saved>;
  } catch {
    return {};
  }
}
function save(s: AppState) {
  const data: Saved = {
    projectId: s.projectId, modelId: s.modelId, experimentId: s.experimentId, last: s.last, user: s.user,
    ...(s.themeChosen ? { theme: s.theme } : {}),
  };
  try {
    localStorage.setItem(KEY, JSON.stringify(data));
  } catch { /* storage unavailable: preferences are simply not remembered */ }
}

const ROUTES: Route[] = ["projects", "import", "workbench", "features", "virtual", "tolerances",
  "mechanics", "builder", "monitor", "robustness", "sensitivity", "worstcase", "optimisation",
  "comparison", "calibration", "reports", "settings", "asbuilt", "process", "hardware", "adaptive",
  "workspace", "degradation", "fidelity", "investigate", "challenge", "trust", "benchmarks", "external", "parts",
  "gates", "budget", "versus", "tighter", "explore"];
/** The screen an address names; what follows a question mark says what is open there (lib/links). */
export const routeOf = (hash: string): Route => {
  const h = hash.replace("#/", "").split("?")[0] as Route;
  return ROUTES.includes(h) ? h : "projects";
};
const fromHash = (): Route => routeOf(window.location.hash);

let toastId = 1;
const saved = load();
const night = window.matchMedia("(prefers-color-scheme: dark)");
const system = (): "light" | "dark" => (night.matches ? "dark" : "light");
/** Keeps the screen last used in each stage. */
const visited = (last: Record<string, Route>, route: Route): Record<string, Route> => { const g = stageOf(route); return g ? { ...last, [g.key]: route } : last; };

export const useApp = create<AppState>((set, get) => ({
  route: fromHash(),
  projectId: saved.projectId ?? null,
  modelId: saved.modelId ?? null,
  experimentId: saved.experimentId ?? null,
  scenarioId: null,
  template: null,
  theme: saved.theme ?? system(),
  themeChosen: saved.theme !== undefined,
  facts: null,
  last: visited(saved.last ?? {}, fromHash()),
  toasts: [],
  user: saved.user ?? null,
  login: (user) => { set({ user }); save(get()); },
  logout: () => { set({ user: null }); save(get()); },
  go: (route) => {
    if (route !== routeOf(window.location.hash)) window.location.hash = `#/${route}`;
    get().show(route);
  },
  show: (route) => { set({ route, last: visited(get().last, route) }); save(get()); },
  setProject: (projectId) => {
    if (projectId !== get().projectId) set({ projectId, modelId: null, experimentId: null });
    save(get());
  },
  setModel: (modelId) => { set({ modelId }); save(get()); },
  setExperiment: (experimentId) => { if (experimentId !== get().experimentId) set({ experimentId, scenarioId: null }); save(get()); },
  setScenario: (scenarioId) => set({ scenarioId }),
  setTemplate: (template) => set({ template }),
  setFacts: (facts) => set({ facts }),
  setTheme: (t) => { set({ theme: t === "system" ? system() : t, themeChosen: t !== "system" }); save(get()); },
  toggleTheme: () => get().setTheme(get().theme === "light" ? "dark" : "light"),
  notify: (kind, text) => {
    const id = toastId++;
    set({ toasts: [...get().toasts, { id, kind, text }] });
    window.setTimeout(() => get().dismiss(id), kind === "error" ? 9000 : 4000);
  },
  dismiss: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
}));

window.addEventListener("hashchange", () => useApp.setState((s) => ({ route: fromHash(), last: visited(s.last, fromHash()) })));
night.addEventListener("change", () => { if (!useApp.getState().themeChosen) useApp.setState({ theme: system() }); });
