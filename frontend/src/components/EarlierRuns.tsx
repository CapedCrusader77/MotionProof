// What was computed before with this model, newest first. The newest opens by itself, so a screen
// that has a result never looks empty.
import { useEffect, useRef } from "react";
import { adv } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { Load, Panel } from "./ui";

export function EarlierRuns({ kind, modelId, current, onPick, title = "Earlier runs" }: { kind: string; modelId: string; current: string | null; onPick: (id: string) => void; title?: string }) {
  const list = useAsync(() => adv.artifacts(kind, undefined, modelId), [kind, modelId, current]);
  const opened = useRef(false);
  useEffect(() => {
    if (opened.current || !list.data) return;
    opened.current = true;
    const last = list.data.find((r) => !/fail|error|running|queued/.test(r.status));
    if (!current && last) onPick(last.id);
  }, [list.data]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Load state={list}>{(rows) => rows.length === 0 ? null : (
      <Panel title={title} flush><div className="list">{rows.map((r) => (
        <button key={r.id} className={`list-item ${r.id === current ? "selected" : ""}`} aria-current={r.id === current} onClick={() => onPick(r.id)}>
          <span className="name">{r.name.replace(/_/g, " ")}<small>{new Date(r.created).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}{!["completed", "generated"].includes(r.status) && `, ${r.status.replace(/_/g, " ")}`}</small></span></button>))}</div></Panel>)}</Load>
  );
}
