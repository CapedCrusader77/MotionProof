// The figures of the app, drawn as SVG at their real size. A limit is drawn as on a constraint plot:
// a line, hatched on the side that is not allowed. Blue meets it, red does not.
// Every figure can be read with the keyboard, shown as a table, and saved as PNG, SVG or CSV.
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from "react";
import { Ellipsis } from "lucide-react";
import type { Hist } from "../lib/types";
import { saveCsv, savePng, saveSvg, type Table } from "../lib/figure";
import { fmt } from "./ui";

// ---------------------------------------------------------------- scales

export interface Scale { (v: number): number; inv: (px: number) => number; ticks: number[]; text: (v: number) => string; lo: number; hi: number }

const SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹";
const power = (v: number) => { const e = Math.floor(Math.log10(Math.abs(v)) + 1e-9), m = Number((v / 10 ** e).toPrecision(3));
  return `${m === 1 ? "" : `${m}·`}10${String(e).replace(/-/, "⁻").replace(/\d/g, (d) => SUP[Number(d)])}`; };

function linear(lo: number, hi: number, r0: number, r1: number, count: number): Scale {
  if (!(hi > lo)) { const pad = Math.abs(lo) * 0.05 || 1; lo -= pad; hi += pad; }
  const raw = (hi - lo) / Math.max(1, count), mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw * 0.999) ?? 10 * mag;
  const ticks: number[] = [];
  for (let i = Math.ceil(lo / step - 1e-9); i * step <= hi + step * 1e-9; i++) ticks.push(Number((i * step).toPrecision(12)));
  const big = Math.max(Math.abs(lo), Math.abs(hi));
  const digits = Math.max(0, Math.min(8, -Math.floor(Math.log10(step) + 1e-9) + (/^2.5/.test(String(Number((step / mag).toFixed(1)))) ? 1 : 0)));
  const text = (v: number) => (v === 0 ? "0" : big >= 1e6 ? `${Number((v / 1e6).toPrecision(3))} M` : big >= 2e4 ? `${Number((v / 1e3).toPrecision(4))} k`
    : big < 1e-3 ? power(v) : v.toFixed(digits).replace("-", "−"));
  const f = ((v: number) => r0 + ((v - lo) / (hi - lo)) * (r1 - r0)) as Scale;
  return Object.assign(f, { inv: (px: number) => lo + ((px - r0) / (r1 - r0)) * (hi - lo), ticks, text, lo, hi });
}
function log(lo: number, hi: number, r0: number, r1: number): Scale {
  const a = Math.log10(lo), b = Math.log10(hi);
  const all = [1, 2, 5].flatMap((m) => Array.from({ length: 12 }, (_, i) => m * 10 ** (i - 4))).filter((v) => v >= lo * 0.999 && v <= hi * 1.001).sort((x, y) => x - y);
  const f = ((v: number) => r0 + ((Math.log10(v) - a) / (b - a || 1)) * (r1 - r0)) as Scale;
  return Object.assign(f, { inv: (px: number) => 10 ** (a + ((px - r0) / (r1 - r0)) * (b - a)), ticks: all, text: (v: number) => String(Number(v.toPrecision(3))), lo, hi });
}
const extent = (v: number[]): [number, number] => { let a = Infinity, b = -Infinity; for (const x of v) if (Number.isFinite(x)) { if (x < a) a = x; if (x > b) b = x; } return a <= b ? [a, b] : [0, 1]; };
const pad = ([a, b]: [number, number], k = 0.05): [number, number] => { const d = (b - a) * k || Math.abs(a) * 0.05 || 1; return [a - d, b + d]; };

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current!; setW(el.clientWidth);
    const ro = new ResizeObserver(() => setW(el.clientWidth)); ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

// ---------------------------------------------------------------- the frame of a figure

function Plot(props: { name: string; table: () => Table; keys?: ReactNode; height: number; children: (width: number) => ReactNode; tip?: { x: number; y: number; body: ReactNode } | null }) {
  const [ref, w] = useWidth();
  const [open, setOpen] = useState(false);
  const [asTable, setAsTable] = useState(false);
  const tools = useRef<HTMLDivElement>(null);
  const tipBox = useRef<HTMLDivElement>(null);
  const [tipW, setTipW] = useState(0);
  useLayoutEffect(() => { if (tipBox.current) setTipW(tipBox.current.offsetWidth); }, [props.tip]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!tools.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("mousedown", away); window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("mousedown", away); window.removeEventListener("keydown", esc); };
  }, [open]);
  const svg = () => ref.current!.querySelector("svg[data-figure]") as SVGSVGElement;
  const act = (f: () => unknown) => () => { setOpen(false); void f(); };
  const t = asTable ? props.table() : null;
  return (
    <div className="figure">
      <div className="row" style={{ gap: 8, minHeight: props.keys ? 24 : 0 }}>
        <div className="grow">{props.keys}</div>
        <div ref={tools} className={`figure-tools ${open ? "open" : ""}`} style={props.keys ? undefined : { position: "absolute", right: 0, top: -30, zIndex: 3 }}>
          <button className="btn ghost small" aria-label={`Save or tabulate: ${props.name}`} aria-expanded={open} onClick={() => setOpen(!open)}><Ellipsis /></button>
          {open && <div className="pop figure-menu">
            <button onClick={act(() => setAsTable(!asTable))}>{asTable ? "Show the figure" : "Show as table"}</button>
            {!asTable && <><button onClick={act(() => savePng(svg(), props.name))}>Save PNG</button><button onClick={act(() => saveSvg(svg(), props.name))}>Save SVG</button></>}
            <button onClick={act(() => saveCsv(props.table(), props.name))}>Save data as CSV</button></div>}
        </div>
      </div>
      <div className="plot" ref={ref} style={{ height: props.height }}>
        {t ? <div className="table-wrap" style={{ height: "100%" }}><table className="grid"><thead><tr>{t.columns.map((c, i) => <th key={c} className={typeof t.rows[0]?.[i] === "number" ? "num" : ""}>{c}</th>)}</tr></thead>
          <tbody>{t.rows.slice(0, 500).map((r, i) => <tr key={i}>{r.map((v, k) => <td key={k} className={typeof v === "number" ? "num" : ""}>{typeof v === "number" ? fmt(v, 5) : v}</td>)}</tr>)}</tbody></table>
          {t.rows.length > 500 && <p className="small faint">The first 500 of {t.rows.length} rows; the CSV holds all of them.</p>}</div>
          : w > 0 && props.children(w)}
        {!t && props.tip && <div ref={tipBox} className="tip" style={{ left: Math.max(0, props.tip.x + 14 + tipW > w ? props.tip.x - tipW - 14 : props.tip.x + 14), top: Math.max(0, props.tip.y) }}>{props.tip.body}</div>}
      </div>
    </div>
  );
}

const M = { top: 22, right: 14, bottom: 38 };

/** Gridlines, ticks and the two axis titles: the vertical one is written across, above its axis. */
function Axes({ x, y, w, h, left, xLabel, yLabel, yGrid = true }: { x: Scale; y?: Scale; w: number; h: number; left: number; xLabel?: string; yLabel?: string; yGrid?: boolean }) {
  const base = h - M.bottom;
  return (<g aria-hidden="true">
    {y && y.ticks.map((t) => <g key={t}>{yGrid && <line className="gridline" x1={left} x2={w - M.right} y1={Math.round(y(t)) + 0.5} y2={Math.round(y(t)) + 0.5} />}
      <text x={left - 7} y={y(t) + 4} textAnchor="end">{y.text(t)}</text></g>)}
    <line className="axisline" x1={left} x2={w - M.right} y1={base + 0.5} y2={base + 0.5} />
    {x.ticks.map((t) => <g key={t}><line className="axisline" x1={Math.round(x(t)) + 0.5} x2={Math.round(x(t)) + 0.5} y1={base} y2={base + 4} />
      <text x={x(t)} y={base + 17} textAnchor="middle">{x.text(t)}</text></g>)}
    {yLabel && <text className="axis-title" x={0} y={11}>{yLabel}</text>}
    {xLabel && <text className="axis-title" x={w - M.right} y={base + 34} textAnchor="end">{xLabel}</text>}
  </g>);
}

