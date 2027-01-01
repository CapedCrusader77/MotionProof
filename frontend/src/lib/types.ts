// Typed mirrors of the MotionProof REST API payloads.

export type Dict<T = number> = Record<string, T>;

export interface Project {
  id: string; name: string; description: string; demo: number; created: string;
  models?: number | ModelRow[]; experiments?: number | ExperimentRow[];
}
export interface ProjectDetail extends Omit<Project, "models" | "experiments"> {
  models: ModelRow[]; experiments: ExperimentRow[];
}
export interface ModelRow {
  id: string; project_id: string; name: string; kind: string; synthetic: number; created: string; note: string;
}
export interface Component {
  id: string; name: string; body: string; group: string; mesh: string | null;
  mesh_units: string; valid?: boolean; volume_mm3?: number | null; area_mm2?: number;
  mass_kg?: number | null; density_kg_m3?: number | null; com_m?: number[]; com_mm?: number[];
  bbox?: number[][]; bbox_mm?: number[][]; note?: string; source?: string;
  inertia_com_kgm2?: number[][];
}
export type Distribution =
  | { type: "uniform"; low: number; high: number }
  | { type: "normal"; mean: number; std: number }
  | { type: "truncated_normal"; mean: number; std: number; low: number; high: number }
  | { type: "lognormal"; mu: number; sigma: number }
  | { type: "discrete"; values: number[]; probabilities?: number[] | null }
  | { type: "empirical"; samples: number[] };

