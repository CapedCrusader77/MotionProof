// The machine in 3D: the real meshes served by the backend (millimetres, body frame), posed by the
// backend's kinematics. Z is up. Parts are matte with their edges drawn, axes are dash-dot lines, and
// the nominal machine is an outline in blue behind the assembly that was made.
import { Suspense, useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import { Canvas, useFrame, useLoader, useThree } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport, Line, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { OrbitControls as Controls } from "three/examples/jsm/controls/OrbitControls.js";
import { api } from "../lib/api";
import { useApp } from "../stores/app";
import type { Component, GeometryRef, Motion, MotionTrack, Pose } from "../lib/types";

const MM = 0.001;
const PAINT = {
  light: { housing: "#aab4bf", motor: "#6b737c", bearing: "#d3b878", gear: "#9db3cd", shaft: "#d5d9dd", link: "#c6ccd2", other: "#c3c9cf",
    edge: "#2a3036", nominal: "#1f5aa6", actual: "#d1421a", picked: "#4d86d0", tint: "#e58a68", axis: "#16191d", grid: "#d3d8dc", sky: 0.95 },
  dark: { housing: "#76818c", motor: "#565e67", bearing: "#b59a5c", gear: "#7f97b4", shaft: "#aab1b8", link: "#8f98a1", other: "#8d969f",
    edge: "#101214", nominal: "#86b5f2", actual: "#ff7d4d", picked: "#5b96e0", tint: "#d6714c", axis: "#e7e9ec", grid: "#3a4046", sky: 0.7 },
};
type Paint = (typeof PAINT)["light"];
const paintOf = (p: Paint, group: string): string => (p as unknown as Record<string, string>)[group] ?? p.other;

export interface Marker { component: string; geometry: GeometryRef; color?: string }
export interface Overlay { pose: Pose; magnify: number; changed: Set<string> }
/** A recorded run to play back; `clock` is the time shown, in seconds, moved by whoever plays it. */
export interface Playback { motion: Motion; clock: MutableRefObject<number>; magnify: number; failed?: boolean }
export interface ViewerProps {
  modelId: string;
  stamp: string;
  components: Component[];
  pose: Pose | null;
  selected?: string | null;
  onSelect?: (id: string | null) => void;
  hidden?: Set<string>;
  isolate?: string | null;
  markers?: Marker[];
  overlay?: Overlay | null;
  /** Parts drawn in a colour of their own (a hex value), or as deviating ("fail"). */
  tint?: Record<string, string>;
  /** Mesh to draw for a component instead of the imported one (a changed solid). */
  meshes?: Record<string, string>;
  playback?: Playback | null;
  height?: number | string;
  legend?: string;
  /** Fewer controls, for a small view beside a form. */
  plain?: boolean;
}

function centreOf(c: Component): THREE.Vector3 {
  const bb = c.bbox_mm ?? c.bbox;
  if (bb && bb.length === 2) {
    return new THREE.Vector3((bb[0][0] + bb[1][0]) / 2, (bb[0][1] + bb[1][1]) / 2, (bb[0][2] + bb[1][2]) / 2).multiplyScalar(MM);
  }
  return new THREE.Vector3();
}

const ONE = new THREE.Vector3(1, 1, 1);
type Rigid = { pos: number[]; quat: number[] };
const quaternion = (q: number[]) => new THREE.Quaternion(q[1], q[2], q[3], q[0]);
const matrixOf = (b: Rigid | undefined, out = new THREE.Matrix4()) =>
  (b ? out.compose(new THREE.Vector3(b.pos[0], b.pos[1], b.pos[2]), quaternion(b.quat), ONE) : out.identity());

/** The actual pose with its distance from the nominal one drawn `k` times larger. */
function magnified(n: Rigid | undefined, v: Rigid | undefined, k: number, out = new THREE.Matrix4()): THREE.Matrix4 {
  if (!n || !v) return matrixOf(v ?? n, out);
  const pn = new THREE.Vector3(n.pos[0], n.pos[1], n.pos[2]), pv = new THREE.Vector3(v.pos[0], v.pos[1], v.pos[2]);
  const qn = quaternion(n.quat), delta = quaternion(v.quat).multiply(qn.clone().invert());
  const angle = 2 * Math.acos(Math.min(1, Math.abs(delta.w)));
  const q = qn.clone();
  if (angle > 1e-12) {
    const axis = new THREE.Vector3(delta.x, delta.y, delta.z).normalize().multiplyScalar(Math.sign(delta.w) || 1);
    q.premultiply(new THREE.Quaternion().setFromAxisAngle(axis, angle * k));
  }
  return out.compose(pn.clone().add(pv.sub(pn).multiplyScalar(k)), q, ONE);
}

/** One body of a recorded run at time `t`, between its two nearest frames. */
function at(m: Motion, track: MotionTrack, body: string, t: number): Rigid | undefined {
  const b = track.bodies[body];
  if (!b) return undefined;
  let i = m.t.findIndex((v) => v > t); i = i < 0 ? m.t.length - 1 : Math.max(1, i);
  const f = Math.min(1, Math.max(0, (t - m.t[i - 1]) / (m.t[i] - m.t[i - 1] || 1)));
  const [p, q, a, c] = [b.pos[i - 1], b.pos[i], b.quat[i - 1], b.quat[i]];
  const s = a[0] * c[0] + a[1] * c[1] + a[2] * c[2] + a[3] * c[3] < 0 ? -1 : 1;
  const r = a.map((v, j) => v + f * (s * c[j] - v)), n = Math.hypot(...r);
  return { pos: p.map((v, j) => v + f * (q[j] - v)), quat: r.map((v) => v / n) };
}

// smooth surfaces with firm edges, and the edges themselves, worked out once per mesh
const DRAWN = new WeakMap<THREE.BufferGeometry, { surface: THREE.BufferGeometry; edges: THREE.BufferGeometry; outline: THREE.BufferGeometry }>();
function drawn(g: THREE.BufferGeometry) {
  let d = DRAWN.get(g);
  if (!d) {
    const few = g.attributes.position.count < 400_000;
    d = { surface: few ? toCreasedNormals(g, 0.6) : g, edges: few ? new THREE.EdgesGeometry(g, 24) : new THREE.BufferGeometry(), outline: few ? new THREE.EdgesGeometry(g, 55) : new THREE.BufferGeometry() };
    if (!few) g.computeVertexNormals();
    DRAWN.set(g, d);
  }
  return d;
}

function Part(props: { url: string; matrix: THREE.Matrix4; offset: THREE.Vector3; colour: string; opacity: number; paint: Paint; picked: boolean; clip: THREE.Plane[];
  onClick?: () => void; ghost?: boolean; follow?: (out: THREE.Matrix4) => void }) {
  const { surface, edges, outline } = drawn(useLoader(STLLoader, props.url));
  const ref = useRef<THREE.Group>(null);
  useFrame(() => { if (props.follow && ref.current) props.follow(ref.current.matrix); });
  useEffect(() => { if (!props.follow && ref.current) ref.current.matrix.copy(props.matrix); }, [props.matrix, props.follow]);
  const glass = props.opacity < 1;
  return (
    <group position={props.offset}>
      <group ref={ref} matrixAutoUpdate={false}>
        {!props.ghost && <mesh geometry={surface} scale={MM} renderOrder={glass ? 2 : 0} onClick={props.onClick ? (e) => { e.stopPropagation(); props.onClick?.(); } : undefined}>
          <meshStandardMaterial color={props.picked ? props.paint.picked : props.colour} metalness={0.05} roughness={0.72} transparent={glass} opacity={props.opacity} depthWrite={!glass}
            clippingPlanes={props.clip} side={THREE.DoubleSide} polygonOffset polygonOffsetFactor={1} polygonOffsetUnits={1} />
        </mesh>}
        <lineSegments geometry={props.ghost ? outline : edges} scale={MM} renderOrder={props.ghost ? 3 : 1}>
          <lineBasicMaterial color={props.ghost ? props.paint.nominal : props.paint.edge} transparent opacity={props.ghost ? 0.9 : glass ? 0.3 : 0.62} clippingPlanes={props.clip} depthTest={!props.ghost} />
        </lineSegments>
      </group>
    </group>
  );
}

/** A centre line as on a drawing: long dash, gap, dot, gap. */
function CentreLine({ from, to, colour, width = 1.4 }: { from: THREE.Vector3; to: THREE.Vector3; colour: string; width?: number }) {
  const points = useMemo(() => {
    const d = to.clone().sub(from), length = d.length(), unit = length / 11.5, out: THREE.Vector3[] = [];
    d.normalize();
    for (let s = 0; s < length - 1e-9;) { for (const [on, k] of [[true, 2.6], [false, 0.55], [true, 0.3], [false, 0.55]] as const) { const e = Math.min(length, s + k * unit); if (on && e > s) out.push(from.clone().addScaledVector(d, s), from.clone().addScaledVector(d, e)); s = e; } }
    return out;
  }, [from, to]);
  return points.length >= 2 ? <Line points={points} segments color={colour} lineWidth={width} depthTest={false} renderOrder={4} /> : null;
}

function FeatureMarker({ marker, matrix, paint }: { marker: Marker; matrix: THREE.Matrix4; paint: Paint }) {
  const g = marker.geometry, colour = marker.color ?? paint.nominal;
  if (!g.point) return null;
  const p = new THREE.Vector3(g.point[0], g.point[1], g.point[2]).multiplyScalar(MM);
  const d = g.direction ? new THREE.Vector3(g.direction[0], g.direction[1], g.direction[2]).normalize() : new THREE.Vector3(0, 0, 1);
  const quat = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), d);
  const len = (g.length ?? 60) * MM, r = (g.radius ?? 0) * MM;
  return (
    <group matrix={matrix} matrixAutoUpdate={false}>
      {g.kind === "cylinder" && r > 0 && <mesh position={p.clone().addScaledVector(d, len / 2)} quaternion={quat} renderOrder={5}><cylinderGeometry args={[r * 1.02, r * 1.02, len, 48, 1, true]} />
        <meshBasicMaterial color={colour} transparent opacity={0.5} side={THREE.DoubleSide} depthTest={false} /></mesh>}
      {g.kind === "plane" ? <mesh position={p} quaternion={new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), d)} renderOrder={5}><planeGeometry args={[0.05, 0.05]} />
        <meshBasicMaterial color={colour} transparent opacity={0.4} side={THREE.DoubleSide} depthTest={false} /></mesh>
        : <CentreLine from={p.clone().addScaledVector(d, -0.35 * len - r)} to={p.clone().addScaledVector(d, 1.35 * len + r)} colour={colour} width={2} />}
    </group>
  );
}

