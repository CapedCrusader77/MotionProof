// Centralised API client. Every screen reads real backend data through these functions.
import type * as T from "./types";
import { useApp } from "../stores/app";

const BASE = "/api/v1";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<R>(path: string, init?: RequestInit): Promise<R> {
  let res: Response;
  try {
    res = await fetch(BASE + path, init);
  } catch {
    throw new ApiError(0, "Cannot reach the MotionProof backend. Start it with `motionproof serve`.");
  }
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = (await res.json()) as { error?: string; detail?: unknown };
      if (body.error) message = body.error;
      else if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail))
        message = (body.detail as { loc: (string | number)[]; msg: string }[])
          .map((d) => `${d.loc.slice(1).join(".")}: ${d.msg}`).join("; ");
    } catch { /* keep the status text */ }
    // the session expired or was closed elsewhere: back to the sign-in page
    if (res.status === 401 && !path.startsWith("/auth/")) useApp.getState().logout();
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as R;
}

const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
export interface User { id: number; email: string; name: string; admin: boolean }
export const auth = {
  config: () => request<{ registration: "open" | "closed"; local: boolean }>("/auth/config"),
  createUser: (email: string, password: string, name: string) =>
    request<User>("/admin/users", json("POST", { email, password, name })),
  me: () => request<{ user: User }>("/auth/me"),
  login: (email: string, password: string) => request<{ user: User }>("/auth/login", json("POST", { email, password })),
  register: (email: string, password: string, name: string) =>
    request<{ user: User }>("/auth/register", json("POST", { email, password, name })),
  logout: () => request<{ ok: boolean }>("/auth/logout", { method: "POST" }),
  account: () => request<User & { sessions: number }>("/account"),
  rename: (name: string) => request<{ ok: boolean }>("/account/name", json("POST", { name })),
  endOtherSessions: () => request<{ ended: number }>("/account/sessions/end-others", { method: "POST" }),
  changePassword: (current: string, next: string) => request<{ ok: boolean }>("/account/password", json("POST", { current, new: next })),
  deleteAccount: (password: string) => request<{ ok: boolean }>("/account/delete", json("POST", { password })),
  users: () => request<(User & { created: number })[]>("/admin/users"),
  resetPassword: (id: number, next: string) => request<{ ok: boolean }>(`/admin/users/${id}/password`, json("POST", { new: next })),
  deleteUser: (id: number) => request<{ ok: boolean }>(`/admin/users/${id}`, { method: "DELETE" }),
};