export interface GeometryRef {
  kind: "cylinder" | "plane" | "axis" | "point" | "none";
  point?: number[] | null; direction?: number[] | null; radius?: number | null;
  length?: number | null; face_index?: number | null;
}
export interface Feature {
  id: string; component: string; type: string; nominal: Dict; unit: string;
  datum?: string | null; mates_with?: string | null; geometry: GeometryRef; source: string;
  status: "confirmed" | "suggested"; note?: string | null;
}
export interface Tolerance {
  id: string; component: string; feature?: string | null; parameter: string;
  characteristic: string; category: "dimensional" | "geometric" | "assembly" | "mechanical";
  nominal: number; upper: number; lower: number; unit: string; datum?: string | null;
  zone_group?: string | null; distribution: Distribution; correlation_group?: string | null;
  source: string; confidence: "specified" | "measured" | "estimated" | "assumed";
  verification: "unverified" | "measured" | "inspected";
  process?: { mean: number; std: number; sample_size?: number | null; basis: string } | null;
  note?: string | null;
}
export interface Correlation {
  parameters: [string, string]; coefficient: number; basis: "measured" | "assumed";
  note?: string | null;
}
export interface Motor {
  model?: string | null; continuous_torque: number; peak_torque: number; max_speed: number;
  torque_speed: [number, number][]; rotor_inertia: number; friction_torque: number;
  torque_constant?: number | null; winding_resistance?: number | null; supply_voltage?: number | null; thermal_resistance?: number | null; winding_inductance?: number | null;
  thermal_time_constant?: number | null; winding_housing_resistance?: number | null; winding_time_constant?: number | null; max_winding_temperature?: number | null;
  source: string; confidence: string;
}
export interface Gearbox {
  ratio: number; travel_per_rev?: number | null; thermal_expansion?: number | null; efficiency: number; backlash: number; stiffness: number;
  damping_ratio: number; source: string; confidence: string;
}
export interface Controller {
  kind?: "servo" | "stepper"; bandwidth: number; kp?: number | null; kd?: number | null;
  feedback?: "motor" | "output"; outer_bandwidth?: number | null; encoder_counts?: number | null;
  pole_pairs?: number; stepper_damping_ratio?: number; detent_torque?: number; microsteps?: number | null;
}
export interface Drive {
  motor: Motor; gearbox: Gearbox; controller: Controller;
  friction: number; damping: number;
  static_friction?: number | null; stribeck_velocity?: number; limits?: [number, number] | null; bearing_friction_arm?: number;
}
/** Carries a tolerance into a parameter of a joint's drive (reduced order). */
export interface Effect { tolerance: string; joint: string; target: string; mode: "add" | "set" | "scale"; gain: number }
export interface GearStage {
  id: string; joint: string; order: number; sun_teeth: number; planet_teeth: number;
  ring_teeth: number; planets: number; module: number; pressure_angle: number;
}
export interface Spec {
  schema: string; name: string; description: string; synthetic: boolean;
  source: { kind: string; generator?: string | null; file?: string | null };
  fidelity: string; features: Feature[]; datums: { id: string; feature: string; type: string }[];
  tolerances: Tolerance[]; correlations: Correlation[];
  fits: { id: string; shaft: string; bore: string; role: string; joint?: string | null }[];
  gear_stages: GearStage[]; drives: Dict<Drive>; held_joints: Dict;
  effects: Effect[];
  end_effector?: { body: string; offset: number[] } | null;
  simulation: { timestep: number; gravity: number[] }; assumptions: string[];
  radial_supports: { joint: string; bearing_span: number }[];
  geometry_effects: GeometryEffect[];
  joint_axes: { joint: string; seats: string[]; journals: string[] }[];
  mechanism?: Mechanism | null;
}
/** A tolerance that changes a cylindrical feature of an imported solid (Level B). */
export type GeometryParameter = "diameter" | "offset_x" | "offset_y" | "tilt_x" | "tilt_y";
export interface GeometryEffect { tolerance: string; feature: string; parameter: GeometryParameter }
export interface PartMaterial { density: number; fill?: number; source: string; confidence: string }
export interface MovingBody {
  id: string; parent?: string | null; components: string[]; joint: string; motion?: "revolute" | "prismatic";
  seats: string[]; journals: string[]; range?: [number, number] | null; reverse?: boolean;
}
export interface Mechanism { bodies: MovingBody[]; materials: Dict<PartMaterial> }
export interface MechanismRequest {
  bodies: (MovingBody & { pairs: string[] })[]; materials: Dict<PartMaterial>;
  tip: { body: string; point_mm: number[] } | null;
}
/** A shaft that sits in a bore of another part: a candidate joint. */
export interface ShaftBorePair {
  id: string; clearance_mm: number; engaged_mm: number; centre: number[]; direction: number[];
  shaft: PairSide; bore: PairSide;
}
export interface PairSide { component: string; name: string; diameter: number; length: number; geometry: GeometryRef }
export interface ModelDetail extends ModelRow {
  format?: string | null;
  fingerprint: string; geometry_fingerprint: string; spec: Spec; components: Component[];
  units: Dict<string>; import_warnings: string[]; joints: string[]; free_joints: string[]; has_dynamics: boolean;
  source_file?: string | null;
  dynamics?: { joints: { name: string; type: string; limited?: boolean; range: number[] }[] } | null;
}
export interface Check { area: string; status: "ok" | "warning" | "error" | "info"; message: string }
export interface Finding { tolerance: string | null; severity: string; message: string }
export interface Readiness {
  status: "ready" | "ready_with_warnings" | "blocked"; checks: Check[];
  tolerance_findings: Finding[]; fidelity: string;
}
export interface ToleranceReviewRow {
  id: string; design_value: number; lower_limit: number; upper_limit: number; mean: number;
  std: number; fraction_out_of_spec: number; curve: { x: number[]; density: number[] };
  capability: { cp: number; cpk: number; basis: string; warnings: string[] } | null;
}
export interface FitRange {
  fit: string; min_clearance: number; max_clearance: number; unit: string; class: string;
}
export interface ToleranceList {
  tolerances: Tolerance[]; correlations: Correlation[]; review: ToleranceReviewRow[];
  findings: Finding[]; fits: FitRange[];
}
export interface JointVariant {
  joint: string; ratio: number; backlash: number; efficiency: number; stiffness: number;
  friction: number; damping: number; torque_scale: number; radial_play: number;
  tilt_x: number; tilt_y: number; offset: number[]; zero_offset: number; slides?: boolean; lead_error?: number;
}
export interface FitResult {
  fit: string; shaft: number; bore: number; clearance: number; unit: string; state: string;
  violation: string | null;
}
export interface StageResult {
  stage: string; ratio: number; backlash_angle: number; min_mesh_backlash_mm: number;
  binding: boolean; te_amplitude_input: number;
}
export interface Variant {
  id?: string; values: Dict; joints: Dict<JointVariant>; fits: FitResult[];
  stages: StageResult[]; out_of_spec: string[];
  violations: { category: string; subject: string; message: string }[]; levels: Dict<string>;
  axes?: Dict<{ offset: number; tilt: number }>;
  running_gaps?: { fit: string; joint: string; clearance_mm: number; misalignment_mm: number; engaged_mm: number; gap_mm: number }[];
}
export interface FeatureNumbers { diameter_mm: number; offset_mm: number[]; tilt_rad: number[] }
/** The changed solids of one variant of a STEP import, measured (Level B). */
export interface AsMade {
  level: "B"; magnify: number; key: string; parts: string[]; step: boolean; note: string; not_applied: string[];
  features: { feature: string; component: string; applied: boolean; changed: boolean; reason: string | null;
    nominal_diameter_mm: number; requested: FeatureNumbers; measured: FeatureNumbers | null }[];
  changed_components: { component: string; name: string; volume_change_mm3: number; mass_change_kg: number | null; com_shift_mm: number }[];
  fits: { fit: string; shaft_mm: number; bore_mm: number; clearance_mm: number; engaged_mm: number; gap_mm?: number }[];
}
export interface VariantSet { method: string; seed: number; note: string; nominal: Variant; variants: Variant[] }
export interface Deviation {
  tolerance: string; component: string; feature: string | null; parameter: string; unit: string;
  nominal: number; actual: number; deviation: number; zone_fraction: number; in_spec: boolean;
}
export interface VariantDetail {
  variant: Variant; nominal: Variant; deviations: Deviation[]; levels_note: string;
  geometry: AsMade | {
    level: "A"; measured_dimensions_mm: Dict; mount_pattern_shift_mm: Dict;
    interfaces: Dict<Dict>; changed_components: { component: string; volume_change_mm3: number; com_shift_mm: number }[];
  } | null;
}
export interface Pose {
  bodies: Dict<{ pos: number[]; quat: number[] }>;
  joints?: { name: string; anchor: number[]; axis: number[]; range: number[] | null; driven: boolean; /** moves with others by a coupling of the file */ follows?: boolean; value?: number; type?: string }[];
}
export type Task =
  | { type: "point_to_point"; start: Dict; target: Dict; duration: number; settle?: number; payload_mass?: number }
  | { type: "reversal"; target: Dict; joint: string; excursion?: number; move_time?: number; settle?: number; payload_mass?: number }
  | { type: "static_hold"; pose: Dict; duration?: number; payload_mass?: number }
  | { type: "repeat_cycles"; a: Dict; b: Dict; cycles?: number; move_time?: number; settle?: number; payload_mass?: number }
  | { type: "workspace_sweep"; poses: Dict[]; move_time?: number; settle?: number; payload_mass?: number }
  | { type: "frequency_response"; pose: Dict; joint: string; amplitude?: number; frequencies?: number[]; cycles?: number; payload_mass?: number };
