import { Component, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { Async } from "../hooks/useAsync";
import { Chooser } from "./Chooser";

export function Panel(props: { title?: ReactNode; actions?: ReactNode; foot?: ReactNode; flush?: boolean;
  children: ReactNode; className?: string; style?: React.CSSProperties }) {
  return (
    <section className={`panel ${props.className ?? ""}`} style={props.style}>
      {(props.title || props.actions) && (
        <header className="panel-head">
          <h2>{props.title}</h2>
          <span className="spacer" />
          {props.actions}
        </header>
      )}
      <div className={`panel-body ${props.flush ? "flush" : ""}`}>{props.children}</div>
      {props.foot && <footer className="panel-foot">{props.foot}</footer>}
    </section>
  );
}

/** Sentence case for text that may arrive lowercase (backend states, labels built from ids):
 *  capitalise the first letter of a string, leave anything else alone. "ok" becomes "OK". */
export function cap(v: ReactNode): ReactNode {
  if (typeof v !== "string" || !v) return v;
  if (v === "ok") return "OK";
  return v.charAt(0).toUpperCase() + v.slice(1);
}

export function Field(props: { label: string; hint?: string; wide?: boolean; children: ReactNode }) {
  return (
    <label className={`field ${props.wide ? "wide" : ""}`}>
      <span>{cap(props.label)}</span>
      {props.children}
      {props.hint && <span className="hint">{cap(props.hint)}</span>}
    </label>
  );
}

/** Numeric input that reports only finite numbers and marks invalid text. */
export function Num(props: { value: number; onChange: (v: number) => void; step?: number; min?: number;
  max?: number; disabled?: boolean; ariaLabel?: string }) {
  const bad = !Number.isFinite(props.value) || (props.min !== undefined && props.value < props.min)
    || (props.max !== undefined && props.value > props.max);
  return (
    <input className={`input num ${bad ? "invalid" : ""}`} type="number" step={props.step ?? "any"}
      value={Number.isFinite(props.value) ? props.value : ""} disabled={props.disabled}
      aria-label={props.ariaLabel} aria-invalid={bad}
      onChange={(e) => props.onChange(e.target.value === "" ? NaN : Number(e.target.value))} />
  );
}

export function Badge(props: { kind?: "ok" | "warn" | "bad" | "info" | "plain"; children: ReactNode; title?: string }) {
  return <span className={`badge ${props.kind ?? "plain"}`} title={props.title}>{cap(props.children)}</span>;
}

export function Alert(props: { kind: "ok" | "warn" | "bad" | "info"; children: ReactNode }) {
  const Icon = { ok: CheckCircle2, warn: AlertTriangle, bad: XCircle, info: Info }[props.kind];
  return <div className={`alert ${props.kind}`} role={props.kind === "bad" ? "alert" : "status"}><Icon /><div>{props.children}</div></div>;
}

export function Empty(props: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <b>{cap(props.title)}</b>
      {props.children && <div>{props.children}</div>}
      {props.action}
    </div>
  );
}

export const Spinner = ({ label }: { label?: string }) => (
  <span className="row center" style={{ gap: 7 }} role="status"><span className="spinner" />{label && <span className="muted">{label}</span>}</span>
);

/** Renders loading / error / empty states for an async resource, then the content. */
export function Load<T>(props: { state: Async<T>; children: (data: T) => ReactNode; label?: string }) {
  const { state } = props;
  if (state.error) {
    return (
      <Alert kind="bad">
        {state.error} <button className="btn small" onClick={state.reload} style={{ marginLeft: 8 }}>Retry</button>
      </Alert>
    );
  }
  if (state.data === null) return <div className="empty"><Spinner label={props.label ?? "Loading"} /></div>;
  return <>{props.children(state.data)}</>;
}

export function Tabs<K extends string>(props: { tabs: [K, string][]; value: K; onChange: (k: K) => void }) {
  return (
    <div className="tabs" role="tablist">
      {props.tabs.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={k === props.value} className={`tab ${k === props.value ? "active" : ""}`}
          onClick={() => props.onChange(k)}>{label}</button>
      ))}
    </div>
  );
}

export function Stat(props: { label: string; value: ReactNode; sub?: ReactNode; tone?: "pos" | "neg" }) {
  return (
    <div className="stat">
      <span className={`v ${props.tone ?? ""}`}>{cap(props.value)}</span>
      <span className="l">{cap(props.label)}</span>
      {props.sub && <span className="s">{cap(props.sub)}</span>}
    </div>
  );
}

export function Modal(props: { title: string; onClose: () => void; children: ReactNode; foot?: ReactNode }) {
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) props.onClose(); }}
      onKeyDown={(e) => { if (e.key === "Escape") props.onClose(); }}>
      <div className="panel modal" role="dialog" aria-modal="true" aria-label={props.title}>
        <header className="panel-head"><h2>{props.title}</h2><span className="spacer" />
          <button className="btn ghost small" onClick={props.onClose} aria-label="Close">Close</button></header>
        <div className="panel-body">{props.children}</div>
        {props.foot && <footer className="panel-foot row center" style={{ justifyContent: "flex-end" }}>{props.foot}</footer>}
      </div>
    </div>
  );
}