/** Hatching along a limit, on the side that is not allowed. */
function Hatch({ id }: { id: string }) {
  return <pattern id={id} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="var(--fail)" strokeWidth="1.3" /></pattern>;
}
const leftFor = (y: Scale) => Math.max(26, ...y.ticks.map((t) => y.text(t).length * 6.6 + 12));

// ---------------------------------------------------------------- every assembly as one mark

export interface Assembly { id: string; v: number; /** meets this requirement but fails another one */ other?: boolean }

/** The population of an experiment: one dot per simulated assembly along the axis of a metric, with
 *  the limit of the requirement. The limit can be dragged to ask what another one would have given. */
export function Population(props: { items: Assembly[]; limit?: number; op?: "<=" | ">="; onLimit?: (v: number) => void; unit: string; label: string;
  picked?: string | null; onPick?: (id: string) => void; height?: number; range?: [number, number]; /** values of a figure beside this one, whose dots are to be as large */ beside?: number[] }) {
  const id = useId().replace(/:/g, "");
  const [hover, setHover] = useState<number | null>(null);
  // no pile stands on both sides of the limit it started with; dragging does not rearrange them
  const anchor = useRef(props.limit);
  const H = props.height ?? 236;
  const sorted = useMemo(() => props.items.filter((d) => Number.isFinite(d.v)).sort((a, b) => a.v - b.v), [props.items]);
  const { limit, op = "<=" } = props;
  const own = useMemo(() => { const [a, b] = props.range ?? extent(sorted.map((d) => d.v)); const near = limit !== undefined && limit >= a - 1.5 * (b - a) && limit <= b + 1.5 * (b - a);
    return pad(near ? [Math.min(a, limit), Math.max(b, limit)] : [a, b], 0.03); }, [sorted, props.range?.[0], props.range?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  const [lo, hi] = own;
  const drag = useRef(false);
  const ok = (v: number) => limit === undefined || (op === "<=" ? v <= limit : v >= limit);
  const inside = limit !== undefined && limit >= lo && limit <= hi;

  const layout = (w: number) => {
    const L = 4, R = w - M.right, base = H - M.bottom, room = base - 34;
    // few assemblies get larger dots, so that they fill the figure as many do
    let pitch = Math.min(20, Math.max(10, Math.round(160 / Math.sqrt(Math.max(1, sorted.length))))), cols = 1, at: number[] = [];
    const z = anchor.current, fixed = z !== undefined && z > lo && z < hi;
    let first = lo;
    const pile = (v: number, bin: number) => Math.min(cols, Math.max(0, Math.floor((v - first) / bin) - (fixed && v === z && op === "<=" ? 1 : 0)));
    const highest = (cs: number[]) => { const n = new Array(cols + 1).fill(0); cs.forEach((c) => { n[c]++; }); return Math.max(1, ...n); };
    for (; pitch >= 1; pitch = pitch > 4 ? pitch - 0.5 : pitch - 0.25) {
      cols = Math.max(1, Math.floor((R - L) / pitch));
      const bin = (hi - lo) / cols;
      first = fixed ? z - Math.ceil((z - lo) / bin - 1e-9) * bin : lo;
      at = sorted.map((d) => pile(d.v, bin));
      if (Math.max(highest(at), highest((props.beside ?? []).map((v) => pile(v, bin)))) * pitch <= room) break;
    }
    const seen = new Array(cols + 1).fill(0);
    const step = (R - L) / cols, from = L + ((first - lo) / (hi - lo)) * (R - L);
    return { L, R, base, pitch, x: linear(lo, hi, L, R, Math.max(3, Math.floor(w / 110))),
      dots: at.map((c) => ({ x: from + (c + 0.5) * step, y: base - 1 - (seen[c]++ + 0.5) * pitch })) };
  };
  const nudge = (k: number) => props.onLimit?.(Number(((limit ?? lo) + k * (hi - lo) / 100).toPrecision(5)));
  const d = hover === null ? null : sorted[hover];
  const place = useRef<ReturnType<typeof layout> | null>(null);
  return (
    <Plot name={props.label} height={H} table={() => ({ columns: ["assembly", `${props.label}${props.unit ? ` (${props.unit})` : ""}`, "result"], rows: sorted.map((s) => [s.id, s.v, !ok(s.v) ? "does not meet the limit" : s.other ? "fails another requirement" : "meets the limit"]) })}
      tip={d && place.current ? { x: place.current.dots[hover!].x, y: place.current.dots[hover!].y - 48, body: <><b>{fmt(d.v)} {props.unit}</b><br />{d.id}{d.other && ok(d.v) ? ", fails another requirement" : ""}</> } : null}>{(w) => {
      const p = layout(w); place.current = p;
      const { x, base, R, L } = p, lx = inside ? x(limit!) : 0, r = Math.max(0.6, p.pitch / 2 - (p.pitch > 5 ? 0.7 : 0.2));
      const find = (e: PointerEvent<SVGElement>) => { const b = e.currentTarget.ownerSVGElement?.getBoundingClientRect() ?? e.currentTarget.getBoundingClientRect(); const px = e.clientX - b.left, py = e.clientY - b.top;
        let best = -1, far = 26 * 26; p.dots.forEach((q, i) => { const k = (q.x - px) ** 2 + (q.y - py) ** 2; if (k < far) { far = k; best = i; } }); return best < 0 ? null : best; };
      const flag = `${op === "<=" ? "≤" : "≥"} ${fmt(limit ?? 0, 4)} ${props.unit}`.trim(), fw = flag.length * 7 + 18, side = op === "<=" ? 1 : -1;
      const fx = Math.min(R - fw, Math.max(L, lx - fw / 2));
      return (
        <svg data-figure height={H} role={props.onLimit ? "group" : "img"} aria-label={`${sorted.length} assemblies by ${props.label}${limit !== undefined ? `; ${sorted.filter((s) => ok(s.v)).length} meet the limit of ${fmt(limit)} ${props.unit}` : ""}`}>
          <defs><Hatch id={id} /></defs>
          <Axes x={x} w={w} h={H} left={L} xLabel={`${props.label}${props.unit ? `, ${props.unit}` : ""}`} />
          {inside && <rect x={side > 0 ? lx : lx - 9} y={26} width={9} height={base - 26} fill={`url(#${id})`} opacity={0.75} />}
          {p.dots.map((q, i) => { const s = sorted[i], good = ok(s.v); return <circle key={s.id} cx={q.x} cy={q.y} r={good && s.other ? Math.max(0.5, r - 0.6) : r}
            fill={!good ? "var(--fail)" : s.other ? "none" : "var(--data)"} stroke={good && s.other ? "var(--fail)" : undefined} strokeWidth={good && s.other ? 1.2 : undefined} />; })}
          {props.picked && (() => { const i = sorted.findIndex((s) => s.id === props.picked); return i >= 0 && <circle cx={p.dots[i].x} cy={p.dots[i].y} r={r + 3} fill="none" stroke="var(--text)" strokeWidth={1.8} />; })()}
          {hover !== null && p.dots[hover] && <circle data-live cx={p.dots[hover].x} cy={p.dots[hover].y} r={r + 2} fill="none" stroke="var(--text)" strokeWidth={1.2} />}
          <rect data-live className="hit" x={L} y={26} width={R - L} height={base - 26} style={{ cursor: props.onPick ? "pointer" : undefined }}
            onPointerMove={(e) => setHover(find(e))} onPointerLeave={() => setHover(null)} onClick={(e) => { const i = find(e as unknown as PointerEvent<SVGElement>); if (i !== null) props.onPick?.(sorted[i].id); }} />
          {inside && (<>
            <line className="limit" x1={lx} x2={lx} y1={22} y2={base} />
            <g className={props.onLimit ? "handle" : ""} {...(props.onLimit ? { role: "slider", tabIndex: 0, "aria-label": `Limit for ${props.label}`, "aria-valuenow": limit, "aria-valuemin": lo, "aria-valuemax": hi, "aria-valuetext": flag,
              onKeyDown: (e: React.KeyboardEvent) => { const k = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10 }[e.key]; if (k) { e.preventDefault(); nudge(k); } },
              onPointerDown: (e: PointerEvent<SVGGElement>) => { drag.current = true; e.currentTarget.setPointerCapture(e.pointerId); },
              onPointerUp: () => { drag.current = false; }, onPointerCancel: () => { drag.current = false; },
              onPointerMove: (e: PointerEvent<SVGGElement>) => { if (!drag.current) return; const b = e.currentTarget.ownerSVGElement!.getBoundingClientRect(); props.onLimit!(Number(Math.min(hi, Math.max(lo, x.inv(e.clientX - b.left))).toPrecision(4))); } } : {})}>
              {props.onLimit && <rect data-live x={lx - 9} y={22} width={18} height={base - 22} style={{ fill: "transparent", stroke: "none" }} />}
              <rect x={fx} y={1} width={fw} height={21} rx={2} fill="var(--surface)" stroke="var(--fail)" strokeWidth={1.5} />
              <text className="strong" x={fx + fw / 2} y={16} textAnchor="middle" style={{ fontSize: 13 }}>{flag}</text>
            </g></>)}
        </svg>); }}</Plot>
  );
}

// ---------------------------------------------------------------- histogram

export function Histogram(props: { hist: Hist; scale?: number; unit?: string; limit?: number; height?: number; failAbove?: boolean; failBelow?: boolean; /** a lower and an upper limit instead of one */ zone?: [number, number]; name?: string; count?: string }) {
  const id = useId().replace(/:/g, "");
  const k = props.scale ?? 1, H = props.height ?? 190;
  const [hover, setHover] = useState<number | null>(null);
  const n = props.hist.x.length;
  const width = (props.hist.width ?? (n > 1 ? props.hist.x[1] - props.hist.x[0] : 1)) * k;
  const zone = props.zone, lim = zone ? zone[1] * k : props.limit === undefined ? undefined : props.limit * k, low = zone ? zone[0] * k : undefined;
  const a = (props.hist.x[0] ?? 0) * k - width / 2, b = (props.hist.x[n - 1] ?? 1) * k + width / 2;
  // a limit outside the data belongs in the picture unless it would squeeze the bars into a line
  const near = lim !== undefined && lim >= a - 2 * (b - a) && lim <= b + 2 * (b - a);
  const failing = (x: number) => lim !== undefined && ((low !== undefined && (x > lim || x < low)) || (!!props.failAbove && x > lim) || (!!props.failBelow && x < lim));
  const top = Math.max(1, ...props.hist.count);
  const name = props.name ?? "Distribution";
  const what = props.count ?? "assemblies";
  const at = hover === null ? null : { x: props.hist.x[hover] * k, n: props.hist.count[hover] };
  const [px, setPx] = useState(0);
  return (<>
    <Plot name={name} height={H} table={() => ({ columns: [`from${props.unit ? ` (${props.unit})` : ""}`, "to", what], rows: props.hist.x.map((x, i) => [x * k - width / 2, x * k + width / 2, props.hist.count[i]]) })}
      tip={at ? { x: px, y: 26, body: <><b>{at.n}</b> {what}<br />{fmt(at.x - width / 2)} to {fmt(at.x + width / 2)} {props.unit}</> } : null}>{(w) => {
      const base = H - M.bottom, y = linear(0, top * 1.06, base, M.top, 3), L = leftFor(y), R = w - M.right;
      const x = linear(near ? Math.min(a, lim!, low !== undefined ? low - width : lim!) - (lim! < a ? width : 0) : a, near ? Math.max(b, lim!) + (lim! > b ? width : 0) : b, L, R, Math.max(3, Math.floor(w / 95)));
      const lx = near ? x(lim!) : 0, bw = Math.max(1, x(width) - x(0) - 1);
      return (
        <svg data-figure height={H} role="img" aria-label={`${name}: ${props.hist.count.reduce((s, c) => s + c, 0)} ${what}${lim !== undefined ? `, limit ${fmt(lim)} ${props.unit ?? ""}` : ""}`}>
          <defs><Hatch id={id} /></defs>
          <Axes x={x} y={y} w={w} h={H} left={L} xLabel={props.unit} yLabel={what} />
          {near && <rect x={props.failAbove || zone ? lx : lx - 8} y={M.top - 4} width={8} height={base - M.top + 4} fill={`url(#${id})`} opacity={0.75} />}
          {near && low !== undefined && <><rect x={x(low) - 8} y={M.top - 4} width={8} height={base - M.top + 4} fill={`url(#${id})`} opacity={0.75} /><line className="limit" x1={x(low)} x2={x(low)} y1={M.top - 4} y2={base} /><text className="strong" x={Math.max(L + 20, x(low))} y={12} textAnchor="middle">{fmt(low, 6)} {props.unit}</text></>}
          {props.hist.x.map((v, i) => props.hist.count[i] > 0 && <rect key={i} x={x(v * k - width / 2) + 0.5} width={bw} y={y(props.hist.count[i])} height={base - y(props.hist.count[i])} fill={failing(v * k) ? "var(--fail)" : "var(--data)"} opacity={hover === null || hover === i ? 1 : 0.55} />)}
          {near && <><line className="limit" x1={lx} x2={lx} y1={M.top - 4} y2={base} /><text className="strong" x={Math.min(R, Math.max(L + 20, lx))} y={12} textAnchor={lx > R - 40 ? "end" : "middle"}>{fmt(lim!, 6)} {props.unit}</text></>}
          <rect data-live className="hit" x={L} y={M.top} width={R - L} height={base - M.top} onPointerLeave={() => setHover(null)}
            onPointerMove={(e) => { const q = e.clientX - e.currentTarget.ownerSVGElement!.getBoundingClientRect().left; setPx(q); const i = Math.floor((x.inv(q) - a) / width); setHover(i >= 0 && i < n ? i : null); }} />
        </svg>); }}</Plot>
    {lim !== undefined && !near && <p className="small muted">The limit, {fmt(lim)} {props.unit}, lies far {lim > b ? "above" : "below"} every assembly.</p>}
  </>);
}

// ---------------------------------------------------------------- lines

export interface SeriesDef { key: string; name: string; color?: string; dashed?: boolean }
const SERIES = ["var(--data)", "var(--data-2)", "var(--data-3)", "var(--muted)"];

export function Lines(props: { data: Record<string, number>[]; x: string; series: SeriesDef[]; height?: number; xLabel?: string; yLabel?: string; logX?: boolean; dots?: boolean; name?: string;
  /** a limit on the values, hatched on the side that is not allowed */ limit?: { value: number; above?: boolean }; band?: [string, string];
  /** a moment marked by whoever shows the figure, and what to do when one is pointed at */ at?: number | null; onAt?: (x: number) => void }) {
  const id = useId().replace(/:/g, "");
  const H = props.height ?? 210;
  const [hover, setHover] = useState<number | null>(null);
  const series = props.series.map((s, i) => ({ ...s, color: s.color ?? SERIES[i % SERIES.length] }));
  const xs = props.data.map((r) => r[props.x]);
  const geo = useRef<{ x: Scale; L: number } | null>(null);
  const near = (v: number) => { let best = 0; xs.forEach((q, i) => { if (Math.abs(q - v) < Math.abs(xs[best] - v)) best = i; }); return best; };
  const name = props.name ?? props.yLabel ?? series.map((s) => s.name).join(", ");
  const row = hover === null ? null : props.data[hover];
  return (
    <Plot name={name} height={H} table={() => ({ columns: [props.xLabel ?? props.x, ...series.map((s) => s.name)], rows: props.data.map((r) => [r[props.x], ...series.map((s) => (Number.isFinite(r[s.key]) ? r[s.key] : null))]) })}
      keys={series.length > 1 ? <div className="keys">{series.filter((s) => s.name).map((s) => <span key={s.key} className="key"><i className={s.dashed ? "dash" : ""} style={{ borderColor: s.color }} />{s.name}</span>)}</div> : undefined}
      tip={row && geo.current ? { x: geo.current.x(row[props.x]), y: M.top, body: <>{fmt(row[props.x])} {(props.xLabel ?? "").split(" ").slice(-1)[0]}{series.filter((s) => s.name || series.length === 1).map((s) => <div key={s.key}><i style={{ borderColor: s.color }} /><b>{fmt(row[s.key])}</b> {series.length > 1 ? s.name : ""}</div>)}</> } : null}>{(w) => {
      const base = H - M.bottom;
      const all = props.data.flatMap((r) => [...series.map((s) => r[s.key]), ...(props.band ? props.band.map((k) => r[k]) : [])]);
      const [d0, d1] = extent(all); const lim = props.limit && props.limit.value >= d0 - 1.5 * (d1 - d0) && props.limit.value <= d1 + 1.5 * (d1 - d0) ? props.limit : undefined;
      const [y0, y1] = pad(lim ? [Math.min(d0, lim.value), Math.max(d1, lim.value)] : [d0, d1]);
      const y = linear(d0 >= 0 && y0 < 0 ? 0 : y0, y1, base, M.top, Math.max(2, Math.floor(H / 48))), L = leftFor(y), R = w - M.right;
      const [x0, x1] = extent(xs);
      const x = props.logX ? log(x0, x1, L, R) : linear(x0, x1, L, R, Math.max(3, Math.floor(w / 90)));
      geo.current = { x, L };
      const path = (k: string) => { let open = false; return props.data.map((r) => { const v = r[k]; if (!Number.isFinite(v)) { open = false; return ""; } const c = `${open ? "L" : "M"}${x(r[props.x]).toFixed(1)} ${y(v).toFixed(1)}`; open = true; return c; }).join(""); };
      const move = (e: PointerEvent<SVGRectElement>) => { const i = near(x.inv(e.clientX - e.currentTarget.ownerSVGElement!.getBoundingClientRect().left)); setHover(i); if (e.buttons) props.onAt?.(xs[i]); };
      return (
        <svg data-figure height={H} role="img" aria-label={name} tabIndex={0} onBlur={() => setHover(null)}
          onKeyDown={(e) => { const k = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (k) { e.preventDefault(); setHover((i) => Math.max(0, Math.min(xs.length - 1, (i ?? 0) + k * Math.max(1, Math.round(xs.length / 60))))); } }}>
          <defs><Hatch id={id} /></defs>
          <Axes x={x} y={y} w={w} h={H} left={L} xLabel={props.xLabel} yLabel={props.yLabel} />
          {y.lo < 0 && y.hi > 0 && <line className="axisline" x1={L} x2={R} y1={Math.round(y(0)) + 0.5} y2={Math.round(y(0)) + 0.5} />}
          {props.band && <path d={`${path(props.band[0])}${props.data.slice().reverse().filter((r) => Number.isFinite(r[props.band![1]])).map((r) => `L${x(r[props.x]).toFixed(1)} ${y(r[props.band![1]]).toFixed(1)}`).join("")}Z`} fill="var(--data)" opacity={0.14} />}
          {lim && <><rect x={L} width={R - L} y={lim.above === false ? y(lim.value) : y(lim.value) - 8} height={8} fill={`url(#${id})`} opacity={0.75} /><line className="limit" x1={L} x2={R} y1={y(lim.value)} y2={y(lim.value)} />
            <text className="strong" x={R} y={lim.above === false ? y(lim.value) - 5 : y(lim.value) + 15} textAnchor="end">limit {fmt(lim.value)}</text></>}
          {series.map((s) => <path key={s.key} d={path(s.key)} fill="none" stroke={s.color} strokeWidth={s.dashed ? 1.5 : 2} strokeLinejoin="round" strokeLinecap="round" strokeDasharray={s.dashed ? "6 4" : undefined} />)}
          {props.dots && series.filter((s) => !s.dashed).flatMap((s) => props.data.filter((r) => Number.isFinite(r[s.key])).map((r, i) => <circle key={`${s.key}${i}`} cx={x(r[props.x])} cy={y(r[s.key])} r={3.5} fill={s.color} stroke="var(--surface)" strokeWidth={1.5} />))}
          {props.at != null && props.at >= x.lo && props.at <= x.hi && <line data-live x1={x(props.at)} x2={x(props.at)} y1={M.top - 6} y2={base} stroke="var(--text)" strokeWidth={1.2} />}
          {row && <g data-live><line className="cross" x1={x(row[props.x])} x2={x(row[props.x])} y1={M.top} y2={base} />{series.map((s) => Number.isFinite(row[s.key]) && <circle key={s.key} cx={x(row[props.x])} cy={y(row[s.key])} r={4} fill={s.color} stroke="var(--surface)" strokeWidth={2} />)}</g>}
          <rect data-live className="hit" x={L} y={M.top - 6} width={Math.max(0, R - L)} height={base - M.top + 6} onPointerMove={move} onPointerDown={(e) => { props.onAt?.(xs[near(x.inv(e.clientX - e.currentTarget.ownerSVGElement!.getBoundingClientRect().left))]); }} onPointerLeave={() => setHover(null)} />
        </svg>); }}</Plot>
  );
}

// ---------------------------------------------------------------- one row per name

/** A value per name: bars from zero, or, with an interval, a mark on its whisker. A hollow mark means
 *  that the interval contains zero, so the effect may be none. */
export function HBars(props: { rows: { name: string; value: number; lo?: number; hi?: number; title?: string }[]; domain?: [number, number]; label?: string; height?: number; unit?: string;
  picked?: string | null; onPick?: (name: string) => void; target?: number }) {
  const ROW = 25, top = 4;
  const H = top + ROW * props.rows.length + M.bottom + 2;
  const [hover, setHover] = useState<number | null>(null);
  const whisker = props.rows.some((r) => r.lo !== undefined);
  const longest = Math.max(...props.rows.map((r) => (r.title ?? r.name).length), 4);
  const pct = props.label === "%" ? "%" : props.unit ?? "";
  const h = hover === null ? null : props.rows[hover];
  const mid = useRef(0);
  return (
    <Plot name={props.label && props.label !== "%" ? props.label : "Values"} height={H} table={() => ({ columns: ["name", props.label ?? "value", ...(whisker ? ["low", "high"] : [])], rows: props.rows.map((r) => [r.title ?? r.name, r.value, ...(whisker ? [r.lo ?? null, r.hi ?? null] : [])]) })}
      tip={h ? { x: mid.current, y: top + hover! * ROW - 2, body: <><b>{fmt(h.value, 3)}{pct && ` ${pct}`}</b>{h.lo !== undefined && <> from {fmt(h.lo, 2)} to {fmt(h.hi, 2)}</>}<br />{h.title ?? h.name}</> } : null}>{(w) => {
      const L = Math.min(Math.round(w * 0.46), longest * 7 + 12), R = w - 30, base = H - M.bottom;
      const [a, b] = props.domain ?? extent(props.rows.flatMap((r) => [0, r.value, r.lo ?? r.value, r.hi ?? r.value]));
      const x = linear(a, props.domain ? b : a === 0 ? b * 1.04 || 1 : b, L, R, Math.max(2, Math.floor((w - L) / 80)));
      const fits = Math.floor((L - 10) / 6.7);
      const zero = Math.min(R, Math.max(L, x(0)));
      return (
        <svg data-figure height={H} role={props.onPick ? "group" : "img"} aria-label={props.label ?? "Values"}>
          <Axes x={x} w={w} h={H} left={L} xLabel={props.label === "%" ? undefined : props.label} />
          <g aria-hidden="true">{x.ticks.map((t) => <line key={t} className="gridline" x1={Math.round(x(t)) + 0.5} x2={Math.round(x(t)) + 0.5} y1={top} y2={base} />)}
            {a <= 0 && b >= 0 && <line className="axisline" x1={Math.round(zero) + 0.5} x2={Math.round(zero) + 0.5} y1={top} y2={base} />}</g>
          {props.rows.map((r, i) => { const cy = top + (i + 0.5) * ROW, label = r.title ?? r.name, sure = r.lo === undefined || r.hi === undefined || r.lo > 0 || r.hi < 0, on = props.picked === r.name; return (
            <g key={r.name} {...(props.onPick ? { role: "button", tabIndex: 0, "aria-pressed": on, "aria-label": `${label}, ${fmt(r.value, 3)}`, onClick: () => props.onPick!(r.name), onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); props.onPick!(r.name); } } } : {})}
              style={{ cursor: props.onPick ? "pointer" : undefined }} onPointerEnter={() => { mid.current = Math.max(x(r.hi ?? r.value), x(r.value)); setHover(i); }} onPointerLeave={() => setHover(null)}>
              <rect data-live x={0} y={cy - ROW / 2} width={w} height={ROW} fill={on ? "var(--accent-weak)" : hover === i ? "var(--surface-2)" : "transparent"} />
              <text className={on ? "strong" : ""} x={4} y={cy + 4.5} style={{ fill: "var(--text)", fontSize: 13.5 }}>{label.length > fits ? `${label.slice(0, fits - 1)}…` : label}<title>{label}</title></text>
              {whisker ? <>{r.lo !== undefined && <line x1={x(Math.max(a, r.lo))} x2={x(Math.min(b, r.hi!))} y1={cy} y2={cy} stroke={sure ? "var(--data)" : "var(--border-strong)"} strokeWidth={2} />}
                <circle cx={x(r.value)} cy={cy} r={4.6} fill={sure ? "var(--data)" : "var(--surface)"} stroke={sure ? "var(--surface)" : "var(--muted)"} strokeWidth={sure ? 1.5 : 1.6} /></>
                : <><rect x={Math.min(zero, x(r.value))} y={cy - 6} width={Math.max(1, Math.abs(x(r.value) - zero))} height={12} fill="var(--data)" />
                  <text x={r.value >= 0 ? x(r.value) + 5 : x(r.value) - 5} y={cy + 4.5} textAnchor={r.value >= 0 ? "start" : "end"}>{fmt(r.value, 3)}{pct === "%" ? " %" : ""}</text></>}
            </g>); })}
          {props.target !== undefined && <line className="target" x1={x(props.target)} x2={x(props.target)} y1={top} y2={base} />}
        </svg>); }}</Plot>
  );
}

