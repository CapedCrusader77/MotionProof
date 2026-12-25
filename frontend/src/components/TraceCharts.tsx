// The time series of one simulated task, joint by joint.
import { useState } from "react";
import { unitsOf } from "../lib/joints";
import type { SimResult } from "../lib/types";
import { Lines, traceRows } from "./charts";
import { Empty, Tabs } from "./ui";

/** Bode plot of a stepped-sine run: gain in dB and phase in degrees against log frequency. */
export function BodeCharts({ r, prev }: { r: SimResult; prev?: SimResult | null }) {
  const f = r.trace.frf_frequency ?? [];
  const same = !!prev?.trace.frf_frequency && prev.trace.frf_frequency.join() === f.join();
  const rows = f.map((x, i) => ({ f: x, gain: 20 * Math.log10(r.trace.frf_gain[i]), phase: (r.trace.frf_phase[i] * 180) / Math.PI, ref: -3,
    ...(same && prev ? { gain_prev: 20 * Math.log10(prev.trace.frf_gain[i]), phase_prev: (prev.trace.frf_phase[i] * 180) / Math.PI } : {}) }));
  const prevSeries = (key: string) => (same ? [{ key, name: "previous run", dashed: true, color: "var(--data-2)" }] : []);
  return (
    <div className="grid2" style={{ marginBottom: 24 }}>
      <div><div className="chart-title">Closed-loop gain, output over command</div>
        <Lines data={rows} x="f" xLabel="frequency, Hz" yLabel="dB" name="Closed-loop gain" logX dots series={[{ key: "gain", name: "gain" }, ...prevSeries("gain_prev"), { key: "ref", name: "−3 dB", dashed: true, color: "var(--muted)" }]} /></div>
      <div><div className="chart-title">Phase; negative means that the output lags</div>
        <Lines data={rows} x="f" xLabel="frequency, Hz" yLabel="degrees" name="Phase" logX dots series={[{ key: "phase", name: "phase" }, ...prevSeries("phase_prev")]} /></div>
    </div>);
}

export function TraceCharts({ r, prev, at, onAt }: { r: SimResult; prev?: SimResult | null; at?: number | null; onAt?: (t: number) => void }) {
  const names = Object.keys(r.joints ?? {});
  const [chosen, setChosen] = useState<string | null>(null);
  if (!r.trace.t || r.trace.t.length === 0) return <Empty title="No trace recorded" />;
  const joint = chosen && names.includes(chosen) ? chosen : r.focus ?? names[0] ?? "";
  const u = unitsOf(r.joints?.[joint] === "prismatic");
  const [pos, posUnit] = u.position, [small, smallUnit] = u.small;
  const DEG = 180 / Math.PI;
  // with several driven joints every one has its own columns ("q_out@elbow")
  const col = (key: string) => (names.length > 1 && r.trace[`${key}@${joint}`] ? `${key}@${joint}` : key);
  const load = r.trace[col("load_angle")];
  // overlay the previous run when it sampled the same time grid (same task)
  const same = !!prev?.valid && prev.trace.t?.length === r.trace.t.length && prev.trace.t[prev.trace.t.length - 1] === r.trace.t[r.trace.t.length - 1];
  const withPrev = (rows: Record<string, number>[], key: string, mult: number) =>
    same && prev ? rows.map((row, i) => ({ ...row, [`${key}_prev`]: (prev.trace[key]?.[i] ?? NaN) * mult })) : rows;
  const prevLine = (key: string) => (same ? [{ key: `${key}_prev`, name: "previous run", dashed: true, color: "var(--data-2)" }] : []);
  const time = { x: "t", xLabel: "time, s", at, onAt };
  return (<>
    {r.trace.frf_frequency && r.trace.frf_frequency.length > 1 && <BodeCharts r={r} prev={prev} />}
    {names.length > 1 && <div className="row center wrap" style={{ marginBottom: 12, gap: 14 }}><span className="muted">Joint shown</span>
      <Tabs tabs={names.map((n) => [n, n])} value={joint} onChange={setChosen} /></div>}
    <div className="grid2">
      <div><div className="chart-title">{posUnit === "°" ? "Joint angle (deg)" : "Joint position (mm)"}</div>
        <Lines data={withPrev(traceRows(r.trace, { [col("q_cmd")]: pos, [col("q_motor")]: pos, [col("q_out")]: pos }), col("q_out"), pos)} {...time} name={posUnit === "°" ? "Joint angle (deg)" : "Joint position (mm)"}
          series={[{ key: col("q_cmd"), name: "command", dashed: true, color: "var(--muted)" }, { key: col("q_motor"), name: posUnit === "°" ? "motor, over the ratio" : "motor, as travel", color: "var(--data-3)" }, { key: col("q_out"), name: "output", color: "var(--data)" }, ...prevLine(col("q_out"))]} /></div>
      <div><div className="chart-title">Command minus output ({smallUnit})</div>
        <Lines data={withPrev(traceRows(r.trace, { [col("tracking_error")]: small }), col("tracking_error"), small)} {...time} name={`Command minus output (${smallUnit})`} series={[{ key: col("tracking_error"), name: "command − output" }, ...prevLine(col("tracking_error"))]} /></div>
      <div><div className="chart-title">Motor torque and what is available (N·m at the shaft)</div>
        <Lines data={traceRows(r.trace, { [col("tau_motor")]: 1, [col("tau_available")]: 1 })} {...time} name="Motor torque (N·m)"
          series={[{ key: col("tau_motor"), name: "demand" }, { key: col("tau_available"), name: "available", dashed: true, color: "var(--muted)" }]} /></div>
      <div><div className="chart-title">Distance of the tool from its nominal place (mm)</div>
        <Lines data={traceRows(r.trace, { ee_error: 1e3 })} {...time} name="Tool position error (mm)" series={[{ key: "ee_error", name: "|actual − nominal|" }]} /></div>
      {load && load.length > 0 && (
        <div><div className="chart-title">Stepper load angle (electrical deg; it pulls out at ±90)</div>
          <Lines data={traceRows(r.trace, { [col("load_angle")]: DEG })} {...time} name="Stepper load angle" series={[{ key: col("load_angle"), name: "field − rotor" }]} /></div>)}
    </div></>
  );
}