/** A screen that needs a selection shows a chooser of what exists, never a dead end. */
export function NeedSelection(props: { what: string; action?: ReactNode }) {
  const what = (["project", "model", "experiment"].includes(props.what) ? props.what : "model") as "project" | "model" | "experiment";
  return <Chooser what={what} />;
}

export class ErrorBoundary extends Component<{ children: ReactNode; name: string }, { error: string | null }> {
  state = { error: null as string | null };
  static getDerivedStateFromError(e: Error) { return { error: e.message }; }
  componentDidUpdate(prev: { name: string }) {
    if (prev.name !== this.props.name && this.state.error) this.setState({ error: null });
  }
  render() {
    if (this.state.error) {
      return <div className="page"><Alert kind="bad">This screen failed to render: {this.state.error}
        <button className="btn small" style={{ marginLeft: 8 }} onClick={() => this.setState({ error: null })}>Try again</button></Alert></div>;
    }
    return this.props.children;
  }
}

// ---- formatting ------------------------------------------------------------------------

export const fmt = (v: number | null | undefined, digits = 4): string => {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  if (v === 0) return "0";
  const a = Math.abs(v);
  return a >= 1e5 || a < 1e-4 ? v.toExponential(2) : Number(v.toPrecision(digits)).toString();
};
export const pct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined || !Number.isFinite(v) ? "–" : `${(100 * v).toFixed(digits)}%`;
export const signed = (v: number, digits = 4) => (v > 0 ? "+" : "") + fmt(v, digits);

const UNITS: Record<string, [number, string]> = {
  travel_error: [1e6, "µm"], travel_lost_motion: [1e6, "µm"], travel_backlash: [1e6, "µm"], travel_tracking_error: [1e6, "µm"],
  travel_deflection: [1e6, "µm"], travel_speed: [1e3, "mm/s"], travel_acceleration: [1, "m/s²"], travel_settling_speed: [1e3, "mm/s"],
  travel_impact_speed: [1e3, "mm/s"],
  axis_offset: [1e6, "µm"], axis_tilt: [1e3, "mrad"], min_running_gap: [1e6, "µm"],
  ee_error: [1e3, "mm"], ee_rotation_error: [1e3, "mrad"], direction_error_ee: [1e3, "mm"], repeatability: [1e3, "mm"], radial_play: [1e6, "µm"],
  angle_error: [1e3, "mrad"], lost_motion: [1e3, "mrad"], backlash: [1e3, "mrad"], tracking_error: [1e3, "mrad"],
  transmission_deflection: [1e3, "mrad"], torque_utilisation: [100, "%"], torque_rms: [100, "%"],
  motor_speed_ratio: [100, "%"], saturated_fraction: [100, "%"], min_mesh_backlash_mm: [1, "mm"],
  min_fit_clearance: [1e3, "µm"], max_fit_interference: [1e3, "µm"], output_velocity: [1, "rad/s"],
  output_acceleration: [1, "rad/s²"], task_duration: [1, "s"], settling_speed: [1e3, "mrad/s"],
  stepper_load_angle: [100, "%"], steps_lost: [1, "full steps"], end_stop_hits: [1, "hits"],
  end_stop_impact_speed: [1, "rad/s"], current_peak: [1, "A"], copper_loss: [1, "W"], winding_temperature: [1, "K"],
  bearing_radial_load: [1, "N"], frf_bandwidth: [1, "Hz"], frf_peak_frequency: [1, "Hz"], frf_gain_peak: [1, "×"], frf_phase: [180 / Math.PI, "°"], frf_distortion: [100, "%"],
};
/** Display scaling for a metric key: [multiplier, unit]. The API always carries SI values. */
export function metricUnit(key: string): [number, string] {
  for (const [prefix, u] of Object.entries(UNITS)) if (key.startsWith(prefix)) return u;
  return [1, ""];
}
export function metricFmt(key: string, v: number | null | undefined): string {
  const [k, u] = metricUnit(key);
  if (v === null || v === undefined) return "–";
  // below a tenth of a nanometre or a nanoradian there is only rounding, not a result
  const noise = ["mm", "µm", "mrad"].includes(u) && v !== 0 && Math.abs(v) < 1e-10;
  return `${noise ? "0" : fmt(v * k)}${u ? " " + u : ""}`;
}
/** A limit on a metric, entered in the unit the metric is shown in; the value passed around stays SI. */
export function MetricNum(props: { metric: string; value: number; onChange: (v: number) => void; ariaLabel?: string }) {
  const [k] = metricUnit(props.metric);
  return <Num ariaLabel={props.ariaLabel} value={Number.isFinite(props.value) ? Number((props.value * k).toPrecision(10)) : NaN} onChange={(v) => props.onChange(v / k)} />;
}
const LABEL_PREFIX: [RegExp, string][] = [[/_mm$/, ""], [/^ee_/, "end-effector "], [/_ee$/, " (end effector)"], [/^frf_/, "FRF "], [/^travel_error/, "position_error"], [/^travel_(backlash|lost_motion|tracking_error|deflection)/, "$1"]];
/** Human-readable metric name: underscores to spaces, a few abbreviations spelled out. */
export const metricLabel = (key: string) => LABEL_PREFIX.reduce((k, [re, rep]) => k.replace(re, rep), key).replace(/_/g, " ");