export type Trace = Dict<number[]>;
export interface SimResult {
  valid: boolean; metrics: Dict; message: string; trace: Trace; fidelity?: string;
  motion?: Motion;
  /** driven joints (revolute | prismatic) and the one the trace shows first */
  joints?: Dict<string>; focus?: string;
  measurements: { label: string; time: number; ee_error: number; angle_error: Dict }[];
  variant?: Variant;
}
/** What a task asks of one joint (SI), and the share of it that its motor has to give. */
export interface JointLoad {
  joint: string; slides: boolean; load_peak: number; load_rms: number; load_hold: number; speed_peak: number; acceleration_peak: number;
  power_peak: number; inertia_min: number; inertia_max: number;
  drive?: {
    torque_peak: number; torque_rms: number; speed_peak: number; torque_share: number | null; continuous_share: number; speed_share: number;
    inertia_ratio: number; ratio: number; ratio_range: [number | null, number | null] | null; ratio_best: number | null;
  };
}
export interface Constraint { name: string; metric: string; op: "<=" | ">="; limit: number }
export interface ExperimentConfig {
  name: string; task: Task;
  sampling: { method: string; samples: number; seed: number; replicates: number };
  operating: Dict<Distribution>; constraints: Constraint[]; fixed?: Dict;
}
export interface Proportion {
  n: number; passed: number; failed: number; pass_fraction: number | null;
  interval: [number, number] | null; interval_method: string; note?: string;
  metric?: string; op?: string; limit?: number; min_margin?: number | null; mean_margin?: number | null;
}
export interface Summary {
  scenarios: { total: number; completed: number; valid: number; invalid: number; passed: number; failed: number; out_of_spec: number };
  all_constraints: Proportion; constraints: Dict<Proportion>; failure_categories: Dict;
  metrics: Dict<{ mean: number; std: number; min: number; p05: number; p50: number; p95: number; max: number }>;
  method: { sampling: string; independent_draws: boolean; replicates: number; notes: string[] };
  conditions: string[];
}
export interface ExperimentRow {
  id: string; project_id: string; model_id: string; name: string; status: string; created: string; note: string;
  summary: { scenarios: Summary["scenarios"]; all_constraints: Proportion; failure_categories: Dict } | null;
}
/** One motor that repeats a task; `missing` says which data its model lacks. */
export type Heat = { missing: string } | {
  missing?: undefined; loss: number; cycle: number; settled_peak: number | null; runs_away: boolean; limit: number | null; within_limit: boolean | null; two_bodies: boolean;
  time_to_limit?: number; pause_needed?: number | null; curve: { t: number[]; winding: number[]; housing?: number[] };
};
export interface PromiseList {
  share: number; assemblies: number; needed: number;
  promises: { name: string; metric: string; op: "<=" | ">="; limit: number; promise: number | null; holds: boolean }[];
}
/** One edit of a model: restoring `number` undoes it and all after it. */
export interface ModelEdit { number: number; at: string; changes: SetupChange[]; more: number; restorable: boolean }
export interface Weighted { pass_fraction: number | null; interval: [number, number] | null; effective: number }
/** The pass rates with closer tolerances, from weighted stored assemblies. */
export interface Tighter extends Weighted {
  scales: Dict; scenarios: number; without: Weighted; notes: string[];
  requirements: (Constraint & { before: Weighted; after: Weighted; quantile: number; value_before: number | null; value_after: number | null })[];
}
export interface TighterRank { factor: number; without: number; scenarios: number; tolerances: { tolerance: string; component: string; unit: string; width: number; gain: number; interval: [number, number]; pass_fraction: number; /** also when it is counted how many were tried */ sure: boolean }[] }
export interface BatchForecast {
  size: number; of: number; passed: number; expected_failures: number; failures: [number, number]; all_good: number;
  distribution: { failures: number[]; step: number; probability: number[] }; good?: number; to_build?: number | null;
}
export interface ExperimentDetail extends ExperimentRow {
  manifest: {
    id: string; name: string; created: string; config: ExperimentConfig; versions: Dict<string>;
    model: { name: string; synthetic: boolean; fingerprint: string; fidelity: string };
    design: { names: string[]; scenarios: number; independent: boolean; notes: string[] };
  };
  analyses: string[];
}
export interface Job {
  id: string; kind: string; subject: string; status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress: Dict<number | string | null>; error: string | null; elapsed?: number;
}
export interface Progress { status: string; job: Job | null; done: number; total: number; progress: Dict<number | string> }
export interface Failure { category: string; severity: string; constraint: string; name: string; value?: number; limit?: number }
export interface Scenario {
  id: string; index: number; replicate: number; valid: boolean; passed: boolean; message: string;
  values: Dict; operating: Dict; metrics: Dict; failures: Failure[]; out_of_spec: string[];
  constraints: Dict<{ value: number; passed: boolean; margin: number }>;
  trace?: Trace; trace_joints?: Dict<string>; trace_focus?: string; variant?: Variant; motion?: Motion;
}
/** Where every body is along a run: of the nominal machine on the command, and of the assembly. */
export interface Motion { t: number[]; nominal: MotionTrack; actual: MotionTrack }
export interface MotionTrack { bodies: Dict<{ pos: number[][]; quat: number[][] }>; tool: number[][] }
export interface Replay {
  scenario: string; reproduced: boolean; differences: Dict<unknown>; model_fingerprint_matches: boolean;
  stored: Scenario; replayed: Scenario; deviations: Deviation[];
}
export interface PopulationColumns {
  ids: string[]; valid: boolean[]; passed: boolean[]; assembles: boolean[]; categories: string[][]; constraints: Constraint[];
  metrics: Dict<(number | null)[]>; values?: Dict<(number | null)[]>; independent: boolean; sampling: string; total: number;
}
interface Share { passed: number; n: number; pass_fraction: number | null; interval: [number, number] | null }
/** A pass rate before and after, and how sure the change is; the counts only when both have the same assemblies. */
export interface VersusPart { before: Share; after: Share; difference: number | null; interval: [number, number] | null; now_pass?: number; now_fail?: number; p_value?: number }
export interface SetupChange { kind: string; name: string; field: string; before: unknown; after: unknown }
interface VersusSide { id: string; name: string; created: string; scenarios: number; model: string; seed: number }
export interface Versus {
  before: VersusSide; after: VersusSide; paired: boolean; pairs: number; confidence: number; all: VersusPart; requirements: (Constraint & VersusPart)[];
  metrics: Dict<{ median: number; p05: number; p95: number }[]>; changes: SetupChange[]; notes: string[]; method: string;
}
export interface TableRow { line: number; id: string; status: "new" | "changed" | "same"; changes: { field: string; before: unknown; after: unknown }[]; notes: string[] }
/** What reading a table of tolerances back would do. */
export interface TablePlan { rows: TableRow[]; errors: { line: number; id: string; message: string }[]; ignored_columns: string[]; untouched: string[]; applied: boolean }
/** `uncertainty` is that of the gauge, expanded with a coverage factor of 2 */
export interface Gate { tolerance: string; low: number | null; high: number | null; uncertainty: number }
/** Two dimensions by which parts are sorted into classes and mated: alike, or large with small. */
export interface Match { tolerances: [string, string]; classes: number; opposed: boolean }
export interface MatchSuggestions {
  classes: number; without: number; judged_on: number; tried: number;
  matches: (Match & { fit: boolean; scenarios: number; passed: number; pass_fraction: number; interval: [number, number]; gain: number })[];
}
export interface GateResult {
  gates: (Gate & { accepted: number; unit: string; wrongly_accepted?: number; wrongly_refused?: number })[];
  matches: (Match & { edges: Dict<number[]> })[]; scenarios: number; of: number; passed: number; pass_fraction: number | null;
  interval: [number, number] | null; without: { scenarios: number; passed: number; pass_fraction: number; interval: [number, number] };
  confidence: number; notes: string[]; method: string;
}
export interface GateSuggestions {
  accept: number; without: number; judged_on: number; method: string; confidence: number;
  gates: (Omit<Gate, "uncertainty"> & { unit: string; accepted: number; scenarios: number; passed: number; pass_fraction: number; interval: [number, number]; gain: number })[];
}
export interface GateCheck { status: string; gates: Gate[]; matches?: Match[]; scenarios: number; passed: number; invalid: number; pass_fraction: number | null; interval: [number, number] | null; seed: number; notes: string[]; method: string }
/** What the error of a task is made of: the results without each mechanism, and with each alone. */
export interface BudgetRow { key: string; title: string; cure: string; joints: Dict<{ name: string; value: number; unit: string }[]>; without: Dict | null; alone: Dict | null; range: BudgetRange }
/** The smallest and the greatest result over all paces of the move. */
export interface BudgetRange { without: Dict<[number, number]> | null; alone: Dict<[number, number]> | null }
export interface Budget {
  status: string; metrics?: Dict; ideal?: Dict | null; range?: { metrics: Dict<[number, number]> | null; ideal: Dict<[number, number]> | null }; /** how many paces */ runs?: number;
  mechanisms?: BudgetRow[]; joints?: { joint: string; without: Dict | null; alone: Dict | null; range: BudgetRange }[]; notes: string[]; note?: string; values?: Dict; task?: Task;
}
/** How many assemblies of an experiment would pass without each mechanism. */
export interface PopulationBudget {
  status: string; scenarios: number; passed: number; pass_fraction: number | null; interval: [number, number] | null; note: string;
  mechanisms: { key: string; title: string; cure: string; scenarios: number; passed: number; pass_fraction: number | null; interval: [number, number] | null; fixed: number; broken: number; p_value: number; invalid: number }[];
}
export interface Hist { x: number[]; count: number[]; width?: number }
export interface RankRow { parameter: string; rho: number; interval: [number, number]; p_value: number; direction: string; note?: string }
export interface Sensitivity {
  metric: string; scenarios: number;
  rank_correlation: { method: string; caveat: string; rows: RankRow[] };
  symmetric?: { method: string; note: string; rows: { parameter: string; rho_size: number; interval: [number, number]; rho: number }[] };
  regression: { method: string; r_squared: number | null; note: string; coefficients: { parameter: string; src: number; src_squared: number }[] };
  interactions: { pairs: { parameters: string[]; coefficient: number }[]; r_squared_linear?: number; r_squared_with_pairs?: number; method?: string; note?: string };
}
export interface Analysis {
  summary: Summary; histograms: Dict<Hist>; metrics: string[]; variables: string[];
  sensitivity?: Sensitivity; scatter?: Dict<{ x: number[]; y: number[]; passed: boolean[] }>;
}
export interface AnalysisFile<T> { available: boolean; job: Job | null; result?: T }
export interface WorstCase {
  status: string; metric: string; direction: string; algorithm: string; seed: number; evaluations: number;
  proposed_value: number; confirmed_value: number; confirmation_matches: boolean; nominal_value: number;
  is_failure: boolean; configuration: Dict; nominal: Dict; bounds: Dict<[number, number]>;
  confirmation: Scenario; history: { evaluation: number; value: number | null; best: number | null }[]; note: string;
}
export interface Minimised {
  status: string; failure_categories: string[]; returned_to_nominal: string[]; confirmed: boolean;
  essential_parameters: Dict<{ value: number; nominal: number }>;
}
export interface Candidate {
  id: string; scales: Dict; cost: number; valid: number; objective: number; mean: number;
  pass_fraction: number; pass_interval: [number, number]; pareto: boolean;
}
export interface Allocation {
  status: string; method: string; cost_label: string; objective: string; target_pass_fraction: number;
  tolerances: string[]; candidates: Candidate[]; recommended: string | null; note: string | null;
  verification: { valid: number; pass_fraction: number; pass_interval: [number, number]; objective: number; meets_target: boolean; seed: number } | null;
}
export interface Comparison {
  samples: number; seed: number; method: string; metrics: string[];
  variants: Dict<{ scales: Dict; valid: number; passed: number; pass_fraction: number | null; pass_interval: [number, number] | null;
    metrics: Dict<{ mean: number; p95: number; max: number }>; constraint_pass_fraction: Dict }>;
}
export interface Sobol {
  method: string; metric: string; base_samples: number; evaluations: number;
  indices: { parameter: string; first_order: number; total_order: number; first_order_interval: [number, number]; total_order_interval: [number, number]; interaction_share: number }[];
}
export interface Oat {
  metric: string; method: string;
  rows: { parameter: string; low: number; high: number; response_low: number; response_high: number; response_nominal: number; swing: number; max_change: number; direction: string }[];
}
export interface CsvPreview { file: string; columns: string[]; rows: string[][]; row_count: number }
export interface Series { name: string; samples: number; time: number[]; signals: Dict<{ measured: number[]; predicted: number[]; residual: number[] }> }
export interface CalibrationResult {
  parameters: { joint: string; name: string; estimate: number; std_error: number | null; lower: number; upper: number; at_bound: boolean }[];
  correlation: number[][] | null; condition_number: number; warnings: string[]; assessment: string; statement: string;
  solver: { method: string; evaluations: number };
  calibration: Series & { errors: Dict<{ rmse: number; mae: number; max_abs: number; samples: number }> };
  holdout: Series & { errors: Dict<{ rmse: number; mae: number; max_abs: number; samples: number }>; split: string; rmse_ratio: Dict };
}
export interface Health {
  status: string; versions: Dict<string>; workspace: string; active_jobs: number;
  ai: { available: boolean; reason?: string; model?: string; provider?: string; cloud?: boolean;
        host?: string; daily_limit?: number; used_today?: number };
}
export interface Report {
  synthetic_notice: string | null; assumptions: string[]; limitations: string[]; versions: Dict<string>;
  failure_count: number; reproduce: string; summary: Summary;
}

export interface ProcurementRow {
  parts: Record<string, string>; cost: number;
  verdict: "QUALIFIES" | "FAILS" | "UNDECIDED" | "OVER BUDGET"; note?: string;
  scenarios?: number; passed?: number; invalid?: number; pass_rate?: number; interval?: [number, number];
  constraint_pass_rate?: Record<string, number>;
  metric?: { name: string; mean: number; p95: number; max: number };
}
export interface Procurement {
  name: string; status: "completed" | "cancelled"; decision: string;
  recommended: Record<string, string> | null;
  target: { constraint: string; min_pass: number; confidence: number };
  budget: number | null; currency: string; costs_are_synthetic: boolean;
  options: ProcurementRow[];
  slot_effects: Record<string, { mean_pass_rate: Record<string, number | null>; compared_over: number; spread: number }>;
  reproduce: { motionproof: string; seed: number; scenarios: number; model: string; model_sha256: string };
  method: string;
  config?: { samples: number; seed: number; slots: Record<string, { name: string; cost: number; scales: Record<string, number>;
    distributions: Record<string, { type: string; low?: number; high?: number }>; measurements?: string | null; drives?: Record<string, Record<string, unknown>> }[]> };
}
