// Dialogs that change what is in a workspace: names and notes, deletion, a longer experiment.
import { useState, type ReactNode } from "react";
import { api } from "../lib/api";
import { assembliesFor, wilson } from "../lib/stats";
import type { ExperimentRow } from "../lib/types";
import { useApp } from "../stores/app";
import { Alert, Field, Modal, Num, pct } from "./ui";

const whole = (n: number) => n.toLocaleString("en-GB");

/** The name of something, and a line about it. */
export function Describe(props: { title: string; name: string; note: string; noteLabel: string; hint?: string; save: (name: string, note: string) => Promise<unknown>; onClose: () => void; onSaved: () => void }) {
  const notify = useApp((s) => s.notify);
  const [name, setName] = useState(props.name), [note, setNote] = useState(props.note), [busy, setBusy] = useState(false);
  const ok = name.trim().length > 0 && (name !== props.name || note !== props.note);
  const save = async () => {
    setBusy(true);
    try { await props.save(name.trim(), note.trim()); props.onSaved(); props.onClose(); }
    catch (e) { notify("error", (e as Error).message); setBusy(false); }
  };
  return (
    <Modal title={props.title} onClose={props.onClose} foot={<><button className="btn" onClick={props.onClose}>Cancel</button><button className="btn primary" disabled={!ok || busy} onClick={() => void save()}>Save</button></>}>
      <div className="col">
        <Field label="Name"><input className="input" autoFocus value={name} maxLength={120} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && ok && !busy) void save(); }} /></Field>
        <Field label={props.noteLabel} hint={props.hint}><textarea rows={3} value={note} maxLength={4000} onChange={(e) => setNote(e.target.value)} /></Field>
      </div>
    </Modal>);
}

/** Says what goes with it before anything is deleted. */
export function Delete(props: { title: string; children: ReactNode; keep: string; act: () => Promise<unknown>; onClose: () => void; onDone: () => void }) {
  const notify = useApp((s) => s.notify);
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { await props.act(); props.onDone(); props.onClose(); } catch (e) { notify("error", (e as Error).message); setBusy(false); }
  };
  return (
    <Modal title={props.title} onClose={props.onClose} foot={<><button className="btn" onClick={props.onClose}>{props.keep}</button><button className="btn danger" disabled={busy} onClick={() => void go()}>Delete permanently</button></>}>
      <Alert kind="bad">{props.children} It cannot be undone.</Alert>
    </Modal>);
}

/** More assemblies: how many the wanted precision takes, and a run that keeps those there are. */
export function Extend({ exp, onClose }: { exp: Pick<ExperimentRow, "id" | "name" | "model_id" | "summary">; onClose: () => void }) {
  const { notify, setModel, setExperiment, go } = useApp();
  const done = exp.summary!.scenarios.completed, all = exp.summary!.all_constraints, n = all.n, p = all.pass_fraction ?? 0;
  const choices = [5, 3, 2, 1].map((points) => ({ points, need: assembliesFor(p, points / 100) })).filter((c) => c.need > n && c.need <= 100_000).slice(0, 3);
  const [samples, setSamples] = useState(choices[0]?.need ?? done * 2);
  const [busy, setBusy] = useState(false);
  const ok = Number.isInteger(samples) && samples > done && samples <= 100_000;
  const [lo, hi] = ok ? wilson(p * samples, samples) : [NaN, NaN];
  const start = async () => {
    setBusy(true);
    try {
      const e = await api.extendExperiment(exp.id, samples);
      await api.runExperiment(e.id);
      setModel(e.model_id); setExperiment(e.id); go("monitor"); onClose();
    } catch (e) { notify("error", (e as Error).message); setBusy(false); }
  };
  return (
    <Modal title="More assemblies" onClose={onClose} foot={<><button className="btn" onClick={onClose}>Cancel</button>
      <button className="btn primary" disabled={!ok || busy} onClick={() => void start()}>{busy ? "Starting…" : ok ? `Simulate ${whole(samples - done)} more` : "Simulate"}</button></>}>
      <div className="col" style={{ gap: 16 }}>
        <p>{pct(p)} of {whole(n)} assemblies pass. {all.interval && <>That is known to within {(50 * (all.interval[1] - all.interval[0])).toFixed(1)} points to both sides.</>}</p>
        {choices.length > 0 && <div className="presets" role="group" aria-label="Precision">{choices.map((c) => (
          <button key={c.points} className="preset" aria-pressed={samples === c.need} onClick={() => setSamples(c.need)}><b>± {c.points} {c.points === 1 ? "point" : "points"}</b><span>{whole(c.need)} assemblies</span></button>))}</div>}
        <Field label="Assemblies in all" hint={ok ? `If the share stays the same, it is then known from ${pct(lo)} to ${pct(hi)}.` : `More than the ${whole(done)} there are, and at most 100,000.`}>
          <Num value={samples} min={done + 1} max={100_000} step={100} onChange={setSamples} /></Field>
        <p className="small muted">This makes a second experiment that starts with the {whole(done)} assemblies already simulated. “{exp.name}” stays as it is.</p>
      </div>
    </Modal>);
}
