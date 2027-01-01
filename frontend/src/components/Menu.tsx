// A button with a short list of things that can be done with a row. It is placed over the page, so
// that a table that scrolls does not cut it off.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Ellipsis } from "lucide-react";

export interface MenuItem { label: string; act: () => void; danger?: boolean; hidden?: boolean }

export function Menu({ label, items }: { label: string; items: MenuItem[] }) {
  const [at, setAt] = useState<{ top: number; right: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const close = (back = true) => { setAt(null); if (back) button.current?.focus(); };
  const toggle = () => { if (at) { close(); return; } const r = button.current!.getBoundingClientRect(); setAt({ top: r.bottom + 4, right: Math.max(8, window.innerWidth - r.right) }); };
  useLayoutEffect(() => {
    const el = box.current;
    if (!at || !el) return;
    // no room below: above the button instead
    const h = el.offsetHeight, r = button.current!.getBoundingClientRect();
    if (r.bottom + 4 + h > window.innerHeight - 8 && r.top - 4 - h > 8) el.style.top = `${r.top - 4 - h}px`;
    el.querySelector("button")?.focus();
  }, [at]);
  useEffect(() => {
    if (!at) return;
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node) && !button.current?.contains(e.target as Node)) setAt(null); };
    const gone = () => setAt(null);
    window.addEventListener("mousedown", away); window.addEventListener("resize", gone); window.addEventListener("scroll", away, true);
    return () => { window.removeEventListener("mousedown", away); window.removeEventListener("resize", gone); window.removeEventListener("scroll", away, true); };
  }, [at]);
  const key = (e: React.KeyboardEvent) => {
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); close(); return; }
    const all = [...box.current!.querySelectorAll("button")], i = all.indexOf(document.activeElement as HTMLButtonElement);
    const next = { ArrowDown: (i + 1) % all.length, ArrowUp: (i + all.length - 1) % all.length, Home: 0, End: all.length - 1 }[e.key];
    if (next !== undefined) { e.preventDefault(); all[next].focus(); }
  };
  return (<span onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
    <button ref={button} className="btn ghost small" aria-label={label} title={label} aria-haspopup="menu" aria-expanded={!!at} onClick={toggle}><Ellipsis /></button>
    {at && createPortal(<div ref={box} className="pop menu" role="menu" aria-label={label} style={at} onKeyDown={key}>
      {items.filter((x) => !x.hidden).map((x) => <button key={x.label} role="menuitem" className={x.danger ? "danger" : ""} onClick={() => { close(); x.act(); }}>{x.label}</button>)}</div>, document.querySelector("main") ?? document.body)}
  </span>);
}
