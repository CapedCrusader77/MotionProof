// The tolerances out to a spreadsheet and back. What a table would change is shown before it does.
import { useState } from "react";
import { api } from "../lib/api";
import { useApp } from "../stores/app";
import type { TablePlan, TableRow } from "../lib/types";
import { nameOf, words } from "../lib/names";
import { Alert, Modal, Spinner, cap, fmt } from "./ui";

/** Spreadsheets write UTF-8 or the old Windows letters; the second is taken when it cannot be the first. */
const decode = (bytes: ArrayBuffer): string => { try { return new TextDecoder("utf-8", { fatal: true }).decode(bytes); } catch { return new TextDecoder("windows-1252").decode(bytes); } };
const show = (v: unknown): string => (typeof v === "number" ? fmt(v, 6) : v === null || v === undefined || v === "" ? "none" : String(v));
const FIELD: Record<string, string> = { std: "standard deviation", mean: "mean", low: "least", high: "most", upper: "upper limit", lower: "lower limit", confidence: "known from" };

export function ToleranceTable({ modelId, onClose, onDone }: { modelId: string; onClose: () => void; onDone: () => void }) {
  const notify = useApp((s) => s.notify);
  const [text, setText] = useState("");
  const [name, setName] = useState("");
  const [plan, setPlan] = useState<TablePlan | null>(null);
  const [busy, setBusy] = useState(false);
  const read = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true); setPlan(null); setName(file.name);
    try { const t = decode(await file.arrayBuffer()); setText(t); setPlan(await api.toleranceTable(modelId, t, false)); } catch (e) { notify("error", (e as Error).message); } finally { setBusy(false); }
  };
  const rows = plan?.rows.filter((r) => r.status !== "same") ?? [], ready = !!plan && plan.errors.length === 0 && rows.length > 0;
  const write = async () => {
    setBusy(true);
    try { await api.toleranceTable(modelId, text, true); notify("ok", `${rows.length} ${rows.length === 1 ? "tolerance" : "tolerances"} written`); onDone(); onClose(); } catch (e) { notify("error", (e as Error).message); setBusy(false); }
  };
  return (
    <Modal wide title="Tolerances as a table" onClose={onClose} foot={<>
      <button className="btn" onClick={onClose}>Cancel</button>
      <button className="btn primary" disabled={!ready || busy} onClick={() => void write()}>{ready ? `Write ${rows.length} ${rows.length === 1 ? "change" : "changes"}` : "Write the changes"}</button></>}>
      <div className="col" style={{ gap: 18 }}>
        <p className="muted" style={{ maxWidth: 640 }}>Save the table, change it in a spreadsheet and read it back. Rows with a new id are added; none is ever deleted. When you change only the limits of a row, its distribution follows them, because that is what is simulated.</p>
        <div className="row center wrap" style={{ gap: 12 }}>
          <a className="btn" href={api.toleranceTableUrl(modelId)} download="">Save the table (CSV)</a>
          <label className="btn">{plan || busy ? "Read another table" : "Read a table back"}<input type="file" className="sr-only" accept=".csv,.txt,text/csv,text/plain" onChange={(e) => { void read(e.target.files?.[0]); e.target.value = ""; }} /></label>
          {busy ? <Spinner label="Reading" /> : name && <span className="muted">{name}</span>}</div>
        {plan && plan.errors.length > 0 && <Alert kind="bad"><b>Nothing can be written until this is put right:</b>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>{plan.errors.slice(0, 20).map((e, i) => <li key={i}>Line {e.line}{e.id && `, ${e.id}`}: {e.message}</li>)}{plan.errors.length > 20 && <li>and {plan.errors.length - 20} more</li>}</ul></Alert>}
        {plan && plan.ignored_columns.length > 0 && <p className="note" style={{ margin: 0 }}>These columns are not known and left out: {plan.ignored_columns.join(", ")}.</p>}
        {plan && plan.errors.length === 0 && (rows.length === 0 ? <p>The table says what the model already has. There is nothing to write.</p> : <Preview rows={rows} />)}
        {plan && plan.errors.length === 0 && plan.untouched.length > 0 && <p className="note" style={{ margin: 0 }}>{plan.untouched.length} {plan.untouched.length === 1 ? "tolerance is" : "tolerances are"} not in the table and stay as they are.</p>}
      </div>
    </Modal>
  );
}

function Preview({ rows }: { rows: TableRow[] }) {
  return (
    <div className="table-wrap"><table className="grid"><thead><tr><th>Dimension</th><th>What changes</th><th className="num">From</th><th className="num">To</th></tr></thead><tbody>
      {rows.flatMap((r) => { const lines = r.status === "new" ? [{ field: "a new tolerance", before: "", after: "" }] : r.changes; return lines.map((c, i) => (
        <tr key={`${r.id}${c.field}`} className={i ? "same" : ""}><td>{i === 0 && <><b style={{ fontWeight: 600 }}>{nameOf(r.id)}</b>{r.notes.map((n) => <small key={n}>{cap(n)}</small>)}</>}</td>
          <td className="muted">{cap(FIELD[c.field] ?? words(c.field).toLowerCase())}</td><td className="num">{r.status === "new" ? "" : show(c.before)}</td><td className="num">{r.status === "new" ? "" : show(c.after)}</td></tr>)); })}
    </tbody></table></div>
  );
}
