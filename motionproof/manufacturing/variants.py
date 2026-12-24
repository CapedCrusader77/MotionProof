"""Virtual as-manufactured variants.

``resolve_variant`` turns one sampled set of actual dimensions into the quantities the
assembly and the dynamics model need: fit clearances, mesh backlash, radial play, joint
misalignment and drive-train parameters. Each derived quantity records the modelling level
that produced it:

* ``A`` - regenerated parametric geometry (see ``motionproof.reference``),
* ``B`` - real features of imported CAD, moved and resized (``manufacturing.features`` for the
  joint axes they carry, ``cad.modify`` for the solids),
* ``C`` - reduced-order relation (documented formula, geometry not regenerated).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from motionproof.core.schema import Fit, MechanicalModelSpec
from motionproof.core.units import angle_factor, length_factor, ratio_factor
from motionproof.manufacturing.features import (
    AxisShift,
    RunningGap,
    feature_states,
    joint_shifts,
    running_gaps,
)
from motionproof.tolerances.sampling import design_value
from motionproof.transmissions.gears import StageResult, evaluate_stage

LENGTH_TARGETS = {"radial_play", "offset_x", "offset_y", "offset_z", "bearing_friction_arm"}
ANGLE_TARGETS = {"backlash", "tilt_x", "tilt_y", "zero_offset"}


def _target_factor(target: str, unit: str, slides: bool) -> float:
    """Converts a tolerance's unit to the SI unit of the joint parameter it acts on."""
    if slides:
        if target in ("backlash", "zero_offset", "periodic_error"):
            return length_factor(unit)
        if target == "lead_error":
            return ratio_factor(unit)
        if target == "bearing_friction_arm":  # a friction coefficient here
            return 1.0
    if target in LENGTH_TARGETS:
        return length_factor(unit)
    if target in ANGLE_TARGETS:
        return angle_factor(unit)
    return 1.0


@dataclass
class FitResult:
    fit: str
    shaft: float
    bore: float
    clearance: float  # diametral, in the fit's unit
    unit: str
    state: str  # clearance | interference | line
    violation: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class JointVariant:
    """Physical parameters of one driven joint for one manufactured variant (SI).

    A joint that slides has metres and newtons where one that turns has rad and N*m, and its
    ``ratio`` is motor rad per metre.
    """

    joint: str
    ratio: float
    backlash: float
    efficiency: float
    stiffness: float
    damping_ratio: float
    friction: float
    damping: float
    torque_scale: float = 1.0
    radial_play: float = 0.0  # diametral, m
    tilt_x: float = 0.0
    tilt_y: float = 0.0
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    zero_offset: float = 0.0
    # transmission-error harmonics: (amplitude at output rad, cycles per output rev, phase)
    te: list[tuple[float, float, float]] = field(default_factory=list)
    # breakaway friction at the output, N*m; None = same as ``friction`` (no Stribeck effect)
    static_friction: float | None = None
    # bearing friction per newton of radial load, m (friction coefficient x bore radius)
    bearing_friction_arm: float = 0.0
    # operating condition: supply voltage as a share of the motor's rated supply voltage
    voltage_scale: float = 1.0
    # sliding joints
    slides: bool = False
    lead_error: float = 0.0  # travel gained per travel, m/m
    periodic_error: float = 0.0  # amplitude, once per turn of the screw or pulley, m
    pitch: float = 0.0  # turns of the screw or pulley per travel, rad/m
    carriage_tilt: float = 0.0  # the carriage leaning in its play, about the tilt_x direction, rad

    def distortion(self, q: float) -> float:
        """What the transmission adds at motor position ``q`` (output units) to the ideal motion:
        transmission error, and for a joint that slides the errors of the screw or belt."""
        wave = sum(a * math.sin(c * q + ph) for a, c, ph in self.te)
        if not self.slides:
            return wave
        return wave + self.lead_error * q + self.periodic_error * math.sin(self.pitch * q)

@dataclass
class Variant:
    values: dict[str, float]
    joints: dict[str, JointVariant]
    fits: list[FitResult]
    stages: list[StageResult]
    out_of_spec: list[str]
    violations: list[dict[str, str]]
    levels: dict[str, str]
    # joints whose axis is carried by registered features of the parts
    axes: dict[str, AxisShift] = field(default_factory=dict)
    gaps: list[RunningGap] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "values": self.values,
            "joints": {k: _joint_dict(v) for k, v in self.joints.items()},
            "fits": [f.to_dict() for f in self.fits],
            "stages": [s.to_dict() for s in self.stages],
            "out_of_spec": self.out_of_spec,
            "violations": self.violations,
            "levels": self.levels,
        }
        if self.axes:  # records of models without them stay exactly as before
            d["axes"] = {k: a.to_dict() for k, a in self.axes.items()}
            d["running_gaps"] = [g.to_dict() for g in self.gaps]
        return d