// ---------------------------------------------------------------- what is left without something

/** What is left of a result when one cause after another is taken away: a bar up to what is left,
 *  against a line for the result as it is. A ring marks what the cause gives on its own. */
export function Left(props: { rows: { name: string; left: number | null; alone: number | null; /** how far it spreads */ span?: [number, number] | null }[]; full: number; fullSpan?: [number, number] | null; unit: string; label: string }) {
  const ROW = 34, top = 30;
  const rows = props.rows, H = top + ROW * rows.length + M.bottom;
  const [hover, setHover] = useState<number | null>(null);
  const place = useRef<Scale | null>(null);
  const longest = Math.max(...rows.map((r) => r.name.length), 6), h = hover === null ? null : rows[hover];
  // a spread that the eye could not tell from the value is not drawn
  const top0 = Math.max(props.full, props.fullSpan?.[1] ?? 0, ...rows.flatMap((r) => [r.left ?? 0, r.alone ?? 0, r.span?.[1] ?? 0])) || 1;
  const spreads = (s: [number, number] | null | undefined): s is [number, number] => !!s && s[1] - s[0] > 0.01 * top0;
  const said = (s: [number, number] | null | undefined) => (spreads(s) ? ` (${fmt(s[0], 3)} to ${fmt(s[1], 3)})` : "");
  return (
    <Plot name={props.label} height={H} keys={<div className="keys"><span className="key"><i className="dot" style={{ background: "var(--data)", borderRadius: 0 }} />left without it</span><span className="key"><i className="dot" style={{ background: "none", border: "1.6px solid var(--text)" }} />this alone</span>{rows.some((r) => spreads(r.span)) && <span className="key"><i style={{ width: 16, borderTop: "1.6px solid var(--text)", display: "inline-block", verticalAlign: "middle", marginRight: 6 }} />range over the paces</span>}</div>}
      table={() => ({ columns: ["cause", `left without it (${props.unit})`, "least", "most", `this alone (${props.unit})`], rows: rows.map((r) => [r.name, r.left, r.span?.[0] ?? null, r.span?.[1] ?? null, r.alone]) })}
      tip={h && place.current ? { x: place.current(Math.max(h.left ?? 0, h.alone ?? 0)), y: top + hover! * ROW - 6, body: <><b>{fmt(h.left, 3)} {props.unit}</b> left without it{said(h.span)}<br /><b>{fmt(h.alone, 3)} {props.unit}</b> from this alone</> } : null}>{(w) => {
      const L = Math.min(Math.round(w * 0.42), longest * 7.4 + 14), R = w - 62, base = H - M.bottom;
      const x = linear(0, top0 * 1.04, L, R, Math.max(3, Math.floor((w - L) / 90))); place.current = x;
      const at = x(props.full), flag = `as it is ${fmt(props.full, 3)} ${props.unit}`;
      return (
        <svg data-figure height={H} role="img" aria-label={`${props.label}: ${fmt(props.full, 3)} ${props.unit} as it is. ${rows.map((r) => `${fmt(r.left, 3)} without ${r.name.toLowerCase()}`).join(", ")}.`}>
          <Axes x={x} w={w} h={H} left={L} xLabel={`${props.label}, ${props.unit}`} />
          <g aria-hidden="true">{x.ticks.map((t) => <line key={t} className="gridline" x1={Math.round(x(t)) + 0.5} x2={Math.round(x(t)) + 0.5} y1={top} y2={base} />)}</g>
          {spreads(props.fullSpan) && <rect x={x(props.fullSpan[0])} y={top} width={x(props.fullSpan[1]) - x(props.fullSpan[0])} height={base - top} fill="var(--text)" opacity={0.05} />}
          {rows.map((r, i) => { const cy = top + (i + 0.5) * ROW, left = r.left ?? 0; return (
            <g key={r.name} onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}>
              <rect data-live x={0} y={cy - ROW / 2} width={w} height={ROW} fill={hover === i ? "var(--surface-2)" : "transparent"} />
              <text x={4} y={cy + 5} style={{ fill: "var(--text)", fontSize: 14.5 }}>{r.name}</text>
              {r.left === null ? <text x={L + 6} y={cy + 5}>could not be simulated</text> : (<>
                <line x1={x(Math.min(left, props.full))} x2={at} y1={cy} y2={cy} stroke="var(--border-strong)" strokeWidth={1.2} />
                <rect x={x(0)} y={cy - 8} width={Math.max(1.5, x(Math.min(left, props.full)) - x(0))} height={16} fill="var(--data)" />
                {left > props.full * 1.0005 && <rect x={at} y={cy - 8} width={x(left) - at} height={16} fill="var(--fail)" />}
                {spreads(r.span) && (() => { const [a, b] = [x(r.span[0]), x(r.span[1])]; return <g stroke="var(--surface)" strokeWidth={4}><path d={`M${a} ${cy}H${b}M${a} ${cy - 5}v10M${b} ${cy - 5}v10`} /><path d={`M${a} ${cy}H${b}M${a} ${cy - 5}v10M${b} ${cy - 5}v10`} stroke="var(--text)" strokeWidth={1.5} /></g>; })()}</>)}
              {r.alone !== null && <circle cx={x(r.alone)} cy={cy} r={4.6} fill="var(--surface)" stroke="var(--text)" strokeWidth={1.6} />}
            </g>); })}
          <line x1={at} x2={at} y1={top - 8} y2={base} stroke="var(--text)" strokeWidth={1.3} strokeDasharray="9 3 2 3" />
          <text className="strong" x={Math.min(w - 4, at + flag.length * 3.4)} y={14} textAnchor={at + flag.length * 3.4 > w - 4 ? "end" : "middle"}>{flag}</text>
        </svg>); }}</Plot>
  );
}

