// A simulated run played back in 3D: the assembly that was made, with its distance from the nominal
// machine drawn larger, and the nominal machine as an outline. The figures below follow the same clock.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import type { ModelDetail, Motion, Pose, SimResult } from "../lib/types";
import { TraceCharts } from "./TraceCharts";
import { fmt } from "./ui";
import { Viewer } from "./Viewer";

const STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];

/** Largest distance of the tool from its nominal place, and the size of the machine, both in metres. */
function measure(m: Motion): { off: number; size: number } {
  const off = Math.max(...m.actual.tool.map((p, i) => Math.hypot(...p.map((v, k) => v - m.nominal.tool[i][k]))));
  const all = [...Object.values(m.nominal.bodies).map((b) => b.pos[0]), ...m.nominal.tool];
  const span = [0, 1, 2].map((k) => Math.max(...all.map((p) => p[k])) - Math.min(...all.map((p) => p[k])));
  return { off, size: Math.max(...span, 1e-3) };
}

export function MotionReplay({ model, run, prev, motion, failed, height = 440, aside }: { model: ModelDetail; run: SimResult; prev?: SimResult | null; motion: Motion; failed?: boolean; height?: number; aside?: React.ReactNode }) {
  const end = motion.t[motion.t.length - 1];
  const clock = useRef(0);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(() => !window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [speed, setSpeed] = useState(1);
  const { off, size } = useMemo(() => measure(motion), [motion]);
  // as much larger as makes the deviation plain without bending the machine out of shape
  const usual = useMemo(() => { const want = off > 1e-9 ? (0.09 * size) / off : 1; return STEPS.reduce((a, b) => (b <= want ? b : a), 1); }, [off, size]);
  const [magnify, setMagnify] = useState(usual);
  useEffect(() => { setMagnify(usual); clock.current = 0; setTime(0); }, [motion, usual]);
  useEffect(() => {
    if (!playing) return;
    let raf = 0, last = performance.now(), told = 0;
    const tick = (now: number) => {
      const next = clock.current + ((now - last) / 1000) * speed; last = now;
      clock.current = next > end + 0.6 ? 0 : next;   // a short rest at the end before it starts again
      if (now - told > 60) { told = now; setTime(Math.min(end, clock.current)); }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, end]);
  const seek = useCallback((t: number) => { clock.current = t; setTime(t); setPlaying(false); }, []);
  const pose = useMemo<Pose>(() => ({ bodies: Object.fromEntries(Object.entries(motion.nominal.bodies).map(([k, b]) => [k, { pos: b.pos[0], quat: b.quat[0] }])) }), [motion]);
  const playback = useMemo(() => ({ motion, clock, magnify, failed }), [motion, magnify, failed]);
  return (<>
    <div className="replay" style={aside ? undefined : { gridTemplateColumns: "minmax(0, 1fr)" }}>
      <div>
        <Viewer modelId={model.id} stamp={model.geometry_fingerprint} components={model.components} pose={pose} playback={playback} height={height} plain
          legend={`Blue: the nominal machine and the way of its tool. ${magnify === 1 ? "The assembly at true size." : `The assembly's distance from it is drawn ${magnify} times larger.`}`} />
        <div className="player">
          <button className="btn" onClick={() => setPlaying(!playing)} aria-label={playing ? "Pause" : "Play"}>{playing ? <Pause /> : <Play />}</button>
          <input type="range" min={0} max={end} step={end / 400} value={time} onChange={(e) => seek(Number(e.target.value))} aria-label="Moment of the run" aria-valuetext={`${fmt(time, 3)} s`} />
          <span className="num" style={{ minWidth: 92 }}>{time.toFixed(2)} of {end.toFixed(2)} s</span>
          <label>Speed <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>{[0.1, 0.25, 0.5, 1].map((v) => <option key={v} value={v}>{v === 1 ? "real time" : `${v} ×`}</option>)}</select></label>
          <label>Deviations <select value={magnify} onChange={(e) => setMagnify(Number(e.target.value))}>{STEPS.map((v) => <option key={v} value={v}>{v === 1 ? "true size" : `${v} × larger`}</option>)}</select></label>
        </div>
      </div>
      {aside && <div className="replay-aside">{aside}</div>}
    </div>
    <div style={{ marginTop: 22 }}><TraceCharts r={run} prev={prev} at={time} onAt={seek} /></div>
  </>);
}