def _joint_dict(jv: JointVariant) -> dict[str, Any]:
    d = asdict(jv)
    # keep the records of models without these options exactly as before
    if d["static_friction"] is None:
        del d["static_friction"]
    if d["bearing_friction_arm"] == 0.0:
        del d["bearing_friction_arm"]
    if d["voltage_scale"] == 1.0:
        del d["voltage_scale"]
    if not d["slides"]:
        for key in ("slides", "lead_error", "periodic_error", "pitch", "carriage_tilt"):
            del d[key]
    return d


def nominal_values(spec: MechanicalModelSpec) -> dict[str, float]:
    return {t.id: design_value(t) for t in spec.tolerances}


def evaluate_fit(fit: Fit, spec: MechanicalModelSpec, values: dict[str, float]) -> FitResult:
    ts, tb = spec.tolerance(fit.shaft), spec.tolerance(fit.bore)
    conv = length_factor(ts.unit) / length_factor(tb.unit)
    shaft = values[fit.shaft] * conv
    bore = values[fit.bore]
    clearance = bore - shaft
    eps = 1e-12
    state = "clearance" if clearance > eps else "interference" if clearance < -eps else "line"
    violation = None
    if fit.max_interference is not None and -clearance > fit.max_interference:
        violation = (f"interference {-clearance:.4g} {tb.unit} exceeds the allowed "
                     f"{fit.max_interference:.4g} {tb.unit}")
    if fit.min_clearance is not None and clearance < fit.min_clearance:
        violation = (f"clearance {clearance:.4g} {tb.unit} is below the required "
                     f"{fit.min_clearance:.4g} {tb.unit}")
    return FitResult(fit.id, shaft, bore, clearance, tb.unit, state, violation)


def fit_range(fit: Fit, spec: MechanicalModelSpec) -> dict[str, Any]:
    """Limit analysis of a fit from the specification limits (no sampling)."""
    ts, tb = spec.tolerance(fit.shaft), spec.tolerance(fit.bore)
    conv = length_factor(ts.unit) / length_factor(tb.unit)
    lo = tb.lower_limit - ts.upper_limit * conv
    hi = tb.upper_limit - ts.lower_limit * conv
    kind = "clearance" if lo >= 0 else "interference" if hi <= 0 else "transition"
    return {"fit": fit.id, "min_clearance": lo, "max_clearance": hi, "unit": tb.unit,
            "class": kind}