/** A change around zero with its interval, to the right when it is for the better. */
export function Shift({ value, interval, reach, open }: { value: number | null; interval: [number, number] | null; reach: number; /** may be chance although the interval lies beside zero */ open?: boolean }) {
  if (value === null) return <span className="faint">–</span>;
  const at = (v: number) => `${50 + 48 * Math.max(-1, Math.min(1, v / reach))}%`, sure = !!interval && interval[0] * interval[1] > 0;
  const tone = value === 0 || open || (interval && !sure) ? "open" : value > 0 ? "" : "fails";
  return <span className={`rate shift ${tone}`} role="img" aria-label={`${(100 * value).toFixed(1)} points${interval ? `, between ${(100 * interval[0]).toFixed(1)} and ${(100 * interval[1]).toFixed(1)}` : ""}`}>
    <em style={{ left: "50%" }} />{interval && <i style={{ left: at(interval[0]), width: `calc(${at(interval[1])} - ${at(interval[0])})` }} />}<b style={{ left: at(value) }} /></span>;
}

// ---------------------------------------------------------------- scatter

export interface Point { x: number; y: number; ok?: boolean; label?: string; mark?: boolean; /** 0 to 1: colour by value instead of by verdict */ shade?: number; ring?: boolean }

export function Points(props: { points: Point[]; xLabel: string; yLabel: string; height?: number; yLimit?: number; /** the side of the limit that is not allowed */ failBelow?: boolean; picked?: string | null;
  onPick?: (label: string) => void; name?: string; tone?: "fail" | "data"; r?: number; describe?: (p: Point) => ReactNode; equal?: boolean }) {
  const id = useId().replace(/:/g, "");
  const H = props.height ?? 230;
  const [hover, setHover] = useState<number | null>(null);
  const pts = props.points.filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y));
  const place = useRef<[number, number][]>([]);
  const h = hover === null ? null : pts[hover];
  const judged = pts.some((p) => p.ok === false) && pts.every((p) => p.shade === undefined);
  const r = props.r ?? (pts.length > 600 ? 2.6 : 4);
  return (
    <Plot name={props.name ?? `${props.yLabel} against ${props.xLabel}`} height={H}
      table={() => ({ columns: [...(pts[0]?.label ? ["name"] : []), props.xLabel, props.yLabel, ...(judged ? ["result"] : [])], rows: pts.map((p) => [...(pts[0]?.label ? [p.label ?? ""] : []), p.x, p.y, ...(judged ? [p.ok === false ? "fails" : "passes"] : [])]) })}
      tip={h && place.current[hover!] ? { x: place.current[hover!][0], y: place.current[hover!][1] - 24, body: props.describe ? props.describe(h) : <><b>{fmt(h.y)}</b> {props.yLabel}<br /><b>{fmt(h.x)}</b> {props.xLabel}{h.label && <><br />{h.label}</>}</> } : null}>{(w) => {
      const base = H - M.bottom;
      const lim = props.yLimit;
      let [y0, y1] = pad(extent([...pts.map((p) => p.y), ...(lim !== undefined ? [lim] : [])]), 0.06);
      let [x0, x1] = pad(extent(pts.map((p) => p.x)), 0.03);
      if (props.equal) { const s = Math.max((x1 - x0) / (w - 70), (y1 - y0) / (base - M.top)), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2; x0 = cx - s * (w - 70) / 2; x1 = cx + s * (w - 70) / 2; y0 = cy - s * (base - M.top) / 2; y1 = cy + s * (base - M.top) / 2; }
      const y = linear(y0, y1, base, M.top, Math.max(2, Math.floor(H / 50))), L = leftFor(y), R = w - M.right, x = linear(x0, x1, L, R, Math.max(3, Math.floor(w / 95)));
      place.current = pts.map((p) => [x(p.x), y(p.y)]);
      const find = (e: PointerEvent<SVGElement> | React.MouseEvent<SVGElement>) => { const b = e.currentTarget.ownerSVGElement!.getBoundingClientRect(); const px = e.clientX - b.left, py = e.clientY - b.top; let best = -1, far = 900;
        place.current.forEach(([qx, qy], i) => { const d = (qx - px) ** 2 + (qy - py) ** 2; if (d < far) { far = d; best = i; } }); return best < 0 ? null : best; };
      const colour = (p: Point) => (p.shade !== undefined ? `color-mix(in oklab, var(--${props.tone ?? "data"}) ${Math.round(8 + 92 * p.shade)}%, var(--${(props.tone ?? "data") === "data" ? "data-weak" : "fail-weak"}))` : p.ok === false ? "var(--fail)" : "var(--data)");
      const order = pts.map((_, i) => i).sort((a, b) => Number(!!pts[a].mark) - Number(!!pts[b].mark) || Number(pts[a].ok === false) - Number(pts[b].ok === false));
      return (
        <svg data-figure height={H} role="img" aria-label={`${props.yLabel} against ${props.xLabel}, ${pts.length} points`}>
          <defs><Hatch id={id} /></defs>
          <Axes x={x} y={y} w={w} h={H} left={L} xLabel={props.xLabel} yLabel={props.yLabel} />
          {lim !== undefined && <><rect x={L} width={R - L} y={props.failBelow ? y(lim) : y(lim) - 8} height={8} fill={`url(#${id})`} opacity={0.75} /><line className="limit" x1={L} x2={R} y1={y(lim)} y2={y(lim)} /></>}
          {order.map((i) => { const p = pts[i], [cx, cy] = place.current[i]; return p.mark
            ? <path key={i} d={`M${cx} ${cy - r - 2.5}L${cx + r + 2.5} ${cy}L${cx} ${cy + r + 2.5}L${cx - r - 2.5} ${cy}Z`} fill={colour(p)} stroke="var(--text)" strokeWidth={1.2} />
            : <circle key={i} cx={cx} cy={cy} r={r} fill={colour(p)} fillOpacity={p.shade !== undefined || pts.length < 200 ? 1 : 0.62} stroke={p.ring ? "var(--text)" : pts.length < 200 ? "var(--surface)" : "none"} strokeWidth={p.ring ? 1.6 : 1} />; })}
          {props.picked && pts.map((p, i) => p.label === props.picked && <circle key={`p${i}`} cx={place.current[i][0]} cy={place.current[i][1]} r={r + 5} fill="none" stroke="var(--text)" strokeWidth={1.8} />)}
          {hover !== null && place.current[hover] && <circle data-live cx={place.current[hover][0]} cy={place.current[hover][1]} r={r + 3} fill="none" stroke="var(--text)" strokeWidth={1.3} />}
          <rect data-live className="hit" x={L} y={M.top - 6} width={Math.max(0, R - L)} height={base - M.top + 6} style={{ cursor: props.onPick ? "pointer" : undefined }} onPointerMove={(e) => setHover(find(e))} onPointerLeave={() => setHover(null)}
            onClick={(e) => { const i = find(e), l = i === null ? undefined : pts[i].label; if (l) props.onPick?.(l); }} />
        </svg>); }}</Plot>
  );
}

