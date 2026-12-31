// How warm the motor gets when a task is repeated for hours, with a pause after every run.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAsync } from "../hooks/useAsync";
import type { Drive, Heat, Task } from "../lib/types";
import { Alert, Field, Num, Panel, Spinner, Stat, fmt } from "../components/ui";
import { Lines } from "../components/charts";

const span = (s: number) => (s < 90 ? `${fmt(s, 2)} s` : s < 5400 ? `${fmt(s / 60, 2)} min` : `${fmt(s / 3600, 2)} h`);
const deg = (v: number) => `${Math.round(v)} °C`;

export function HeatPanel({ modelId, task, drives, active }: { modelId: string; task: Task; drives: Record<string, Drive>; active: string }) {
  const [use, setUse] = useState({ pause: 0, hold: false, ambient: 25, hours: 8 });
  const key = JSON.stringify([task, drives, use]);
  const [asked, setAsked] = useState(key);
  useEffect(() => { const t = window.setTimeout(() => setAsked(key), 500); return () => window.clearTimeout(t); }, [key]);
  const m = drives[active].motor;
  const known = m.torque_constant && m.winding_resistance && m.thermal_resistance && m.thermal_time_constant;
  const ok = use.pause >= 0 && use.hours > 0 && Number.isFinite(use.ambient);
  const state = useAsync(known && ok && asked === key ? () => { const [t, d, u] = JSON.parse(asked) as [Task, Record<string, Drive>, typeof use]; return api.heat(modelId, t, d, u); } : null, [modelId, asked === key ? key : "", !!known, ok]);
  // the answer before stays while the next is worked out
  const [last, setLast] = useState<Heat | null>(null);
  useEffect(() => { if (state.data) setLast(state.data.joints[active] ?? null); }, [state.data, active]);
  if (!known) return null;
  const set = (x: Partial<typeof use>) => setUse({ ...use, ...x });
  const h = last && last.missing === undefined ? last : null;
  const cool = !!h && h.settled_peak !== null && h.settled_peak - use.ambient < 1;
  const title = !h ? "How warm the motor gets" : h.runs_away ? "The winding gets hotter and hotter" : h.within_limit === false ? `The winding passes ${deg(h.limit!)} after ${span(h.time_to_limit!)}`
    : cool ? "This task hardly warms the motor" : `The winding settles at ${deg(h.settled_peak!)}${h.within_limit ? `, below its ${deg(h.limit!)}` : ""}`;
  return (
    <Panel title={title} actions={state.loading && h ? <Spinner /> : undefined} foot="Copper loss only, growing with the temperature of the winding. Iron losses, the heat of the gearbox and a motor cooled by its frame are left out.">
      <div className="heat">
        <div className="form">
          <Field label="Pause after a run (s)"><Num value={use.pause} min={0} onChange={(pause) => set({ pause })} /></Field>
          <Field label="In use for (h)"><Num value={use.hours} min={0.01} max={1000} onChange={(hours) => set({ hours })} /></Field>
          <Field label="Surroundings (°C)"><Num value={use.ambient} onChange={(ambient) => set({ ambient })} /></Field>
          <label className="check wide"><input type="checkbox" checked={use.hold} onChange={(e) => set({ hold: e.target.checked })} /><span>Holds the load in the pause</span></label>
          {h && <p className="small muted wide">{h.two_bodies ? "Winding and housing warm up separately." : "Winding and motor count as one body, so short peaks of the winding are missed. Give the data of the winding to see them."}</p>}
        </div>
        {state.error || last?.missing ? <Alert kind="warn">{state.error ?? last?.missing}.</Alert> : !h ? <Spinner label="Working out the temperature" /> : (
          <div className="col" style={{ gap: 12 }}>
            {h.within_limit === false && <Alert kind="warn">{h.pause_needed == null ? (use.hold ? "No pause is long enough: a single run, or holding the load, is too much." : "No pause is long enough: a single run is too much.")
              : <>A pause of {span(h.pause_needed)} after every run keeps it below {deg(h.limit!)}. <button className="btn small" onClick={() => set({ pause: Number(h.pause_needed!.toPrecision(3)) + (h.pause_needed! < 10 ? 0.1 : 1) })}>Try it</button></>}</Alert>}
            {cool ? <p className="note">The winding settles less than 1 K above its surroundings: the load is small, or gravity does not act on this joint here.</p> : <Lines name="Winding temperature" height={210} x="t" xLabel="time of use, h" yLabel="temperature, °C" limit={h.limit !== null ? { value: h.limit } : undefined}
              data={h.curve.t.map((t, i) => ({ t: t / 3600, winding: h.curve.winding[i], ...(h.curve.housing ? { housing: h.curve.housing[i] } : {}) }))}
              series={[{ key: "winding", name: h.curve.housing ? "winding, hottest in each run" : "winding" }, ...(h.curve.housing ? [{ key: "housing", name: "housing", dashed: true }] : [])]} />}
            <div className="grid4"><Stat label="Copper loss while it moves" value={`${fmt(h.loss, 3)} W`} /><Stat label="Settles at" value={h.settled_peak === null ? "never" : deg(h.settled_peak)} tone={h.within_limit === false ? "neg" : undefined} /><Stat label="Run and pause" value={span(h.cycle)} /></div>
          </div>)}
      </div>
    </Panel>);
}
