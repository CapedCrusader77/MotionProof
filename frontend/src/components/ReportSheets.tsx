// The sheets of a report as they will be printed: a row of small ones, and the chosen one in full.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { Load, Modal } from "./ui";

export function ReportSheets({ experimentId }: { experimentId: string }) {
  const sheets = useAsync(() => api.reportSheets(experimentId), [experimentId]);
  const [open, setOpen] = useState<number | null>(null);
  const count = sheets.data?.sheets ?? 0;
  useEffect(() => { setOpen(null); }, [experimentId]);
  useEffect(() => {
    if (open === null) return;
    const turn = (e: KeyboardEvent) => { const k = { ArrowRight: 1, PageDown: 1, ArrowLeft: -1, PageUp: -1 }[e.key]; if (k) { e.preventDefault(); setOpen((n) => Math.min(count, Math.max(1, (n ?? 1) + k))); } };
    window.addEventListener("keydown", turn);
    return () => window.removeEventListener("keydown", turn);
  }, [open === null, count]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="sheets-room"><Load state={sheets} label="Laying out the sheets">{(s) => {
      const src = (n: number) => api.reportSheet(experimentId, s.key, n);
      return (<>
        <div className="sheets">{Array.from({ length: s.sheets }, (_, i) => (
          <button key={i} onClick={() => setOpen(i + 1)} aria-label={`Sheet ${i + 1} of ${s.sheets}`}><img src={src(i + 1)} width={992} height={1403} alt="" /></button>))}</div>
        {open !== null && <Modal wide title={`Sheet ${open} of ${s.sheets}`} onClose={() => setOpen(null)} foot={<>
          <button className="btn" disabled={open <= 1} onClick={() => setOpen(open - 1)}>Previous</button>
          <button className="btn" disabled={open >= s.sheets} onClick={() => setOpen(open + 1)}>Next</button>
          <a className="btn primary" href={api.reportUrl(experimentId, "pdf")} download="">Save the PDF</a></>}>
          <img className="sheet" src={src(open)} width={992} height={1403} alt={`Sheet ${open} of the report`} /></Modal>}
      </>); }}</Load></div>
  );
}