// ---------------------------------------------------------------- a density with its zone

/** The density of one dimension with its limits and design value. */
export function Density(props: { x: number[]; y: number[]; lower: number; upper: number; design: number; unit: string; height?: number; name?: string }) {
  const id = useId().replace(/:/g, "");
  const H = props.height ?? 170;
  return (
    <Plot name={props.name ?? "Density"} height={H} table={() => ({ columns: [props.unit, "density"], rows: props.x.map((v, i) => [v, props.y[i]]) })}>{(w) => {
      const base = H - M.bottom, L = 6, R = w - M.right;
      const [a, b] = pad(extent([...props.x, props.lower, props.upper]), 0.06);
      const x = linear(a, b, L, R, Math.max(3, Math.floor(w / 95))), y = linear(0, Math.max(...props.y) * 1.05 || 1, base, 26, 2);
      const line = props.x.map((v, i) => `${i ? "L" : "M"}${x(v).toFixed(1)} ${y(props.y[i]).toFixed(1)}`).join("");
      const edge = (v: number, side: number, t: string) => <g><rect x={side > 0 ? x(v) : x(v) - 8} y={22} width={8} height={base - 22} fill={`url(#${id})`} opacity={0.75} /><line className="limit" x1={x(v)} x2={x(v)} y1={22} y2={base} /><text className="strong" x={x(v)} y={14} textAnchor="middle">{t}</text></g>;
      return (
        <svg data-figure height={H} role="img" aria-label={`Density between the limits ${fmt(props.lower, 6)} and ${fmt(props.upper, 6)} ${props.unit}`}>
          <defs><Hatch id={id} /></defs>
          <Axes x={x} w={w} h={H} left={L} xLabel={props.unit} />
          <path d={`${line}L${x(props.x[props.x.length - 1])} ${base}L${x(props.x[0])} ${base}Z`} fill="var(--data)" opacity={0.16} /><path d={line} fill="none" stroke="var(--data)" strokeWidth={2} />
          {edge(props.lower, -1, "lower")}{edge(props.upper, 1, "upper")}
          <line x1={x(props.design)} x2={x(props.design)} y1={26} y2={base} stroke="var(--text)" strokeWidth={1.2} strokeDasharray="9 3 2 3" />
        </svg>); }}</Plot>
  );
}