def resolve_variant(spec: MechanicalModelSpec, values: dict[str, float]) -> Variant:
    """Derive assembly and drive-train parameters from actual tolerance values."""
    missing = [t.id for t in spec.tolerances if t.id not in values]
    if missing:
        raise KeyError(f"variant is missing values for tolerances: {missing}")
    levels: dict[str, str] = {}
    violations: list[dict[str, str]] = []

    joints: dict[str, JointVariant] = {}
    for name, drive in spec.drives.items():
        g = drive.gearbox
        joints[name] = JointVariant(
            joint=name, ratio=g.output_ratio, backlash=g.backlash, efficiency=g.efficiency,
            stiffness=g.stiffness, damping_ratio=g.damping_ratio, friction=drive.friction,
            damping=drive.damping, static_friction=drive.static_friction,
            bearing_friction_arm=drive.bearing_friction_arm, slides=drive.slides,
            pitch=0.0 if g.travel_per_rev is None else 2.0 * math.pi / g.travel_per_rev,
        )

    # --- specification conformance ------------------------------------------------
    out_of_spec = [
        t.id for t in spec.tolerances
        if not (t.lower_limit - 1e-12 <= values[t.id] <= t.upper_limit + 1e-12)
    ]
    groups: dict[str, list[str]] = {}
    for t in spec.tolerances:
        if t.zone_group:
            groups.setdefault(t.zone_group, []).append(t.id)
    for group, ids in groups.items():
        tols = [spec.tolerance(i) for i in ids]
        radius = float(np.sqrt(sum((values[t.id] - t.nominal) ** 2 for t in tols)))
        if radius > max(t.upper for t in tols) + 1e-12:
            out_of_spec.append(f"zone:{group}")

    # --- fits ---------------------------------------------------------------------
    fits = [evaluate_fit(f, spec, values) for f in spec.fits]
    fit_by_id = {f.fit: f for f in fits}
    for f in fits:
        levels[f"fit.{f.fit}"] = "C"
        if f.violation:
            violations.append({"category": "fit", "subject": f.fit, "message": f.violation})

    # --- gear stages: backlash and transmission error ------------------------------
    stages = [evaluate_stage(s, spec, values) for s in spec.gear_stages]
    for name, jv in joints.items():
        mine = sorted(
            (s for s in spec.gear_stages if s.joint == name), key=lambda s: s.order
        )
        res = {r.stage: r for r in stages}
        # a screw or pulley behind the last stage turns its output angle into travel
        travel = spec.drives[name].gearbox.travel_per_rev
        per_rad = 1.0 if travel is None else travel / (2.0 * math.pi)
        for i, st in enumerate(mine):
            downstream = float(np.prod([s.ratio for s in mine[i + 1:]])) if mine[i + 1:] else 1.0
            r = res[st.id]
            jv.backlash += r.backlash_angle / downstream * per_rad
            if r.te_amplitude_input > 0:
                to_output = st.ratio * downstream / per_rad
                jv.te.append((r.te_amplitude_input / to_output, to_output, r.te_phase))
            levels[f"stage.{st.id}"] = "C"
            if r.binding:
                violations.append({
                    "category": "mesh_interference", "subject": st.id,
                    "message": f"mesh backlash reaches {r.min_mesh_backlash_mm * 1000:.1f} um "
                               "(negative: teeth bind) during a revolution",
                })

    # --- direct reduced-order effects ------------------------------------------------
    for e in spec.effects:
        if e.joint not in joints:
            raise KeyError(f"effect targets joint {e.joint!r}, which has no drive defined")
        tol = spec.tolerance(e.tolerance)
        jv = joints[e.joint]
        k = _target_factor(e.target, tol.unit, jv.slides)
        actual, dev = values[tol.id] * k, (values[tol.id] - tol.nominal) * k
        levels[f"{e.joint}.{e.target}"] = "C"
        if e.target.startswith("offset_"):
            idx = "xyz".index(e.target[-1])
            off = list(jv.offset)
            off[idx] = _apply(off[idx], e.mode, e.gain, actual, dev)
            jv.offset = (off[0], off[1], off[2])
        elif e.target == "static_friction":
            base = jv.static_friction if jv.static_friction is not None else jv.friction
            jv.static_friction = _apply(base, e.mode, e.gain, actual, dev)
        else:
            setattr(jv, e.target, _apply(getattr(jv, e.target), e.mode, e.gain, actual, dev))

    # --- radial support: play -> seating offset and tilt -------------------------------
    for rs in spec.radial_supports:
        if rs.joint not in joints:
            raise KeyError(f"radial support refers to joint {rs.joint!r} with no drive")
        jv = joints[rs.joint]
        play = jv.radial_play
        if rs.internal_clearance:
            t = spec.tolerance(rs.internal_clearance)
            play += max(values[t.id], 0.0) * length_factor(t.unit)
        for fit_id in rs.fits:
            f = fit_by_id[fit_id]
            play += max(f.clearance, 0.0) * length_factor(f.unit)
        jv.radial_play = play
        # worst-case seating: the shaft drops by half the play and the two bearing rows sit at
        # opposite extremes, tilting the axis by play / span.
        jv.offset = (jv.offset[0], jv.offset[1], jv.offset[2] - play / 2.0)
        if jv.slides:  # the carriage leans, but still travels along its guide
            jv.carriage_tilt += play / rs.bearing_span
        else:
            jv.tilt_y += play / rs.bearing_span
        levels[f"{rs.joint}.radial_play"] = "C"

    for jv in joints.values():
        if not 0 < jv.efficiency <= 1:
            violations.append({"category": "model", "subject": jv.joint,
                               "message": f"efficiency {jv.efficiency:.3f} is outside (0, 1]"})
            jv.efficiency = float(np.clip(jv.efficiency, 1e-3, 1.0))
        jv.backlash = max(jv.backlash, 0.0)
        jv.friction = max(jv.friction, 0.0)
        jv.bearing_friction_arm = max(jv.bearing_friction_arm, 0.0)
        if jv.static_friction is not None:
            jv.static_friction = max(jv.static_friction, jv.friction)
        jv.stiffness = max(jv.stiffness, 1e-6)

    # --- joints carried by real features of the parts ----------------------------------
    axes: dict[str, AxisShift] = {}
    gaps: list[RunningGap] = []
    if spec.joint_axes:
        states = feature_states(spec, values)
        axes = joint_shifts(spec, states)
        gaps = running_gaps(spec, states, {f.fit: f.clearance * length_factor(f.unit) * 1e3
                                           for f in fits})
        for name in axes:
            levels[f"{name}.axis"] = "B"
        for room in gaps:
            if room.clearance >= 0 and room.gap < 0:
                violations.append({
                    "category": "alignment", "subject": room.fit,
                    "message": f"the journal binds: its seat is {room.misalignment * 1e3:.1f} um "
                               f"off the joint axis, more than the {room.clearance / 2 * 1e3:.1f} "
                               "um of radial clearance"})

    return Variant({k: float(v) for k, v in values.items()}, joints, fits, stages,
                   out_of_spec, violations, levels, axes, gaps)


def _apply(current: float, mode: str, gain: float, actual: float, dev: float) -> float:
    if mode == "add":
        return current + gain * dev
    if mode == "set":
        return gain * actual
    return current * (1.0 + gain * dev)
