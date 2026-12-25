// Identifiers as an engineer would say them. Files and the API keep the ids; screens show names.

const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

const WHOLE: Record<string, string> = {
  "op.payload_mass": "payload", "op.speed_scale": "speed of the move", "op.supply_voltage_scale": "supply voltage",
  "op.temperature_change": "temperature", payload_mass: "payload", speed_scale: "speed of the move",
  supply_voltage_scale: "supply voltage", temperature_change: "temperature",
  F1_geometry_kinematics: "geometry and kinematics", F2_reduced_order_dynamics: "reduced-order dynamics",
};
const PARTS: [RegExp, string][] = [
  [/^op\./, ""], [/^[sS](\d+)_/, "stage $1 "], [/^stage(\d+)(?=_|$)/, "stage $1"], [/_sp$/, ", sun to planet"], [/_pr$/, ", planet to ring"],
  [/_d([xyz])$/, ", $1"], [/_([xyz])$/, ", $1"], [/_/g, " "],
];

/** "s2_backlash_pr" reads "stage 2 backlash, planet to ring". */
export const plainName = (id: string): string => WHOLE[id] ?? PARTS.reduce((s, [re, to]) => s.replace(re, to), id);
/** The same with a capital, for the start of a row or a label. */
export const nameOf = (id: string): string => sentence(plainName(id));

/** "point_to_point" and other words of the API, in sentence case. */
export const words = (key: string): string => sentence(key.replace(/_/g, " "));

const UNIT: Record<string, string> = { "N*m": "N·m", "N*m/rad": "N·m/rad", "N*m*s/rad": "N·m·s/rad", "N*s/m": "N·s/m", um: "µm", "um/m": "µm/m", "um/mm": "µm/mm", "1": "", "-": "" };
/** A unit of a model file with its proper signs. */
export const unitText = (u: string | null | undefined): string => (u == null ? "" : UNIT[u.trim()] ?? u.replace(/\^2/g, "²").replace(/\^3/g, "³"));