// ---------------------------------------------------------------- marks inside text and tables

/** A share with its interval on a line from 0 to 100 %. */
export function Rate(props: { value: number | null | undefined; interval?: [number, number] | null; target?: number; from?: number; tone?: "ok" | "fails" | "open"; style?: CSSProperties }) {
  const f = props.from ?? 0, at = (v: number) => `${(100 * (Math.max(f, v) - f)) / (1 - f)}%`;
  if (props.value === null || props.value === undefined) return <span className="faint">–</span>;
  const [a, b] = props.interval ?? [props.value, props.value];
  const p = (v: number) => `${(100 * v).toFixed(1)} %`;
  return (
    <span className={`rate ${props.tone ?? "ok"}`} style={props.style} role="img" aria-label={`${p(props.value)}${props.interval ? `, interval ${p(a)} to ${p(b)}` : ""}`} title={`${p(props.value)}${props.interval ? ` (${p(a)} to ${p(b)})` : ""}`}>
      <i style={{ left: at(a), width: `calc(${at(b)} - ${at(a)})` }} /><b style={{ left: at(props.value) }} />{props.target !== undefined && <em style={{ left: at(props.target) }} />}
    </span>);
}

/** Where one part lies in its tolerance zone: 0 at the lower limit, 1 at the upper one. */
export const ZoneMark = ({ at, ok = true }: { at: number; ok?: boolean }) => { const x = 6 + 88 * Math.min(1.06, Math.max(-0.06, at)); return (
  <svg width="76" height="14" viewBox="0 0 100 18" role="img" aria-label={`at ${(100 * at).toFixed(0)} % of the zone`}><rect x="6" y="6.5" width="88" height="5" fill="var(--border)" /><line x1="50" x2="50" y1="1" y2="17" stroke="var(--border-strong)" strokeWidth="1.3" /><circle cx={x} cy="9" r="5.2" fill={ok ? "var(--data)" : "var(--fail)"} /></svg>); };

