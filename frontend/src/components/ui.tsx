import { Component, useEffect, useRef, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import type { Async } from "../hooks/useAsync";
import { Chooser } from "./Chooser";

/** The scrolling part of a pane. The keyboard reaches it when it scrolls and nothing in it takes the focus. */
function PaneScroll({ flush, children }: { flush?: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current!;
    if (el.scrollHeight > el.clientHeight + 1 && !el.querySelector("button, input, select, textarea, a[href], [tabindex]")) el.tabIndex = 0; else el.removeAttribute("tabindex");
  });
  return <div ref={ref} className={`pane-scroll ${flush ? "flush" : ""}`}>{children}</div>;
}

/** One screen: settings on grey at the sides, the title and the results on white between them.
 *  On a narrow window they follow one another: title, settings, results, details. */
export function Screen(props: { title: ReactNode; about?: ReactNode; actions?: ReactNode; bleed?: boolean; /** on a narrow window the main part comes before the settings */ viewFirst?: boolean; children: ReactNode;
  left?: ReactNode; leftWidth?: number; leftLabel?: string; leftFoot?: ReactNode; leftFlush?: boolean;
  right?: ReactNode; rightWidth?: number; rightLabel?: string; rightFoot?: ReactNode; rightFlush?: boolean }) {
  const pane = (side: "left" | "right", body: ReactNode, width: number, label: string, foot: ReactNode, flush?: boolean) => (
    <section className={`pane pane-${side}`} style={{ width }} aria-label={label}>
      <PaneScroll flush={flush}>{body}</PaneScroll>
      {foot && <div className="pane-foot">{foot}</div>}
    </section>);
  return (
    <div className="screen">
      <div className="screen-head">
        <div className="screen-title"><h1>{props.title}</h1>{props.about && <p>{props.about}</p>}</div>
        {props.actions && <div className="screen-actions">{props.actions}</div>}
      </div>
      {props.left && pane("left", props.left, props.leftWidth ?? 320, props.leftLabel ?? "Settings", props.leftFoot, props.leftFlush)}
      <div className={`screen-main ${props.bleed ? "bleed" : ""} ${props.viewFirst ? "first" : ""}`} tabIndex={0} role="group" aria-label="Content">{props.children}</div>
      {props.right && pane("right", props.right, props.rightWidth ?? 340, props.rightLabel ?? "Details", props.rightFoot, props.rightFlush)}
    </div>
  );
}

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

/** A labelled control. A unit in brackets at the end of the label steps back behind the name. */
export function Field(props: { label: string; hint?: string; wide?: boolean; children: ReactNode }) {
  const unit = /^(.*\S)\s+(\([^()]*\))$/.exec(props.label);
  return (
    <label className={`field ${props.wide ? "wide" : ""}`}>
      <span>{unit ? <>{cap(unit[1])} <small>{unit[2]}</small></> : cap(props.label)}</span>
      {props.children}
      {props.hint && <span className="hint">{cap(props.hint)}</span>}
    </label>
  );
}

/** Numeric input that reports only finite numbers. A number out of range is marked; an empty box is not, it only waits. */
export function Num(props: { value: number; onChange: (v: number) => void; step?: number; min?: number;
  max?: number; disabled?: boolean; ariaLabel?: string }) {
  const bad = (props.min !== undefined && props.value < props.min) || (props.max !== undefined && props.value > props.max);
  return (
    <input className={`input num ${bad ? "invalid" : ""}`} type="number" step={props.step ?? "any"}
      value={Number.isFinite(props.value) ? props.value : ""} disabled={props.disabled}
      aria-label={props.ariaLabel} aria-invalid={bad}
      onChange={(e) => props.onChange(e.target.value === "" ? NaN : Number(e.target.value))} />
  );
}

export function Badge(props: { kind?: "ok" | "warn" | "bad" | "info" | "plain" | "run"; children: ReactNode; title?: string }) {
  return <span className={`badge ${props.kind ?? "plain"}`} title={props.title}>{cap(props.children)}</span>;
}

