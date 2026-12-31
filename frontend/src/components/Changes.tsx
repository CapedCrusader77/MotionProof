// What differs between two set-ups or two versions of a model, one row per dimension, drive or setting.
import { useMemo } from "react";
import type { SetupChange } from "../lib/types";
import { nameOf, plainName, unitText, words } from "../lib/names";
import { cap, fmt, signed } from "./ui";

const show = (v: unknown): string => (typeof v === "number" ? fmt(v, 6) : v === null || v === undefined ? "none" : typeof v === "string" ? unitText(v) || v : typeof v === "boolean" ? (v ? "yes" : "no") : JSON.stringify(v));
const KINDS: Record<string, string> = { about: "About ", feature: "Feature ", effect: "Effect of ", correlation: "Correlation of ", model: "", tolerance: "", drive: "Drive of ", operating: "Operation: ", requirement: "Requirement: ", "gear stage": "Gear stage ", fit: "Fit ", "held joint": "Held joint ", fixed: "Held at a value: " };
interface Zone { nominal: number; lower: number; upper: number; unit: string; distribution: Record<string, unknown> }
/** A tolerance as on a drawing, and how the parts lie in it. */
function Size({ of }: { of: Zone | null }) {
  if (!of) return <>none</>;
  const even = of.lower === -of.upper, d = of.distribution as { type: string; low?: number; high?: number; std?: number };
  const parts = [d.type === "truncated_normal" ? "normal, cut" : words(d.type).toLowerCase(), d.std !== undefined ? `standard deviation ${fmt(d.std, 3)}` : "", d.low !== undefined && d.high !== undefined ? `${fmt(d.low, 6)} to ${fmt(d.high, 6)}` : ""].filter(Boolean);
  return <>{fmt(of.nominal, 6)} {even ? `±${fmt(of.upper, 4)}` : `${signed(of.upper, 4)} / ${signed(of.lower, 4)}`} {unitText(of.unit)}<small>{parts.join(", ")}</small></>;
}

/** Everything that differs, one row per dimension, drive or setting. */
export function Changes({ rows, names }: { rows: SetupChange[]; names: [string, string] }) {
  const things = useMemo(() => { const m = new Map<string, SetupChange[]>(); for (const r of rows) { const key = `${r.kind}|${r.name}`; m.set(key, [...(m.get(key) ?? []), r]); } return [...m.values()]; }, [rows]);
  return (
    <div className="table-wrap"><table className="grid"><thead><tr><th>What</th><th><span className="sr-only">Details</span></th><th className="num">{names[0] === names[1] ? "Before" : names[0]}</th><th className="num">{names[0] === names[1] ? "Now" : names[1]}</th></tr></thead><tbody>
      {things.flatMap((same) => same.map((r, i) => (
        <tr key={`${r.kind}${r.name}${r.field}`} className={i ? "same" : ""}><td>{i === 0 && <b style={{ fontWeight: 600 }}>{cap(`${KINDS[r.kind] ?? words(r.kind)}${r.name ? (KINDS[r.kind] ? plainName(r.name) : nameOf(r.name)) : ""}`)}</b>}</td>
          <td className="muted">{cap(r.field.replace("distribution.", "").replace(/^std$/, "standard deviation").replace(/[._]/g, " "))}</td>{r.kind === "tolerance" ? <><td className="num"><Size of={r.before as Zone | null} /></td><td className="num"><Size of={r.after as Zone | null} /></td></>
            : <><td className="num">{show(r.before)}</td><td className="num">{show(r.after)}</td></>}</tr>)))}
    </tbody></table></div>
  );
}