/** A tolerance zone to scale around its nominal value, with the shape of its distribution. */
export function Zone(props: { nominal: number; lower: number; upper: number; curve?: { x: number[]; density: number[] } }) {
  const { nominal, lower, upper } = props;
  const reach = Math.max(Math.abs(lower), Math.abs(upper)) * 1.12 || 1;
  const x = (v: number) => 66 + ((v - nominal) / reach) * 62;
  const c = props.curve, top = c ? Math.max(...c.density) || 1 : 1;
  const [a, b] = [x(nominal + lower), x(nominal + upper)];
  return (
    <svg className="zone" viewBox="0 0 132 22" aria-hidden="true">
      <line className="base" x1="2" x2="130" y1="19" y2="19" />
      <rect className="band" x={a} y={16} width={Math.max(1.5, b - a)} height={6} />
      {c && c.x.length > 1 && <path className="curve" d={`M${x(c.x[0]).toFixed(1)} 16${c.x.map((v, i) => `L${Math.min(131, Math.max(1, x(v))).toFixed(1)} ${(16 - 13 * (c.density[i] / top)).toFixed(1)}`).join("")}L${x(c.x[c.x.length - 1]).toFixed(1)} 16Z`} />}
      <line className="centre" x1="66" x2="66" y1="0" y2="22" />
    </svg>);
}

/** Convert trace arrays into rows of a line figure, applying a display multiplier per series. */
export function traceRows(trace: Record<string, number[]>, keys: Record<string, number>): Record<string, number>[] {
  const t = trace.t ?? [];
  return t.map((time, i) => {
    const row: Record<string, number> = { t: time };
    for (const [k, mult] of Object.entries(keys)) row[k] = (trace[k]?.[i] ?? NaN) * mult;
    return row;
  });
}

// ---------------------------------------------------------------- a band that parts are accepted in

/** Assemblies along one dimension, those that fail at the bottom, with the band a gate accepts.
 *  What lies outside the band is hatched: those parts are sorted out. */
export function Band(props: { values: number[]; ok: boolean[]; min: number; max: number; low: number | null; high: number | null; unit: string; label: string; height?: number;
  onChange: (low: number | null, high: number | null) => void }) {
  const id = useId().replace(/:/g, "");
  const H = props.height ?? 150, BINS = 28, { min, max } = props;
  const drag = useRef<"low" | "high" | null>(null);
  const span = max - min || 1;
  const counts = useMemo(() => { const good = new Array(BINS).fill(0), bad = new Array(BINS).fill(0);
    props.values.forEach((v, i) => { const b = Math.min(BINS - 1, Math.max(0, Math.floor(((v - min) / span) * BINS))); (props.ok[i] ? good : bad)[b]++; }); return { good, bad }; }, [props.values, props.ok, min, span]);
  const top = Math.max(1, ...counts.good.map((g, i) => g + counts.bad[i]));
  const low = props.low ?? min, high = props.high ?? max;
  const set = (which: "low" | "high", v: number) => {
    const s = Math.min(max, Math.max(min, v)), snap = (q: number, end: number) => (Math.abs(q - end) < span * 0.012 ? null : Number(q.toPrecision(6)));
    if (which === "low") props.onChange(snap(Math.min(s, high - span * 0.02), min), props.high); else props.onChange(props.low, snap(Math.max(s, low + span * 0.02), max));
  };
  return (
    <Plot name={props.label} height={H} table={() => ({ columns: [`from (${props.unit})`, "to", "pass", "fail"], rows: counts.good.map((g, i) => [min + (i / BINS) * span, min + ((i + 1) / BINS) * span, g, counts.bad[i]]) })}>{(w) => {
      const base = H - M.bottom, L = 10, R = w - 12, x = linear(min, max, L, R, Math.max(3, Math.floor(w / 95))), y = linear(0, top * 1.05, base, 12, 2);
      const bw = (R - L) / BINS;
      const handle = (which: "low" | "high", v: number) => (
        <g className="handle" role="slider" tabIndex={0} aria-label={`${which === "low" ? "Lower" : "Upper"} end of the band for ${props.label}`} aria-valuenow={v} aria-valuemin={min} aria-valuemax={max} aria-valuetext={`${fmt(v, 5)} ${props.unit}`}
          onKeyDown={(e) => { const k = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key]; if (k) { e.preventDefault(); set(which, v + k * span * 0.02); } }}
          onPointerDown={(e) => { drag.current = which; e.currentTarget.setPointerCapture(e.pointerId); }} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
          onPointerMove={(e) => { if (drag.current === which) set(which, x.inv(e.clientX - e.currentTarget.ownerSVGElement!.getBoundingClientRect().left)); }}>
          <line x1={x(v)} x2={x(v)} y1={6} y2={base} stroke="var(--text)" strokeWidth={1.6} />
          <rect data-live x={x(v) - 9} y={0} width={18} height={base} style={{ fill: "transparent", stroke: "none" }} />
          <rect x={x(v) - 4.5} y={base / 2 - 13} width={9} height={26} rx={2} style={{ fill: "var(--surface)", stroke: "var(--text)" }} />
        </g>);
      return (
        <svg data-figure height={H} role="group" aria-label={`${props.label}: band from ${fmt(low, 5)} to ${fmt(high, 5)} ${props.unit}`}>
          <defs><pattern id={id} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="var(--border-strong)" strokeWidth="1.2" /></pattern></defs>
          {counts.good.map((g, i) => { const mid = min + ((i + 0.5) / BINS) * span, on = mid >= low && mid <= high, b = counts.bad[i]; return <g key={i} opacity={on ? 1 : 0.28}>
            {b > 0 && <rect x={L + i * bw + 0.75} width={bw - 1.5} y={y(b)} height={base - y(b)} fill="var(--fail)" />}
            {g > 0 && <rect x={L + i * bw + 0.75} width={bw - 1.5} y={y(b + g)} height={Math.max(0, y(b) - y(b + g) - (b ? 1.5 : 0))} fill="var(--data)" />}</g>; })}
          {props.low !== null && <rect x={L} width={Math.max(0, x(low) - L)} y={6} height={base - 6} fill={`url(#${id})`} opacity={0.8} />}
          {props.high !== null && <rect x={x(high)} width={Math.max(0, R - x(high))} y={6} height={base - 6} fill={`url(#${id})`} opacity={0.8} />}
          <Axes x={x} w={w} h={H} left={L} xLabel={props.unit} />
          {handle("low", low)}{handle("high", high)}
        </svg>); }}</Plot>
  );
}