/** Soft light from all around, made here: nothing is fetched. */
function Light({ strength }: { strength: number }) {
  const { gl, scene, invalidate } = useThree();
  useEffect(() => {
    const maker = new THREE.PMREMGenerator(gl), room = new RoomEnvironment(), map = maker.fromScene(room, 0.03);
    scene.environment = map.texture; invalidate();
    return () => { scene.environment = null; map.dispose(); maker.dispose(); };
  }, [gl, scene, invalidate]);
  useEffect(() => { scene.environmentIntensity = 0.55 * strength; invalidate(); }, [scene, strength, invalidate]);
  return <><directionalLight position={[1.5, -2.5, 4]} intensity={1.7 * strength} /><directionalLight position={[-3, 1.5, 1.5]} intensity={0.55 * strength} /></>;
}

type View = "iso" | "front" | "side" | "top";
const LOOK: Record<View, [number, number, number]> = { iso: [0.62, -0.92, 0.55], front: [0, -1, 0.0001], side: [1, 0, 0.0001], top: [0, -0.0001, 1] };

/** Frames the machine: as near as its box allows, seen from the chosen side. */
function Frame({ group, view, turn, drawing, onBox }: { group: MutableRefObject<THREE.Group | null>; view: View; turn: number; drawing: string; onBox: (b: { floor: number; size: number }) => void }) {
  const { camera, controls, size, invalidate } = useThree();
  const aspect = size.width / Math.max(1, size.height);
  useEffect(() => {
    if (!group.current) return;
    group.current.updateWorldMatrix(true, true);
    const box = new THREE.Box3().setFromObject(group.current);
    if (box.isEmpty()) return;
    const c = box.getCenter(new THREE.Vector3()), cam = camera as THREE.PerspectiveCamera;
    const d = new THREE.Vector3(...LOOK[view]).normalize(), up = view === "top" ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(0, 0, 1);
    const r = new THREE.Vector3().crossVectors(up, d).normalize(), u = new THREE.Vector3().crossVectors(d, r);
    const tan = Math.tan(THREE.MathUtils.degToRad(cam.fov / 2));
    let far = 0;
    for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
      const v = new THREE.Vector3(x, y, z).sub(c), depth = v.dot(d);
      far = Math.max(far, depth + (Math.abs(v.dot(u)) / tan) * 1.22, depth + (Math.abs(v.dot(r)) / (tan * aspect)) * 1.12);
    }
    cam.position.copy(c).addScaledVector(d, far); cam.near = far / 200; cam.far = far * 60; cam.updateProjectionMatrix();
    const ctl = controls as unknown as Controls | null;
    if (ctl) { ctl.target.copy(c); ctl.update(); } else cam.lookAt(c);
    const s = box.getSize(new THREE.Vector3());
    onBox({ floor: box.min.z, size: Math.max(s.x, s.y, s.z) }); invalidate();
  }, [view, turn, drawing, controls, aspect > 1]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

/** The ground under the machine: a grid of round millimetres that fades out. */
function Floor({ z, size, colour }: { z: number; size: number; colour: string }) {
  const grid = useMemo(() => {
    const raw = size / 6, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((k) => k * mag).find((s) => s >= raw) ?? mag, n = 14, points: number[] = [], fade: number[] = [];
    const c = new THREE.Color(colour), reach = n * step;
    const add = (x: number, y: number) => { points.push(x, y, 0); fade.push(c.r, c.g, c.b, Math.max(0, 1 - Math.hypot(x, y) / reach) ** 1.4); };
    for (let i = -n; i <= n; i++) for (let k = -n; k < n; k++) { add(i * step, k * step); add(i * step, (k + 1) * step); add(k * step, i * step); add((k + 1) * step, i * step); }
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(points, 3)); g.setAttribute("color", new THREE.Float32BufferAttribute(fade, 4)); return g;
  }, [size, colour]);
  return <lineSegments geometry={grid} position={[0, 0, z - size * 0.02]}><lineBasicMaterial vertexColors transparent depthWrite={false} /></lineSegments>;
}