const BASIS: Record<string, ReactNode> = {
  specified: <rect x="1.5" y="1.5" width="9" height="9" fill="currentColor" />,
  measured: <circle cx="6" cy="6" r="4.8" fill="currentColor" />,
  estimated: <><circle cx="6" cy="6" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.3" /><path d="M6 1.8a4.2 4.2 0 0 0 0 8.4z" fill="currentColor" /></>,
  assumed: <circle cx="6" cy="6" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.3" />,
};
/** Where a value comes from: a filled square is specified, a disc measured, half a disc estimated, a ring assumed. */
export const Basis = ({ value }: { value: string }) => (
  <span className="row center nowrap" style={{ gap: 6, display: "inline-flex" }}><svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" style={{ flex: "none" }}>{BASIS[value] ?? BASIS.assumed}</svg>{cap(value)}</span>
);

export function Alert(props: { kind: "ok" | "warn" | "bad" | "info"; children: ReactNode }) {
  const Icon = { ok: CheckCircle2, warn: AlertTriangle, bad: XCircle, info: Info }[props.kind];
  return <div className={`alert ${props.kind}`} role={props.kind === "bad" ? "alert" : "status"}><Icon aria-hidden="true" /><div>{props.children}</div></div>;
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
  <span className="row center" style={{ gap: 9 }} role="status"><span className="spinner" />{label && <span className="muted">{label}</span>}</span>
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

export function Modal(props: { title: string; onClose: () => void; children: ReactNode; foot?: ReactNode; wide?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(props.onClose);
  close.current = props.onClose;
  // the keyboard goes into the dialog, stays there, and back to where it was
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const el = box.current!;
    const targets = () => [...el.querySelectorAll<HTMLElement>("button, input, select, textarea, a[href]")].filter((x) => !x.hasAttribute("disabled"));
    if (!el.contains(document.activeElement)) (targets().find((x) => x.getAttribute("aria-label") !== "Close") ?? el).focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); close.current(); }
      if (e.key !== "Tab") return;
      const all = targets(), first = all[0], last = all[all.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
    };
    el.addEventListener("keydown", key);
    return () => { el.removeEventListener("keydown", key); before?.focus?.(); };
  }, []);
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) props.onClose(); }}>
      <div ref={box} className={`panel modal ${props.wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={props.title} tabIndex={-1}>
        <div className="panel-head"><h2>{props.title}</h2><span className="spacer" />
          <button className="btn ghost small" onClick={props.onClose} aria-label="Close"><X /></button></div>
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
  v === null || v === undefined || !Number.isFinite(v) ? "–" : `${(100 * v).toFixed(digits)}\u202f%`;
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
  // a tiny length or angle reads better in the next smaller unit than with a power of ten
  const small = !noise && v !== 0 && Math.abs(v * k) < 1e-2 ? { mm: "µm", mrad: "µrad" }[u] : undefined;
  return small ? `${fmt(v * k * 1e3, 3)} ${small}` : `${noise ? "0" : fmt(v * k)}${u ? " " + u : ""}`;
}
/** A limit on a metric, entered in the unit the metric is shown in; the value passed around stays SI. */
export function MetricNum(props: { metric: string; value: number; onChange: (v: number) => void; ariaLabel?: string }) {
  const [k] = metricUnit(props.metric);
  return <Num ariaLabel={props.ariaLabel} value={Number.isFinite(props.value) ? Number((props.value * k).toPrecision(10)) : NaN} onChange={(v) => props.onChange(v / k)} />;
}
const LABEL_PREFIX: [RegExp, string][] = [[/_mm$/, ""], [/^ee_/, "end-effector "], [/_ee$/, " at the end effector"], [/^frf_/, "FRF "], [/^travel_error/, "position_error"], [/^travel_(backlash|lost_motion|tracking_error|deflection)/, "$1"]];
/** Human-readable metric name: underscores to spaces, a few abbreviations spelled out. */
export const metricLabel = (key: string) => LABEL_PREFIX.reduce((k, [re, rep]) => k.replace(re, rep), key).replace(/_/g, " ");