const qs = (params: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  // server details (versions, workspace, jobs); needs a session. The public /health says only "ok".
  health: () => request<T.Health>("/system"),
  job: (id: string) => request<T.Job>(`/jobs/${id}`),
  cancelJob: (id: string) => request<T.Job>(`/jobs/${id}/cancel`, { method: "POST" }),

  projects: () => request<T.Project[]>("/projects"),
  project: (id: string) => request<T.ProjectDetail>(`/projects/${id}`),
  createProject: (name: string, description = "") => request<T.Project>("/projects", json("POST", { name, description })),
  editProject: (id: string, body: { name?: string; description?: string }) => request<T.Project>(`/projects/${id}`, json("PATCH", body)),
  /** The whole project as one file, and a new project of such a file. */
  saveProject: async (id: string) => {
    const res = await fetch(`${BASE}/projects/${id}/archive`);
    if (!res.ok) { const said = (await res.json().catch(() => null)) as { error?: string } | null; throw new ApiError(res.status, said?.error ?? `The project could not be saved (${res.status}).`); }
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: /filename="?([^";]+)/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? "project.motionproof.zip" });
    document.body.appendChild(a); a.click(); a.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
  importProject: (file: File) => { const form = new FormData(); form.set("file", file); return request<T.Project>("/projects/import", { method: "POST", body: form }); },
  deleteProject: (id: string) => request<{ deleted: string }>(`/projects/${id}${qs({ confirm: id })}`, { method: "DELETE" }),

  models: (projectId?: string) => request<T.ModelRow[]>(`/models${qs({ project_id: projectId })}`),
  model: (id: string) => request<T.ModelDetail>(`/models/${id}`),
  describeModel: (id: string, body: { name?: string; note?: string }) => request<T.ModelRow>(`/models/${id}`, json("PATCH", body)),
  deleteModel: (id: string) => request<{ deleted: string }>(`/models/${id}${qs({ confirm: id })}`, { method: "DELETE" }),
  history: (id: string) => request<T.ModelEdit[]>(`/models/${id}/history`),
  restoreModel: (id: string, n: number) => request<T.ModelDetail>(`/models/${id}/history/${n}/restore`, { method: "POST" }),
  createReference: (projectId: string) => request<T.ModelRow>("/models/reference", json("POST", { project_id: projectId })),
  /** ``files`` with their paths inside the chosen folder; ``main`` is the path of the model file. */
  importModel: (projectId: string, files: { path: string; file: File }[], main: string, meshUnits: string) => {
    const form = new FormData();
    form.set("project_id", projectId);
    form.set("main", main);
    if (meshUnits) form.set("mesh_units", meshUnits);
    for (const f of files) form.append("files", f.file, f.path);
    return request<T.ModelRow & { inventory: { warnings: string[]; components: T.Component[]; units: T.Dict<string>; format: string } }>(
      "/models/import", { method: "POST", body: form });
  },
  validateModel: (id: string) => request<T.Readiness>(`/models/${id}/validate`, { method: "POST" }),
  meshUrl: (modelId: string, componentId: string, stamp: string) =>
    `${BASE}/models/${modelId}/meshes/${encodeURIComponent(componentId)}?v=${stamp}`,
  pose: (id: string, pose: T.Dict, values?: T.Dict | null) =>
    request<T.Pose>(`/models/${id}/pose`, json("POST", { pose, values: values ?? null })),
  suggestions: (id: string) => request<T.Dict<{ diameter: number; radius: number; length: number; external: boolean;
    axis_start: number[]; axis_direction: number[]; suggested_type: string; faces: number[];
    segments?: { axis_start: number[]; length: number; faces: number[] }[] }[]>>(`/models/${id}/feature-suggestions`),
  /** The synthetic example assembly, as a file ready to import. */
  exampleFile: async (name: "hinge.step" | "slide.step" | "arm.urdf") => {
    const res = await fetch(`${BASE}/reference/${name}`);
    if (!res.ok) throw new ApiError(res.status, `The example file is not available (${res.status}).`);
    return new File([await res.blob()], name);
  },
  pairs: (id: string) => request<T.ShaftBorePair[]>(`/models/${id}/shaft-bore-pairs`),
  buildMechanism: (id: string, body: T.MechanismRequest) => request<T.ModelDetail>(`/models/${id}/mechanism`, json("POST", body)),
  /** Level B: change the imported solids to one variant's dimensions and measure them. */
  asMade: (modelId: string, values: T.Dict, magnify = 1, step = false) =>
    request<T.AsMade>("/assemblies/as-made", json("POST", { model_id: modelId, values, magnify, step })),
  asMadeUrl: (modelId: string, key: string, component: string, kind: "stl" | "step") =>
    `${BASE}/models/${modelId}/as-made/${key}/${encodeURIComponent(component)}.${kind}`,
  saveFeature: (id: string, f: T.Feature) => request<T.Feature[]>(`/models/${id}/features`, json("POST", f)),
  deleteFeature: (id: string, fid: string) => request<unknown>(`/models/${id}/features/${encodeURIComponent(fid)}`, { method: "DELETE" }),
  configureMechanics: (body: { model_id: string } & Record<string, unknown>) =>
    request<T.ModelDetail>("/mechanics/configure", json("POST", body)),

  /** The limits of a nominal size (mm) in an ISO 286 class such as g6 or H7. */
  isoClass: (size: number, code: string) => request<{ nominal: number; lower: number; upper: number; name: string; hole: boolean }>(`/tolerances/iso${qs({ size, code })}`),
  toleranceTableUrl: (modelId: string) => `${BASE}/tolerances/table${qs({ model_id: modelId })}`,
  toleranceTable: (modelId: string, text: string, apply: boolean) => request<T.TablePlan>(`/tolerances/table${qs({ model_id: modelId })}`, json("POST", { text, apply })),
  tolerances: (modelId: string) => request<T.ToleranceList>(`/tolerances${qs({ model_id: modelId })}`),
  createTolerance: (modelId: string, t: T.Tolerance) => request<T.ToleranceList>(`/tolerances${qs({ model_id: modelId })}`, json("POST", t)),
  /** The same tolerance on a drive parameter of several joints, with its effects: all of them or none. */
  createJointTolerances: (modelId: string, body: { joints: string[]; target: string; nominal: number; lower: number; upper: number; unit: string; distribution: string; source: string; confidence: string }) =>
    request<T.ToleranceList>(`/tolerances/joints${qs({ model_id: modelId })}`, json("POST", body)),
  updateTolerance: (modelId: string, t: T.Tolerance) =>
    request<T.ToleranceList>(`/tolerances/${encodeURIComponent(t.id)}${qs({ model_id: modelId })}`, json("PUT", t)),
  deleteTolerance: (modelId: string, id: string) =>
    request<T.ToleranceList>(`/tolerances/${encodeURIComponent(id)}${qs({ model_id: modelId })}`, { method: "DELETE" }),

  generateVariants: (modelId: string, method: string, samples: number, seed: number) =>
    request<T.VariantSet>("/assemblies/generate-variants", json("POST", { model_id: modelId, method, samples, seed })),
  variantDetail: (modelId: string, values: T.Dict) =>
    request<T.VariantDetail>("/assemblies/validate", json("POST", { model_id: modelId, values })),
  /** One task on one variant. ``drives`` runs other drive trains without saving them (what-if). */
  runTask: (modelId: string, task: T.Task, values: T.Dict = {}, drives?: Record<string, T.Drive>, motion = false) =>
    request<T.SimResult>("/tasks", json("POST", { model_id: modelId, task, values, ...(drives ? { drives } : {}), ...(motion ? { motion } : {}) })),

  /** A job whose result is the error budget itself. */
  budget: (modelId: string, task: T.Task, values: T.Dict = {}) => request<T.Job>("/tasks/budget", json("POST", { model_id: modelId, task, values })),
  taskLoads: (modelId: string, task: T.Task, drives?: Record<string, T.Drive>) =>
    request<{ joints: T.JointLoad[]; payload_mass: number; assumptions: string[] }>("/tasks/loads", json("POST", { model_id: modelId, task, ...(drives ? { drives } : {}) })),
  /** How warm the motors get when the task is repeated for hours. */
  heat: (modelId: string, task: T.Task, drives: Record<string, T.Drive>, use: { pause: number; hold: boolean; ambient: number; hours: number }) =>
    request<{ joints: Record<string, T.Heat> }>("/tasks/heat", json("POST", { model_id: modelId, task, drives, ...use })),
  suggestDrives: (modelId: string, joints: string[]) =>
    request<Record<string, T.Drive>>("/mechanics/suggest", json("POST", { model_id: modelId, joints })),

  experiments: (projectId?: string) => request<T.ExperimentRow[]>(`/experiments${qs({ project_id: projectId })}`),
  experiment: (id: string) => request<T.ExperimentDetail>(`/experiments/${id}`),
  createExperiment: (modelId: string, config: T.ExperimentConfig) =>
    request<T.ExperimentRow>("/experiments", json("POST", { model_id: modelId, config })),
  describeExperiment: (id: string, body: { name?: string; note?: string }) => request<T.ExperimentRow>(`/experiments/${id}`, json("PATCH", body)),
  deleteExperiment: (id: string) => request<{ deleted: string }>(`/experiments/${id}${qs({ confirm: id })}`, { method: "DELETE" }),
  /** The same experiment with more assemblies: a new one that starts with the results there are. */
  extendExperiment: (id: string, samples: number) => request<T.ExperimentRow>(`/experiments/${id}/extend`, json("POST", { samples })),
  tighter: (id: string, scales: T.Dict) => request<T.Tighter>(`/experiments/${id}/tighter`, json("POST", { scales })),
  rankTighter: (id: string, factor: number) => request<T.TighterRank>(`/experiments/${id}/tighter/rank${qs({ factor })}`),
  /** The same assemblies against other requirements, as a new experiment. */
  judge: (id: string, constraints: T.Constraint[], name: string) => request<T.ExperimentRow>(`/experiments/${id}/judge`, json("POST", { constraints, name })),
  promise: (id: string, share: number) => request<T.PromiseList>(`/experiments/${id}/promise${qs({ share })}`),
  /** What the simulated assemblies say about a batch that is to be built. */
  batch: (id: string, size: number, good?: number) => request<T.BatchForecast>(`/experiments/${id}/batch${qs({ size, good })}`),
  runExperiment: (id: string) => request<T.Job>(`/experiments/${id}/run`, { method: "POST" }),
  progress: (id: string) => request<T.Progress>(`/experiments/${id}/progress`),
  cancelExperiment: (id: string) => request<T.Job>(`/experiments/${id}/cancel`, { method: "POST" }),
  results: (id: string, status = "all", category?: string, limit = 200) =>
    request<{ total: number; results: T.Scenario[] }>(`/experiments/${id}/results${qs({ status, category, limit })}`),
  analysis: (id: string, metric?: string) => request<T.Analysis>(`/experiments/${id}/analysis${qs({ metric })}`),
  /** One stored assembly simulated again: its traces, its dimensions and, if asked, where every body is along the run. */
  replay: (id: string, scenario: string, motion = false) =>
    request<T.Replay>(`/experiments/${id}/replay`, json("POST", { scenario, motion })),
  /** Every assembly of an experiment as columns; `values` adds its dimensions. */
  versus: (id: string, before: string) => request<T.Versus>(`/experiments/${id}/versus/${before}`),
  population: (id: string, values = false, metrics: string[] = []) => request<T.PopulationColumns>(`/experiments/${id}/population?${new URLSearchParams([...metrics.map((m) => ["metric", m]), ...(values ? [["values", "true"]] : [])]).toString()}`),
  gates: (id: string, gates: T.Gate[], matches: T.Match[] = []) => request<T.GateResult>(`/experiments/${id}/gates`, json("POST", { gates, matches })),
  suggestMatches: (id: string, classes: number) => request<T.MatchSuggestions>(`/experiments/${id}/matches/suggest?classes=${classes}`),
  suggestGates: (id: string, accept: number) => request<T.GateSuggestions>(`/experiments/${id}/gates/suggest?accept=${accept}`),
  optimise: (id: string, body: Record<string, unknown>) => request<T.Job>(`/experiments/${id}/optimise`, json("POST", body)),
  analysisFile: <R,>(id: string, name: string) => request<T.AnalysisFile<R>>(`/experiments/${id}/analyses/${name}`),

  measurements: (projectId: string) => request<T.CsvPreview[]>(`/measurements${qs({ project_id: projectId })}`),
  importMeasurement: (projectId: string, file: File) => {
    const form = new FormData();
    form.set("project_id", projectId);
    form.set("file", file);
    return request<T.CsvPreview>("/measurements/import", { method: "POST", body: form });
  },
  calibrate: (body: Record<string, unknown>) => request<T.Job>("/calibration", json("POST", body)),
  calibration: (modelId: string) => request<T.AnalysisFile<T.CalibrationResult>>(`/calibration/${modelId}`),

  report: (id: string) => request<T.Report>(`/reports/${id}`),
  reportSheets: (id: string) => request<{ key: string; sheets: number }>(`/reports/${id}/sheets`),
  reportSheet: (id: string, key: string, n: number) => `${BASE}/reports/${id}/sheets/${key}/${n}`,
  reportUrl: (id: string, format: "json" | "markdown" | "csv" | "pdf") => `${BASE}/reports/${id}?format=${format}`,
  explain: (experimentId: string, question: string) =>
    request<{ available: boolean; reason?: string; answer?: string; model?: string; disclaimer?: string }>(
      "/ai/explain", json("POST", { experiment_id: experimentId, question })),
};