// ---------------------------------------------------------------- how likely each count is

/** The probability of every count, with the interval that holds 95 % of it in full colour. */
export function Chances(props: { counts: number[]; step: number; share: number[]; interval: [number, number]; label: string; height?: number }) {
  const H = props.height ?? 190;
  const [hover, setHover] = useState<number | null>(null);
  const { counts, step, share, interval: [low, high] } = props;
  const top = Math.max(...share, 1e-9) * 100, place = useRef(0);
  const span = (c: number) => (step === 1 ? `${c}` : `${c} to ${c + step - 1}`);
  return (
    <Plot name={`Chance of ${props.label}`} height={H} table={() => ({ columns: [props.label, "chance (%)"], rows: counts.map((c, i) => [span(c), 100 * share[i]]) })}
      tip={hover === null || counts[hover] === undefined ? null : { x: place.current, y: 20, body: <><b>{fmt(100 * share[hover], 2)} %</b><br />{span(counts[hover])} {props.label}</> }}>{(w) => {
      const base = H - M.bottom, y = linear(0, top * 1.06, base, M.top, 3), L = leftFor(y), R = w - M.right;
      const x = linear(counts[0] - 0.5, counts[counts.length - 1] + step - 0.5, L, R, Math.max(2, Math.floor(w / 80)));
      const whole = Object.assign((v: number) => x(v), x, { ticks: x.ticks.filter((t) => Number.isInteger(t)), text: (v: number) => String(v) }) as Scale;
      const bw = Math.max(1, x(step) - x(0) - 2);
      return (
        <svg data-figure height={H} role="img" aria-label={`Chance of each number of ${props.label}: ${low} to ${high} with 95 % confidence`}>
          <Axes x={whole} y={y} w={w} h={H} left={L} xLabel={props.label} yLabel="chance, %" />
          {counts.map((c, i) => <rect key={c} x={x(c - 0.5) + 1} width={bw} y={y(100 * share[i])} height={Math.max(0, base - y(100 * share[i]))} fill={c + step - 1 >= low && c <= high ? "var(--data)" : "var(--data-weak)"} opacity={hover === null || hover === i ? 1 : 0.6} />)}
          <rect data-live className="hit" x={L} y={M.top} width={Math.max(0, R - L)} height={base - M.top} onPointerLeave={() => setHover(null)}
            onPointerMove={(e) => { const q = e.clientX - e.currentTarget.ownerSVGElement!.getBoundingClientRect().left; place.current = q; const i = Math.floor((x.inv(q) + 0.5 - counts[0]) / step); setHover(i >= 0 && i < counts.length ? i : null); }} />
        </svg>); }}</Plot>
  );
}

// ---------------------------------------------------------------- where two values let it pass

/** Fields over two values, coloured by the share of their assemblies that pass. */
export function PassMap(props: { points: { x: number; y: number; ok?: boolean }[]; xLabel: string; yLabel: string; height?: number }) {
  const H = props.height ?? 400, NX = 10, NY = 7;
  const [hover, setHover] = useState<number | null>(null);
  const [x0, x1] = extent(props.points.map((p) => p.x)), [y0, y1] = extent(props.points.map((p) => p.y));
  const dx = (x1 - x0) / NX || 1, dy = (y1 - y0) / NY || 1;
  const cells = useMemo(() => { const c = Array.from({ length: NX * NY }, () => ({ n: 0, k: 0 })); for (const p of props.points) { const i = Math.min(NX - 1, Math.floor((p.x - x0) / dx)), j = Math.min(NY - 1, Math.floor((p.y - y0) / dy)); const q = c[j * NX + i]; q.n++; if (p.ok !== false) q.k++; } return c; }, [props.points, x0, y0, dx, dy]);
  const box = (i: number) => ({ a: x0 + (i % NX) * dx, b: x0 + ((i % NX) + 1) * dx, c: y0 + Math.floor(i / NX) * dy, d: y0 + (Math.floor(i / NX) + 1) * dy });
  const at = useRef<[number, number]>([0, 0]), h = hover === null ? null : cells[hover];
  return (
    <Plot name={`Share that passes: ${props.yLabel} against ${props.xLabel}`} height={H} table={() => ({ columns: [`${props.xLabel} from`, "to", `${props.yLabel} from`, "to", "assemblies", "pass (%)"], rows: cells.flatMap((q, i) => { const b = box(i); return q.n ? [[b.a, b.b, b.c, b.d, q.n, (100 * q.k) / q.n]] : []; }) })}
      tip={h && h.n > 0 ? { x: at.current[0], y: at.current[1] - 30, body: <><b>{h.k} of {h.n}</b> pass<br />{fmt(box(hover!).a, 3)} to {fmt(box(hover!).b, 3)} {props.xLabel}<br />{fmt(box(hover!).c, 3)} to {fmt(box(hover!).d, 3)} {props.yLabel}</> } : null}>{(w) => {
      const base = H - M.bottom, y = linear(y0, y1 > y0 ? y1 : y0 + dy, base, M.top, Math.max(2, Math.floor(H / 60))), L = leftFor(y), R = w - M.right, x = linear(x0, x1 > x0 ? x1 : x0 + dx, L, R, Math.max(3, Math.floor(w / 95)));
      return (
        <svg data-figure height={H} role="img" aria-label={`Share of assemblies that pass by ${props.xLabel} and ${props.yLabel}`}>
          <Axes x={x} y={y} w={w} h={H} left={L} xLabel={props.xLabel} yLabel={props.yLabel} yGrid={false} />
          {cells.map((q, i) => { if (!q.n) return null; const b = box(i), share = q.k / q.n, wide = x(b.b) - x(b.a) - 2, high = y(b.c) - y(b.d) - 2, few = q.n < 5;
            // from red over the ground to blue: a field where half pass is neither
            const strength = Math.round(100 * Math.min(1, 0.12 + 0.88 * Math.abs(share - 0.5) * 2)), hue = share >= 0.5 ? "data" : "fail";
            return <g key={i} opacity={few ? 0.35 : 1}><rect x={x(b.a) + 1} y={y(b.d) + 1} width={Math.max(1, wide)} height={Math.max(1, high)} fill={`color-mix(in oklab, var(--${hue}) ${strength}%, var(--surface-2))`} stroke={hover === i ? "var(--text)" : "none"} strokeWidth={1.4} />
              {!few && wide > 40 && high > 18 && <text x={(x(b.a) + x(b.b)) / 2} y={(y(b.c) + y(b.d)) / 2 + 4} textAnchor="middle" style={{ fill: strength > 72 ? "var(--surface)" : "var(--text)", fontSize: 12.5, fontWeight: 600 }}>{Math.round(100 * share)} %</text>}</g>; })}
          <rect data-live className="hit" x={L} y={M.top} width={Math.max(0, R - L)} height={base - M.top} onPointerLeave={() => setHover(null)}
            onPointerMove={(e) => { const s = e.currentTarget.ownerSVGElement!.getBoundingClientRect(), px = e.clientX - s.left, py = e.clientY - s.top; at.current = [px, py]; const i = Math.floor((x.inv(px) - x0) / dx), j = Math.floor((y.inv(py) - y0) / dy); setHover(i >= 0 && i < NX && j >= 0 && j < NY ? j * NX + i : null); }} />
        </svg>); }}</Plot>
  );
}
