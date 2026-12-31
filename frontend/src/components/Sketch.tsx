// What a result will look like, drawn as a pencil sketch before there is one. The shapes are made up
// and carry no numbers, so that nobody takes them for a result.
import type { ReactNode } from "react";

export type SketchKind = "split" | "search" | "cost" | "rates" | "map" | "wear" | "curves" | "boundary" | "batches" | "deviation" | "recording" | "bars";

const W = 440, H = 190, X = 26, Y = 158; // the corner of the axes
const seeded = (seed: number) => () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
const line = (f: (t: number) => number, from = 0, to = 1, n = 60) => Array.from({ length: n + 1 }, (_, i) => { const t = from + ((to - from) * i) / n; return `${i ? "L" : "M"}${(X + 8 + t * (W - X - 30)).toFixed(1)} ${(Y - f(t) * (Y - 24)).toFixed(1)}`; }).join("");
const at = (t: number, v: number) => ({ cx: X + 8 + t * (W - X - 30), cy: Y - v * (Y - 24) });
const Limit = ({ v }: { v: number }) => { const y = Y - v * (Y - 24); return <g><rect x={X} y={y - 8} width={W - X - 14} height={8} fill="url(#sk-hatch)" /><path d={`M${X} ${y}H${W - 14}`} className="sk-limit" /></g>; };
const Frame = () => <path d={`M${X} 14V${Y}H${W - 14}`} className="sk-axis" />;
const Row = ({ i, children }: { i: number; children: (y: number) => ReactNode }) => <g><rect x={X} y={26 + i * 32} width={62 + ((i * 37) % 40)} height={7} rx={1} className="sk-word" />{children(29.5 + i * 32)}</g>;