// ---- advanced subsystems -------------------------------------------------------------------
export type AnyJson = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

export interface Artifact {
  id: string; project_id: string; model_id: string | null; experiment_id: string | null;
  kind: string; name: string; status: string; created: string; summary: AnyJson | null;
}

export const adv = {
  artifacts: (kind?: string, projectId?: string, modelId?: string) =>
    request<Artifact[]>(`/artifacts${qs({ kind, project_id: projectId, model_id: modelId })}`),
  artifact: <R = AnyJson,>(id: string, part: string) => request<R>(`/artifacts/${id}/${part}`),
  importScan: (modelId: string, file: File, units: string, scanner: string, captureDate: string) => {
    const form = new FormData();
    form.set("model_id", modelId);
    if (units) form.set("units", units);
    if (scanner) form.set("scanner", scanner);
    if (captureDate) form.set("capture_date", captureDate);
    form.set("file", file);
    return request<AnyJson>("/scans/import", { method: "POST", body: form });
  },
  registerScan: (id: string, body: AnyJson) => request<T.Job>(`/scans/${id}/register`, json("POST", body)),
  analyseScan: (id: string, body: AnyJson) => request<T.Job>(`/scans/${id}/analyse`, json("POST", body)),
  scan: (id: string) => request<AnyJson>(`/scans/${id}`),
  decide: (scanId: string, mid: string, status: "approved" | "rejected") =>
    request<AnyJson>(`/scans/${scanId}/measurements/${encodeURIComponent(mid)}`, json("POST", { status })),
  asBuilt: (modelId: string) => request<AnyJson>(`/models/${modelId}/as-built`),
  trust: (modelId: string) => request<AnyJson>(`/models/${modelId}/trust`),
  batch: (body: AnyJson) => request<T.Job>("/manufacturing/batches", json("POST", body)),
  adaptive: (body: AnyJson) => request<T.Job>("/experiments/adaptive", json("POST", body)),
  workspace: (body: AnyJson) => request<T.Job>("/workspace/analyse", json("POST", body)),
  degradation: (body: AnyJson) => request<T.Job>("/degradation/experiments", json("POST", body)),
  fidelity: (body: AnyJson) => request<T.Job>("/fidelity/compare", json("POST", body)),
  rootcause: (experimentId: string, scenario: string) =>
    request<T.Job>("/rootcause", json("POST", { experiment_id: experimentId, scenario })),
  devices: () => request<AnyJson[]>("/hardware/devices"),
  hardware: (body: AnyJson) => request<T.Job>("/hardware/experiments", json("POST", body)),
  hardwareCsv: (id: string) => `${BASE}/hardware/experiments/${id}/measurements`,
  challenge: (modelId: string, config: AnyJson) =>
    request<T.Job & { challenge_id: string }>("/challenges", json("POST", { model_id: modelId, config })),
  benchmarks: () => request<AnyJson>("/benchmarks"),
  runBenchmarks: (ids?: string[]) => request<T.Job>("/benchmarks/run", json("POST", { ids: ids ?? null })),
};

// ---- external experimental validation
export const ext = {
  datasets: () => request<AnyJson[]>("/external/datasets"),
  protocols: () => request<AnyJson[]>("/external/protocols"),
  signals: (key: string) => request<AnyJson[]>(`/external/datasets/${key}/signals?limit=1`),
  importDataset: (key: string) => request<T.Job>(`/external/datasets/${key}/import`, { method: "POST" }),
  validate: (pid: string) => request<T.Job>(`/external/validate/${pid}`, { method: "POST" }),
  runs: () => request<AnyJson[]>("/external/runs"),
  run: (id: string) => request<AnyJson>(`/external/runs/${id}`),
};
