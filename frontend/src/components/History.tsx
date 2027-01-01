// The edits of a model, the latest first, and the way back before any of them.
import { useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../stores/app";
import { Changes } from "./Changes";
import { Empty, Load, Modal } from "./ui";

const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** A button that opens the list; `onRestored` reads the model again. */
export function History({ modelId, onRestored }: { modelId: string; onRestored: () => void }) {
  const [open, setOpen] = useState(false);
  return <><button className="btn" onClick={() => setOpen(true)}>History</button>{open && <List modelId={modelId} onClose={() => setOpen(false)} onRestored={onRestored} />}</>;
}

function List({ modelId, onClose, onRestored }: { modelId: string; onClose: () => void; onRestored: () => void }) {
  const notify = useApp((s) => s.notify);
  const list = useAsync(() => api.history(modelId), [modelId]);
  const [busy, setBusy] = useState(false);
  const back = async (n: number, last: boolean) => {
    setBusy(true);
    try { await api.restoreModel(modelId, n); onRestored(); notify("ok", last ? "The last change is undone" : "The model is as it was before that change"); onClose(); }
    catch (e) { notify("error", (e as Error).message); setBusy(false); }
  };
  return (
    <Modal title="History of this model" onClose={onClose} wide>
      <Load state={list}>{(rows) => rows.length === 0 ? <Empty title="No change yet">Every change that is saved is listed here and can be undone. Experiments keep the model they were made with, whatever happens to it later.</Empty> : (
        <div className="col" style={{ gap: 22 }}>
          <p className="note">Going back is a change too: it can be undone the same way. Experiments keep the model they were made with.</p>
          {rows.map((v, i) => <section key={v.number}>
            <div className="row center" style={{ marginBottom: 6 }}><h3 className="grow">{when(v.at)}</h3>
              {v.restorable ? <button className="btn small" disabled={busy} onClick={() => void back(v.number, i === 0)}>{i === 0 ? "Undo this change" : "Go back to before this"}</button> : <span className="small faint">before the moving parts were set up anew</span>}</div>
            {v.changes.length === 0 ? <p className="muted">Nothing that is listed here, for example a remark.</p> : <Changes rows={v.changes} names={["Before", "After"]} />}
            {v.more > 0 && <p className="small muted">And {v.more} more.</p>}</section>)}</div>)}</Load>
    </Modal>);
}
