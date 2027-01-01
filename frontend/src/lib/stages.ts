// The order of the work: every screen belongs to one stage.
import type { Route } from "../stores/app";

export type Need = "project" | "model" | "experiment" | null;
export interface ScreenDef { route: Route; label: string; need: Need; about: string }
export interface Stage { key: string; label: string; screens: ScreenDef[] }

const s = (route: Route, label: string, need: Need, about: string): ScreenDef => ({ route, label, need, about });

export const STAGES: Stage[] = [
  { key: "projects", label: "Projects", screens: [s("projects", "Projects", null, "models, experiments and results")] },
  { key: "model", label: "Model", screens: [
    s("workbench", "Assembly", "model", "parts, joints and readiness in 3D"),
    s("mechanics", "Mechanical model", "model", "drives, loads and a run of the nominal design"),
    s("budget", "Error budget", "model", "which physics makes the error"),
    s("features", "Features and datums", "model", "shafts, bores and planes tolerances refer to"),
    s("import", "CAD import", "project", "STEP, STL, OBJ, URDF, MJCF")] },
  { key: "tolerances", label: "Tolerances", screens: [
    s("tolerances", "Tolerances", "model", "limits, distributions, fits"),
    s("virtual", "Virtual assemblies", "model", "single assemblies as they would be made"),
    s("process", "Process batches", "model", "batch, setup and tool variation"),
    s("asbuilt", "As-built inspection", "model", "scans against the CAD model")] },
  { key: "experiment", label: "Experiment", screens: [
    s("builder", "Experiment builder", "model", "task, sampling and requirements"),
    s("monitor", "Live monitor", "project", "progress of a run"),
    s("adaptive", "Adaptive experiment", "model", "simulations near the pass/fail boundary"),
    s("workspace", "Workspace map", "model", "error at every pose"),
    s("degradation", "Wear projection", "model", "error over load cycles"),
    s("fidelity", "Model fidelity", "model", "quasi-static against dynamic")] },
  { key: "results", label: "Results", screens: [
    s("robustness", "Robustness", "experiment", "how many assemblies pass"),
    s("sensitivity", "Sensitivity", "experiment", "which dimensions drive the error"),
    s("explore", "Explore", "experiment", "any two dimensions or results against each other"),
    s("investigate", "Failure investigation", "experiment", "why one assembly fails"),
    s("worstcase", "Worst case", "experiment", "the worst combination found"),
    s("versus", "Before and after", "experiment", "one experiment against another"),
    s("reports", "Reports", "project", "PDF, Markdown, JSON, CSV")] },
  { key: "improve", label: "Improve", screens: [
    s("tighter", "Closer tolerances", "experiment", "which zone is worth closing"),
    s("gates", "Inspection gates", "experiment", "sort or match the parts that decide"),
    s("optimisation", "Tolerance optimisation", "experiment", "cost against pass rate"),
    s("parts", "Parts choice", "experiment", "cheapest parts that still pass"),
    s("comparison", "Design comparison", "experiment", "two specifications on the same draws"),
    s("challenge", "Engineering challenge", "model", "least-cost tolerances with proof")] },
  { key: "evidence", label: "Evidence", screens: [
    s("trust", "Model trust", "model", "where every value comes from"),
    s("calibration", "Calibration", "model", "fit to recordings of a real joint"),
    s("hardware", "Hardware testing", "model", "runs on a rig"),
    s("benchmarks", "Benchmarks", null, "reference problems"),
    s("external", "External validation", null, "public data of other robots")] },
];
export const SCREENS: ScreenDef[] = [...STAGES.flatMap((g) => g.screens), s("settings", "Settings", null, "account and system")];
export const screenOf = (route: Route): ScreenDef => SCREENS.find((x) => x.route === route) ?? SCREENS[0];
export const stageOf = (route: Route): Stage | undefined => STAGES.find((g) => g.screens.some((x) => x.route === route));
