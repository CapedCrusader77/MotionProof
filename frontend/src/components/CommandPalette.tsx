import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { copyLink } from "../lib/links";
import { STAGES } from "../lib/stages";
import type { ExperimentRow, ModelRow, Project } from "../lib/types";
import { useApp } from "../stores/app";
import { openShortcuts } from "./Shortcuts";
import { pct } from "./ui";

interface Command { id: string; label: string; hint: string; also?: string; run: () => void }
const OPEN = "motionproof:palette";
export const openPalette = () => window.dispatchEvent(new Event(OPEN));

/** How well a command answers what was typed: the start of a word counts more than its middle. */
function score(c: Command, q: string): number {
  if (!q) return 1;
  const label = c.label.toLowerCase(), all = `${label} ${c.also ?? ""} ${c.hint}`.toLowerCase();
  let sum = 0;
  for (const w of q.toLowerCase().split(/\s+/).filter(Boolean)) {
    if (label.startsWith(w)) sum += 5; else if (new RegExp(`(^|\\W)${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`).test(label)) sum += 3; else if (label.includes(w)) sum += 2; else if (all.includes(w)) sum += 1; else return 0;
  }
  return sum;
}

/** Find a screen, a model or an experiment, or run one (Ctrl+K, Cmd+K). */
export function CommandPalette() {
  const { go, setProject, setModel, setExperiment, projectId, toggleTheme } = useApp();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const [data, setData] = useState<{ projects: Project[]; models: ModelRow[]; experiments: ExperimentRow[] }>({ projects: [], models: [], experiments: [] });
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  // before the first paint: a shortcut pressed as soon as the page shows must not be lost
  useLayoutEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setOpen((o) => !o); }
      if (e.key === "Escape") setOpen(false);
    };
    const show = () => setOpen(true);
    window.addEventListener("keydown", onKey); window.addEventListener(OPEN, show);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener(OPEN, show); };
  }, []);
  useEffect(() => {
    if (!open) return;
    setQ(""); setSel(0);
    const before = document.activeElement as HTMLElement | null;
    window.setTimeout(() => input.current?.focus(), 0);
    Promise.all([api.projects(), projectId ? api.models(projectId) : Promise.resolve([]), projectId ? api.experiments(projectId) : Promise.resolve([])])
      .then(([projects, models, experiments]) => setData({ projects, models, experiments }), () => undefined);
    return () => before?.focus?.();
  }, [open, projectId]);
  const commands = useMemo<Command[]>(() => [
    ...STAGES.flatMap((g) => g.screens.map((x) => ({ id: `s-${x.route}`, label: x.label, hint: g.label, also: x.about, run: () => go(x.route) }))),
    { id: "s-settings", label: "Settings", hint: "Account and system", also: "password theme workspace", run: () => go("settings") },
    ...data.experiments.map((e) => ({ id: `e-${e.id}`, label: e.name, hint: e.summary?.all_constraints.pass_fraction != null ? `Experiment, ${pct(e.summary.all_constraints.pass_fraction)} pass` : `Experiment, ${e.status}`, also: e.id, run: () => { setExperiment(e.id); setModel(e.model_id); go("robustness"); } })),
    ...data.models.map((m) => ({ id: `m-${m.id}`, label: m.name, hint: "Model", also: m.id, run: () => { setModel(m.id); go("workbench"); } })),
    ...data.projects.map((p) => ({ id: `p-${p.id}`, label: p.name, hint: "Project", also: p.id, run: () => { setProject(p.id); go("projects"); } })),
    ...data.experiments.filter((e) => !e.summary || e.status !== "completed").map((e) => ({ id: `r-${e.id}`, label: `Run ${e.name}`, hint: "Experiment", run: () => {
      setExperiment(e.id); setModel(e.model_id); void api.runExperiment(e.id).then(() => go("monitor"), () => go("monitor")); } })),
    { id: "link", label: "Copy a link to this screen", hint: "Share", also: "address url", run: () => void copyLink() },
    { id: "keys", label: "Keyboard shortcuts", hint: "Help", also: "keys ?", run: openShortcuts },
    { id: "theme", label: "Switch between light and dark", hint: "Appearance", also: "theme", run: toggleTheme },
  ], [data, go, setProject, setModel, setExperiment, toggleTheme]);
  const shown = commands.map((c, i) => ({ c, i, s: score(c, q) })).filter((x) => x.s > 0).sort((a, b) => b.s - a.s || a.i - b.i).map((x) => x.c).slice(0, q ? 14 : 60);
  useEffect(() => { list.current?.querySelector("[aria-selected='true']")?.scrollIntoView({ block: "nearest" }); }, [sel, q]);
  if (!open) return null;
  const pick = (c: Command | undefined) => { if (c) { setOpen(false); c.run(); } };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
      <div className="panel modal palette" role="dialog" aria-modal="true" aria-label="Find">
        <input ref={input} className="input" placeholder="Find a screen, a model or an experiment" value={q} aria-label="Find" role="combobox" aria-expanded="true" aria-controls="palette-list" aria-activedescendant={shown[sel] ? `cmd-${shown[sel].id}` : undefined}
          onChange={(e) => { setQ(e.target.value); setSel(0); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(s + 1, shown.length - 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); }
            if (e.key === "Enter") pick(shown[sel]);
          }} />
        <div className="list" role="listbox" id="palette-list" ref={list}>{shown.length === 0 ? <div className="empty" style={{ padding: "10px 20px" }}>Nothing is called that.</div> : shown.map((c, i) => (
          <button key={c.id} id={`cmd-${c.id}`} role="option" tabIndex={-1} aria-selected={i === sel} className={`list-item ${i === sel ? "selected" : ""}`} onMouseMove={() => setSel(i)} onClick={() => pick(c)}>
            <span className="name">{c.label}</span><span className="faint small">{c.hint}</span></button>))}</div>
      </div>
    </div>
  );
}