function Clipping({ enabled }: { enabled: boolean }) {
  const { gl, invalidate } = useThree();
  useEffect(() => { gl.localClippingEnabled = enabled; invalidate(); }, [gl, enabled, invalidate]);
  return null;
}
/** Nothing is drawn while nothing changes; a run that plays asks for the next frame itself. */
function Redraw({ on, play }: { on: unknown; play: boolean }) {
  const invalidate = useThree((s) => s.invalidate);
  useEffect(() => { invalidate(); }, [on, invalidate]);
  useFrame(() => { if (play) invalidate(); });
  return null;
}

export function Viewer(props: ViewerProps) {
  const theme = useApp((s) => s.theme);
  const paint = PAINT[theme];
  const [explode, setExplode] = useState(0);
  const [axes, setAxes] = useState(true);
  const [inside, setInside] = useState(true);
  const [section, setSection] = useState(false);
  const [view, setView] = useState<View>("iso");
  const [turn, setTurn] = useState(0);
  const [box, setBox] = useState({ floor: 0, size: 0.3 });
  const [loaded, setLoaded] = useState("");
  const group = useRef<THREE.Group | null>(null);
  const drawable = props.components.filter((c) => c.mesh);
  const centre = useMemo(() => {
    const c = new THREE.Vector3();
    drawable.forEach((d) => c.add(centreOf(d)));
    return drawable.length ? c.divideScalar(drawable.length) : c;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.modelId, drawable.length]);
  // section plane through the middle of the assembly, its upper half removed
  const clip = useMemo(() => (section ? [new THREE.Plane(new THREE.Vector3(0, 0, -1), centre.z)] : []), [section, centre]);
  const visible = (c: Component) => !(props.hidden?.has(c.id)) && (!props.isolate || props.isolate === c.id);
  const play = props.playback ?? null;
  const follow = useMemo(() => {
    if (!play) return null;
    const { motion, clock, magnify } = play, f: Record<string, { nominal: (o: THREE.Matrix4) => void; actual: (o: THREE.Matrix4) => void }> = {};
    for (const body of Object.keys(motion.nominal.bodies)) f[body] = {
      nominal: (o) => { matrixOf(at(motion, motion.nominal, body, clock.current), o); },
      actual: (o) => { magnified(at(motion, motion.nominal, body, clock.current), at(motion, motion.actual, body, clock.current), magnify, o); } };
    return f;
  }, [play?.motion, play?.clock, play?.magnify]); // eslint-disable-line react-hooks/exhaustive-deps
  // an outline of the nominal machine is only drawn where the assembly is somewhere else
  const strays = useMemo(() => {
    const off = (n: Rigid | undefined, v: Rigid | undefined) => !!n && !!v && (Math.hypot(...n.pos.map((x, i) => x - v.pos[i])) > 1e-7 || Math.abs(n.quat.reduce((q, x, i) => q + x * v.quat[i], 0)) < 1 - 1e-13);
    if (play) { const { nominal, actual } = play.motion; return new Set(Object.keys(nominal.bodies).filter((b) => nominal.bodies[b].pos.some((p, i) => off({ pos: p, quat: nominal.bodies[b].quat[i] }, actual.bodies[b] && { pos: actual.bodies[b].pos[i], quat: actual.bodies[b].quat[i] })))); }
    return new Set(Object.keys(props.overlay?.pose.bodies ?? {}).filter((b) => off(props.pose?.bodies[b], props.overlay!.pose.bodies[b])));
  }, [play?.motion, props.overlay, props.pose]); // eslint-disable-line react-hooks/exhaustive-deps
  const small = (c: Component) => c.group === "gear" || c.group === "bearing";
  const paths = useMemo(() => {
    if (!play) return null;
    const n = play.motion.nominal.tool.map((p) => new THREE.Vector3(p[0], p[1], p[2]));
    return { nominal: n, actual: play.motion.actual.tool.map((p, i) => n[i].clone().add(new THREE.Vector3(p[0], p[1], p[2]).sub(n[i]).multiplyScalar(play.magnify))) };
  }, [play?.motion, play?.magnify]); // eslint-disable-line react-hooks/exhaustive-deps
  const moved = (p: THREE.Vector3[]) => p.length > 1 && new THREE.Box3().setFromPoints(p).getSize(new THREE.Vector3()).length() > 1e-6;

  if (drawable.length === 0) {
    return <div className="viewport" style={{ height: props.height ?? "100%" }}><div className="empty" style={{ padding: 18 }}>This model has no geometry to draw.</div></div>;
  }
  const button = (on: boolean, set: () => void, text: string, title: string) => <button className="btn small" aria-pressed={on} onClick={set} title={title}>{text}</button>;
  const stamp = `${props.modelId}|${loaded}`;
  return (
    <div className="viewport" style={{ height: props.height ?? "100%" }}>
      <div className="hud top">
        {(["iso", "front", "side", "top"] as View[]).map((v) => <button key={v} className="btn small" aria-pressed={view === v} onClick={() => { setView(v); setTurn((k) => k + 1); }} title={v === "iso" ? "Fit the machine, seen from a corner" : `Seen from the ${v}`}>{{ iso: "Fit", front: "Front", side: "Side", top: "Top" }[v]}</button>)}
        {!props.plain && <><span style={{ width: 8 }} />
          {button(axes, () => setAxes(!axes), "Axes", "Joint axes, and the world frame at the origin")}
          {drawable.some((c) => c.group === "housing") && button(inside, () => setInside(!inside), "See inside", "Draw the housing as glass")}
          {button(section, () => setSection(!section), "Section", "Cut through the middle of the assembly")}
          {drawable.length > 1 && <label className="btn small" title="Pull the parts apart">Apart
            <input type="range" min={0} max={2} step={0.05} value={explode} aria-label="Pull the parts apart" onChange={(e) => setExplode(Number(e.target.value))} style={{ width: 70 }} /></label>}</>}
      </div>
      {loaded !== `${props.modelId}${props.isolate ?? ""}` && <div className="viewport-wait" role="status"><span className="spinner" />Loading the parts</div>}
      {props.legend && <div className="hud bottom"><span className="legend">{props.legend}</span></div>}
      <div className="canvas-wrap" role="img" aria-label="3D view of the machine">
        <Canvas frameloop="demand" camera={{ position: [0.35, -0.45, 0.3], up: [0, 0, 1], fov: 26, near: 0.001, far: 50 }} onPointerMissed={() => props.onSelect?.(null)} dpr={[1, 2]} gl={{ antialias: true }}>
          <Clipping enabled={section} />
          <Light strength={paint.sky} />
          <Redraw on={props} play={!!play} />
          <Suspense fallback={null}>
            <group ref={group}>
              {drawable.filter(visible).map((c) => {
                const offset = centreOf(c).sub(centre).multiplyScalar(explode);
                const url = props.meshes?.[c.id] ?? api.meshUrl(props.modelId, c.id, props.stamp);
                const glass = inside && c.group === "housing" && props.selected !== c.id;
                const t = props.tint?.[c.id], base = t ? (t.startsWith("#") ? t : paint.tint) : paintOf(paint, c.group);
                const shared = { paint, offset, clip, colour: base, opacity: glass ? 0.2 : 1, picked: props.selected === c.id, onClick: props.onSelect ? () => props.onSelect?.(c.id) : undefined };
                const nominal = matrixOf(props.pose?.bodies[c.body]);
                if (follow?.[c.body]) return <group key={c.id}><Part {...shared} url={url} matrix={nominal} follow={follow[c.body].actual} />{strays.has(c.body) && !small(c) && <Part {...shared} url={url} matrix={nominal} follow={follow[c.body].nominal} ghost />}</group>;
                const o = props.overlay;
                if (o?.pose.bodies[c.body]) return <group key={c.id}><Part {...shared} colour={o.changed.has(c.id) ? paint.tint : base} url={url} matrix={magnified(props.pose?.bodies[c.body], o.pose.bodies[c.body], o.magnify)} />{strays.has(c.body) && !small(c) && <Part {...shared} url={url} matrix={nominal} ghost />}</group>;
                return <Part key={c.id} {...shared} url={url} matrix={nominal} />;
              })}
            </group>
            <Loaded key={`${props.modelId}${props.isolate ?? ""}`} done={() => setLoaded(`${props.modelId}${props.isolate ?? ""}`)} />
            {(props.markers ?? []).map((m, i) => <FeatureMarker key={i} marker={m} paint={paint} matrix={matrixOf(props.pose?.bodies[props.components.find((c) => c.id === m.component)?.body ?? "world"])} />)}
          </Suspense>
          {loaded && <Frame group={group} view={view} turn={turn} drawing={stamp} onBox={setBox} />}
          {paths && moved(paths.nominal) && <><Line points={paths.nominal} color={paint.nominal} lineWidth={1.6} depthTest={false} renderOrder={4} /><Line points={paths.actual} color={play?.failed === false ? paint.axis : paint.actual} lineWidth={2.2} depthTest={false} renderOrder={5} /></>}
          {axes && !play && loaded && (props.pose?.joints ?? []).map((j) => {
            const a = new THREE.Vector3(j.anchor[0], j.anchor[1], j.anchor[2]), d = new THREE.Vector3(j.axis[0], j.axis[1], j.axis[2]).multiplyScalar(box.size * 0.17);
            return <CentreLine key={j.name} from={a.clone().sub(d)} to={a.clone().add(d)} colour={j.driven ? paint.nominal : paint.axis} width={j.driven ? 2 : 1.4} />;
          })}
          {axes && !props.plain && !play && loaded && <axesHelper args={[box.size * 0.09]} />}
          <Floor z={box.floor} size={box.size} colour={paint.grid} />
          <OrbitControls makeDefault enableDamping dampingFactor={0.2} />
          {!props.plain && <GizmoHelper alignment="bottom-right" margin={[54, 54]}>
            <GizmoViewport axisColors={["#b4573f", "#4f8a62", "#3f6fae"]} labelColor="#ffffff" scale={32} axisHeadScale={0.9} />
          </GizmoHelper>}
        </Canvas>
      </div>
    </div>
  );
}

/** Mounted once every mesh beside it is there. */
function Loaded({ done }: { done: () => void }) {
  const invalidate = useThree((s) => s.invalidate);
  useEffect(() => { done(); invalidate(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
