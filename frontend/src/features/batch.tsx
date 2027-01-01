// What the pass rate means for a number of machines that somebody is going to build.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { BatchForecast } from "../lib/types";
import { Alert, Num, Panel, fmt } from "../components/ui";
import { Chances } from "../components/charts";

const chance = (p: number) => (p >= 0.995 ? "more than 99\u202f%" : p < 0.001 ? "less than 0.1\u202f%" : `${fmt(100 * p, 2)}\u202f%`);

export function Batch({ id }: { id: string }) {
  const [size, setSize] = useState(20), [good, setGood] = useState(20);
  const [r, setR] = useState<BatchForecast | null>(null), [error, setError] = useState<string | null>(null);
  const ok = (v: number) => Number.isInteger(v) && v >= 1 && v <= 10_000;
  useEffect(() => {
    if (!ok(size) || !ok(good)) return;
    let live = true;
    const t = window.setTimeout(() => { api.batch(id, size, good).then((x) => { if (live) { setR(x); setError(null); } }, (e: Error) => { if (live) setError(e.message); }); }, 200);
    return () => { live = false; window.clearTimeout(t); };
  }, [id, size, good]);
  const [lo, hi] = r?.failures ?? [0, 0];
  return (
    <Panel title="If you build some of them" foot="Counts both that the pass rate is only an estimate and that a batch is a small draw from it. It holds for machines that are independent of each other; parts of one lot share its errors, so real batches scatter more.">
      {error ? <Alert kind="warn">{error}</Alert> : (
        <div className="batch">
          <div className="col" style={{ gap: 16 }}>
            <label className="row center"><span className="grow">Machines to build</span><span style={{ width: 96 }}><Num value={size} min={1} max={10_000} onChange={setSize} /></span></label>
            <p aria-live="polite">{r && <><b>{lo === hi ? lo : `${lo} to ${hi}`} of {r.size}</b> will miss a requirement, with 95 % confidence; {fmt(r.expected_failures, 2)} on average. The chance that all are good is {chance(r.all_good)}.</>}</p>
            <label className="row center"><span className="grow">Good ones needed</span><span style={{ width: 96 }}><Num value={good} min={1} max={10_000} onChange={setGood} /></span></label>
            <p aria-live="polite">{r && (r.to_build ? <>Build <b>{r.to_build.toLocaleString("en-GB")}</b> to have {r.good} good ones with 95 % confidence.</> : <>Even 10,000 machines would not give {r.good} good ones for sure.</>)}</p>
          </div>
          {r && <Chances counts={r.distribution.failures} step={r.distribution.step} share={r.distribution.probability} interval={r.failures} label="machines of the batch that miss a requirement" />}
        </div>)}
    </Panel>);
}
