// What a joint's numbers mean. The API carries SI values: radians and N·m for a joint that turns,
// metres and N for one that slides. Screens show degrees or millimetres.
import type { Drive, ModelDetail } from "./types";

export interface Joint { name: string; slides: boolean; range: [number, number] | null }

/** Multiplier from the API's unit to the shown one, and the shown unit. */
export type Unit = [number, string];
export interface JointUnits {
  position: Unit; small: Unit; speed: Unit; load: string; stiffness: string; damping: string; si: string; siSpeed: string;
}
const TURNS: JointUnits = { position: [180 / Math.PI, "°"], small: [1e3, "mrad"], speed: [1, "rad/s"], load: "N·m", stiffness: "N·m/rad",
  damping: "N·m·s/rad", si: "rad", siSpeed: "rad/s" };
const SLIDES: JointUnits = { position: [1e3, "mm"], small: [1e6, "µm"], speed: [1e3, "mm/s"], load: "N", stiffness: "N/m",
  damping: "N·s/m", si: "m", siSpeed: "m/s" };
export const unitsOf = (slides: boolean): JointUnits => (slides ? SLIDES : TURNS);

export const driveSlides = (d: Drive | null | undefined): boolean => d?.gearbox.travel_per_rev != null;

/** One joint of a model: how it moves and how far it may. */
export function jointOf(m: ModelDetail | null | undefined, name: string): Joint {
  const drive = m?.spec.drives[name];
  const known = m?.dynamics?.joints.find((j) => j.name === name);
  const slides = drive ? driveSlides(drive) : known?.type === "prismatic";
  const range = drive?.limits ?? (known?.limited ? known.range as [number, number] : null);
  return { name, slides, range };
}
/** The joints with a drive, in the order the simulation uses. */
export const drivenJoints = (m: ModelDetail | null | undefined): Joint[] => Object.keys(m?.spec.drives ?? {}).map((n) => jointOf(m, n));

/** A stretch of its travel to look at first: all of it, but no more than a quarter turn to either side. */
export function sweepRange(j: Joint | undefined): [number, number] {
  if (j?.slides) return j.range ?? [0, 0.2];
  if (!j?.range) return [-0.8, Math.PI / 2];
  const [lo, hi] = [Math.max(j.range[0], -Math.PI / 2), Math.min(j.range[1], Math.PI / 2)];
  return lo < hi ? [lo, hi] : j.range;
}

/** Rounded for an input box, so that 0.0061 m reads 6.1 mm and not 6.1000000000000005. */
export const shown = (value: number, k: number): number => Number((value * k).toPrecision(10));

/** Motor angle (rad) per rad or metre of the joint. */
export const outputRatio = (d: Drive): number => d.gearbox.ratio * (d.gearbox.travel_per_rev ? (2 * Math.PI) / d.gearbox.travel_per_rev : 1);

/** What a tolerance can change in a drive, with the unit its value needs. */
export function effectTargets(slides: boolean): { key: string; label: string; units: string[] }[] {
  const length = ["mm", "um", "m", "in"], angle = ["rad", "mrad", "arcmin", "deg"];
  const position = slides ? length : angle;
  return [
    { key: "backlash", label: "Backlash", units: position },
    ...(slides ? [
      { key: "lead_error", label: "Lead error (travel gained per travel)", units: ["mm/m", "um/m", "ppm", "um/mm", "%"] },
      { key: "periodic_error", label: "Periodic error, once per turn", units: length }] : []),
    { key: "stiffness", label: "Stiffness", units: [slides ? "N/m" : "N*m/rad"] },
    { key: "friction", label: "Friction", units: [slides ? "N" : "N*m"] },
    { key: "static_friction", label: "Breakaway friction", units: [slides ? "N" : "N*m"] },
    { key: "bearing_friction_arm", label: slides ? "Guide friction coefficient" : "Bearing friction arm", units: slides ? ["-"] : length },
    { key: "damping", label: "Viscous damping", units: [slides ? "N*s/m" : "N*m*s/rad"] },
    { key: "efficiency", label: "Efficiency", units: ["-"] },
    { key: "torque_scale", label: "Motor torque (share of the data sheet)", units: ["-"] },
    { key: "zero_offset", label: "Zero offset", units: position },
    { key: "radial_play", label: slides ? "Play of the guide" : "Radial play of the bearings", units: length },
    { key: "tilt_x", label: "Axis tilt about x", units: angle }, { key: "tilt_y", label: "Axis tilt about y", units: angle },
    { key: "offset_x", label: "Axis offset, X", units: length }, { key: "offset_y", label: "Axis offset, Y", units: length }, { key: "offset_z", label: "Axis offset, Z", units: length }];
}