const DRAW: Record<SketchKind, () => ReactNode> = {
  split: () => <>{[0.92, 0.9, 0.86, 0.2].map((v, i) => <Row key={i} i={i}>{(y) => <><rect x={150} y={y - 8} width={v * 262} height={16} className={i === 3 ? "sk-good" : "sk-soft"} /><path d={`M${150 + v * 262 - 16} ${y}h32`} className="sk-line" /></>}</Row>)}<path d="M150 14V152" className="sk-axis" /></>,
  bars: () => <>{[0.9, 0.62, 0.4, 0.18].map((v, i) => <Row key={i} i={i}>{(y) => <rect x={150} y={y - 8} width={v * 262} height={16} className={i ? "sk-soft" : "sk-good"} />}</Row>)}<path d="M150 14V152" className="sk-axis" /></>,
  search: () => { const r = seeded(7); let best = 0.2; return <><Limit v={0.62} /><Frame />{Array.from({ length: 46 }, (_, i) => { const t = i / 45, v = 0.12 + (0.25 + 0.6 * t) * r(); best = Math.max(best, v); return <circle key={i} {...at(t, v)} r={3} className={v > 0.62 ? "sk-dot bad" : "sk-dot"} />; })}<path d={line((t) => 0.3 + 0.56 * (1 - Math.exp(-3.4 * t)))} className="sk-line" /></>; },
  cost: () => { const r = seeded(11); return <><Frame /><path d={`M${X} ${Y - 0.72 * (Y - 24)}H${W - 14}`} className="sk-line dash" />{Array.from({ length: 15 }, (_, i) => { const t = 0.05 + 0.9 * r(), v = Math.min(0.95, 0.25 + 0.72 * (1 - Math.exp(-3 * t)) * (0.62 + 0.38 * r())), p = at(t, v); return <g key={i}><path d={`M${p.cx} ${p.cy - 12}V${p.cy + 12}`} className="sk-whisker" /><circle {...p} r={4} className="sk-dot" /></g>; })}<circle {...at(0.42, 0.79)} r={9} className="sk-ring" /><circle {...at(0.42, 0.79)} r={4} className="sk-dot strong" /></>; },
  rates: () => <>{[[0.42, 0.09], [0.66, 0.08], [0.84, 0.05]].map(([v, w], i) => <Row key={i} i={i}>{(y) => <><path d={`M150 ${y}H412`} className="sk-axis" /><rect x={150 + (v - w) * 262} y={y - 3} width={2 * w * 262} height={6} className="sk-soft" /><circle cx={150 + v * 262} cy={y} r={5} className="sk-dot strong" /></>}</Row>)}</>,
  map: () => <>{Array.from({ length: 5 }, (_, j) => Array.from({ length: 9 }, (_, i) => { const v = Math.hypot((i - 1.5) / 8, (3.6 - j) / 5); return <rect key={`${i}${j}`} x={X + 14 + i * 42} y={18 + j * 28} width={39} height={25} className={v > 0.86 ? "sk-poor" : "sk-good"} style={v > 0.86 ? undefined : { opacity: 0.25 + 0.75 * v }} />; }))}</>,
  wear: () => <><Limit v={0.66} /><Frame /><path d={`${line((t) => 0.2 + 0.32 * t + 0.2 * t * t * t + 0.02)}${line((t) => 0.1 + 0.2 * t + 0.12 * t * t * t, 1, 0).replace("M", "L")}Z`} className="sk-band" /><path d={line((t) => 0.15 + 0.27 * t + 0.4 * t ** 3)} className="sk-line" /></>,
  curves: () => <><Frame /><path d={line((t) => 0.12 + 0.7 / (1 + Math.exp(-14 * (t - 0.35))))} className="sk-line" /><path d={line((t) => 0.12 + 0.7 / (1 + Math.exp(-14 * (t - 0.35))) + 0.16 * Math.exp(-9 * Math.max(0, t - 0.42)) * Math.sin(30 * Math.max(0, t - 0.42)))} className="sk-line dash" /></>,
  recording: () => { const r = seeded(5), f = (t: number) => 0.5 + 0.34 * Math.sin(6.3 * t); return <><Frame /><path d={line(f)} className="sk-line" />{Array.from({ length: 30 }, (_, i) => { const t = i / 29; return <circle key={i} {...at(t, f(t) + 0.09 * (r() - 0.5))} r={2.6} className="sk-dot" />; })}</>; },
  boundary: () => { const r = seeded(23), f = (t: number) => 0.86 - 0.62 * t ** 1.6; return <><Frame />{Array.from({ length: 64 }, (_, i) => { const t = r(), near = i > 16, v = near ? f(t) + 0.16 * (r() - 0.5) : 0.05 + 0.88 * r(); return <circle key={i} {...at(t, v)} r={3} className={v > f(t) ? "sk-dot bad" : "sk-dot"} />; })}<path d={line(f)} className="sk-line dash" /></>; },
  batches: () => { const r = seeded(31); return <><Limit v={0.86} /><Frame />{[0.42, 0.58, 0.36, 0.66].flatMap((m, b) => Array.from({ length: 20 }, (_, i) => { const v = m + 0.2 * (r() + r() - 1) + 0.006 * i; return <circle key={`${b}${i}`} {...at(0.03 + b * 0.25 + 0.0105 * i, v)} r={2.8} className={v > 0.86 ? "sk-dot bad" : "sk-dot"} />; }))}</>; },
  deviation: () => { const cx = 210, cy = 88, R = 58; return <><circle cx={cx} cy={cy} r={R} className="sk-line dash" />{Array.from({ length: 48 }, (_, i) => { const a = (i / 48) * 2 * Math.PI, d = 9 * Math.sin(2 * a + 0.6) + 3 * Math.sin(7 * a); return <g key={i}><path d={`M${cx + R * Math.cos(a)} ${cy + R * Math.sin(a)}L${cx + (R + d) * Math.cos(a)} ${cy + (R + d) * Math.sin(a)}`} className="sk-whisker" /><circle cx={cx + (R + d) * Math.cos(a)} cy={cy + (R + d) * Math.sin(a)} r={2.4} className={Math.abs(d) > 9.5 ? "sk-dot bad" : "sk-dot"} /></g>; })}</>; },
};

/** A place where a result will be: what it will answer, how to get it, and a sketch of it. */
export function Coming({ title, kind, children, sees }: { title: string; kind: SketchKind; children?: ReactNode; /** what the figure will show, one phrase */ sees: string }) {
  return (
    <div className="coming">
      <div className="empty"><b>{title}</b>{children && <div>{children}</div>}</div>
      <figure className="sketch"><svg viewBox={`0 0 ${W} ${H - 18}`} aria-hidden="true"><defs><pattern id="sk-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0V6" className="sk-hatch" /></pattern></defs>{DRAW[kind]()}</svg>
        <figcaption>Sketch, not a result. You will see {sees}.</figcaption></figure>
    </div>);
}
