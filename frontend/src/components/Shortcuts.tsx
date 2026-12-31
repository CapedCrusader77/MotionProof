// What the keyboard does. The keys work wherever nothing is being typed.
import { useCallback, useEffect, useState } from "react";
import { STAGES, stageOf } from "../lib/stages";
import { useApp } from "../stores/app";
import { Modal } from "./ui";

const OPEN = "motionproof:shortcuts";
export const openShortcuts = () => window.dispatchEvent(new Event(OPEN));

export function useShortcuts(on: boolean): { open: boolean; close: () => void } {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!on) return;
    const show = () => setOpen(true);
    const key = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || el?.closest?.("input, select, textarea, [contenteditable], [role=dialog], [role=menu]") || document.querySelector("[role=dialog]")) return;
      const s = useApp.getState(), n = Number(e.key);
      if (e.key === "?") { e.preventDefault(); show(); }
      else if (e.key >= "1" && e.key <= String(STAGES.length)) { const g = STAGES[n - 1]; s.go(s.last[g.key] ?? g.screens[0].route); }
      else if (e.key === "[" || e.key === "]") {
        const all = stageOf(s.route)?.screens ?? [], i = all.findIndex((x) => x.route === s.route), next = all[i + (e.key === "]" ? 1 : -1)];
        if (next) s.go(next.route);
      }
    };
    window.addEventListener("keydown", key); window.addEventListener(OPEN, show);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener(OPEN, show); };
  }, [on]);
  return { open, close: useCallback(() => setOpen(false), []) };
}

const KEYS: [string, [string[], string][]][] = [
  ["Everywhere", [[["Ctrl", "K"], "Find a screen, a model or an experiment"], [["1", "7"], "Projects to Evidence, the stages across the top"], [["["], "The screen before, in the same stage"], [["]"], "The next screen"], [["?"], "This list"], [["Esc"], "Close what is open on top"]]],
  ["In a figure", [[["Tab"], "To the limit, a band or a line"], [["←", "→"], "Move it by a step"], [["Page ↑", "Page ↓"], "Move a limit by ten steps"]]],
  ["In a table or list", [[["Tab"], "To the next row"], [["Enter"], "Open it"], [["↑", "↓"], "Through a menu or the results of Find"]]],
];

export function Shortcuts({ onClose }: { onClose: () => void }) {
  return (
    <Modal title="Keyboard shortcuts" onClose={onClose}>
      <div className="col" style={{ gap: 18 }}>{KEYS.map(([where, rows]) => <section key={where}><h3>{where}</h3>
        <dl className="keymap">{rows.map(([keys, what]) => <div key={what}><dt>{keys.map((k, i) => <span key={k}>{i > 0 && (keys[0] === "Ctrl" ? " + " : keys[0] === "1" ? " to " : " ")}<kbd>{k}</kbd></span>)}</dt><dd>{what}</dd></div>)}</dl></section>)}</div>
    </Modal>);
}
