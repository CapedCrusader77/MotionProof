"""What a task asks of every joint, how well a drive covers it, and a drive to start with.

``joint_loads`` moves the machine exactly along the commanded path and works out the torque (or
force) that takes, by inverse dynamics: gravity, inertia, the coupling between joints, springs of
the model and the payload. Nothing is integrated and nothing gives way, so the numbers belong to the
machine and the task, not to a motor.

``drive_check`` carries them through a drive train to the motor shaft, with the same friction and
losses as the simulation, and compares them with the motor. It also finds the range of gear ratios
with which that motor could do the task.

``suggest_drive`` makes up a drive that can move the joint. Its values are invented: they are marked
as assumed and serve to get a first result before data sheets are at hand.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import mujoco
import numpy as np

from motionproof.core.schema import JointDrive
from motionproof.manufacturing.variants import JointVariant
from motionproof.model import MechanicalModel, ModelError
from motionproof.simulation.couplings import (
    CouplingError,
    Couplings,
    couplings_only,
    independent_joints,
)
from motionproof.simulation.engine import apply_payload, machine
from motionproof.simulation.tasks import Plan, _Task, build_plan
from motionproof.transmissions.motor import stepper_torque_factor, torque_limit

SAMPLES = 1000  # points in time at which the path is evaluated
ONE_AXIS = (int(mujoco.mjtJoint.mjJNT_HINGE), int(mujoco.mjtJoint.mjJNT_SLIDE))
Array = np.ndarray[Any, np.dtype[np.float64]]


@dataclass
class JointLoads:
    """Time series of one joint along a task (SI: rad and N*m, or m and N)."""

    joint: str
    slides: bool
    time: Array
    position: Array
    speed: Array
    acceleration: Array
    load: Array     # what the drive has to exert on the joint, without friction
    inertia: Array  # what the joint feels of everything behind it, kg*m2 or kg

    def summary(self) -> dict[str, Any]:
        still = (np.abs(self.speed) < 1e-9) & (np.abs(self.acceleration) < 1e-6)
        return {
            "joint": self.joint, "slides": self.slides,
            "load_peak": float(np.abs(self.load).max()),
            "load_rms": _rms(self.load, self.time),
            "load_hold": float(np.abs(self.load[still]).max()) if still.any() else 0.0,
            "speed_peak": float(np.abs(self.speed).max()),
            "acceleration_peak": float(np.abs(self.acceleration).max()),
            "power_peak": float(np.abs(self.load * self.speed).max()),
            "inertia_min": float(self.inertia.min()), "inertia_max": float(self.inertia.max())}


def _rms(values: Array, time: Array) -> float:
    span = float(time[-1] - time[0])
    if span <= 0:
        return float(abs(values[0]))
    return math.sqrt(float(np.trapezoid(values**2, time)) / span)


def _joint_ids(model: MechanicalModel, joints: Sequence[str]) -> dict[str, int]:
    m = model.mj_model
    if m is None:
        raise ModelError("this model is geometry only: it has no joints to load")
    out = {}
    for name in joints:
        jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)
        if jid < 0:
            raise ModelError(f"joint {name!r} does not exist in the dynamics model")
        if int(m.jnt_type[jid]) not in ONE_AXIS:
            raise ModelError(f"joint {name!r} neither turns about an axis nor slides along one")
        out[name] = jid
    return out


def _times(plan: Plan) -> Array:
    """Evenly spaced, with every corner of the path; finer when a sine has to be resolved."""
    n = SAMPLES
    if plan.sines:
        n = max(n, int(min(20 * SAMPLES, 40 * plan.sines[-1].freq * plan.duration)))
    return np.unique(np.concatenate([np.linspace(0.0, plan.duration, n), plan.times]))


def _path(plan: Plan, time: Array) -> tuple[Array, Array, Array]:
    """Positions, speeds and accelerations; the last from differences of the exact speeds."""
    h = 1e-6 * max(plan.duration, 1.0)
    at = [plan.command(float(t)) for t in time]
    before = np.array([plan.command(float(t) - h)[1] for t in time])
    after = np.array([plan.command(float(t) + h)[1] for t in time])
    return (np.array([q for q, _ in at]), np.array([v for _, v in at]), (after - before) / (2 * h))


def _machine(model: MechanicalModel, joints: dict[str, int], payload: float) -> mujoco.MjModel:
    assert model.mj_model is not None
    m = machine(model.mj_model, model.spec)
    # the path is given: neither friction nor limits nor held joints act as constraints
    m.opt.disableflags |= int(mujoco.mjtDisableBit.mjDSBL_CONSTRAINT)
    for jid in joints.values():
        m.dof_armature[m.jnt_dofadr[jid]] = 0.0
        m.dof_damping[m.jnt_dofadr[jid]] = 0.0
    tip = model.spec.end_effector
    body = m.nbody - 1 if tip is None else mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, tip.body)
    apply_payload(m, body, payload, np.asarray(tip.offset if tip else (0.0, 0.0, 0.0), float))
    return m


def _linked(m: mujoco.MjModel, given: Sequence[int]) -> tuple[Couplings, mujoco.MjData]:
    """The couplings of the file, on a copy of the machine that has no other constraints."""
    tied = couplings_only(m)
    return Couplings(tied, given), mujoco.MjData(tied)


def _held(model: MechanicalModel, data: mujoco.MjData, m: mujoco.MjModel) -> None:
    for name, value in model.spec.held_joints.items():
        jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)
        if jid >= 0:
            data.qpos[m.jnt_qposadr[jid]] = value


def joint_loads(model: MechanicalModel, task: _Task, joints: Sequence[str] | None = None,
                ) -> dict[str, JointLoads]:
    """Loads along ``task`` for ``joints`` (default: the driven ones)."""
    names = list(joints if joints is not None else model.spec.drives)
    if not names:
        raise ModelError("no joint is driven: name the joints that the task moves")
    ids = _joint_ids(model, names)
    m = _machine(model, ids, task.payload_mass)
    plan = build_plan(task, names)
    time = _times(plan)
    q, v, a = _path(plan, time)
    data = mujoco.MjData(m)
    _held(model, data, m)
    qadr = m.jnt_qposadr[list(ids.values())]
    dadr = m.jnt_dofadr[list(ids.values())]
    load, inertia = np.zeros_like(q), np.zeros_like(q)
    full = np.zeros((m.nv, m.nv))
    given = [*dadr, *(int(m.jnt_dofadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, j)])
                      for j in model.spec.held_joints)]
    couplings, linked = _linked(m, given)
    linked.qpos[:] = data.qpos
    speeds, accelerations = _followers(m, couplings, linked, qadr, q, time)
    for i in range(len(time)):
        linked.qpos[qadr] = q[i]
        couplings.close(linked)
        data.qpos[:] = linked.qpos
        data.qvel[:], data.qacc[:] = speeds[i], accelerations[i]
        data.qvel[dadr], data.qacc[dadr] = v[i], a[i]
        mujoco.mj_inverse(m, data)
        through = couplings.share(linked, data.qfrc_inverse)
        load[i] = data.qfrc_inverse[dadr] - through[dadr]
        mujoco.mj_fullM(m, data, full)
        ways = [couplings.ride(linked, int(d)) for d in dadr]
        inertia[i] = [way @ full @ way for way in ways]
    return {name: JointLoads(name, int(m.jnt_type[jid]) == int(mujoco.mjtJoint.mjJNT_SLIDE), time,
                             q[:, k], v[:, k], a[:, k], load[:, k], inertia[:, k])
            for k, (name, jid) in enumerate(ids.items())}


def _followers(m: mujoco.MjModel, couplings: Couplings, data: mujoco.MjData, qadr: Array, q: Array,
               time: Array) -> tuple[Array, Array]:
    """Speeds and accelerations of the joints that follow the driven ones, from their positions."""
    still = np.zeros((len(time), m.nv))
    if not couplings.active or len(time) < 3:
        return still, still
    places = np.zeros((len(time), m.nq))
    for i in range(len(time)):
        data.qpos[qadr] = q[i]
        couplings.close(data)
        places[i] = data.qpos
    speeds = still.copy()
    hinges = [j for j in range(m.njnt) if int(m.jnt_type[j]) in ONE_AXIS]
    dofs, at = m.jnt_dofadr[hinges], m.jnt_qposadr[hinges]
    speeds[:, dofs] = np.gradient(places[:, at], time, axis=0, edge_order=2)
    return speeds, np.asarray(np.gradient(speeds, time, axis=0, edge_order=2))


def _through_gearbox(load: JointLoads, jv: JointVariant) -> Array:
    """Load on the gearbox: friction and the mesh loss (1 - eta)|tau| oppose the motion."""
    way = np.sign(np.where(np.abs(load.speed) < 1e-9, 0.0, load.speed))
    wanted = load.load + way * jv.friction + jv.damping * load.speed
    # at rest friction helps to hold; the drive is asked for the load itself
    eta = jv.efficiency
    return np.where(way == 0.0, wanted, np.where(wanted * way >= 0.0, wanted / eta,
                                                 wanted / (2.0 - eta)))


def drive_check(load: JointLoads, drive: JointDrive, jv: JointVariant) -> dict[str, Any]:
    """The motor's share of the work: torque, continuous torque, speed, inertia ratio, and the
    ratios with which it could do the task."""
    motor = drive.motor
    at_gearbox = _through_gearbox(load, jv)
    way = np.sign(load.speed)
    curve = torque_limit(motor, jv.torque_scale, jv.voltage_scale)
    stepper = drive.controller.kind == "stepper"

    def limit(speed: float) -> float:
        return curve(speed) * (stepper_torque_factor(motor, drive.controller.pole_pairs, speed)
                               if stepper else 1.0)

    ratio = jv.ratio  # motor rad per rad, or per metre

    def ask(n: float) -> tuple[Array, Array]:
        return (at_gearbox / n + motor.rotor_inertia * n * load.acceleration
                + way * motor.friction_torque, load.speed * n)

    def shares(n: float) -> tuple[float, float, float]:
        torque, speed = ask(n)
        there = np.array([limit(float(w)) for w in np.abs(speed)])
        with np.errstate(divide="ignore", invalid="ignore"):
            share = np.where(np.abs(torque) < 1e-12, 0.0, np.abs(torque) / there)
        # a servo that brakes is limited by the current alone, not by the torque-speed curve
        brakes = (torque * speed < 0.0) & (not stepper)
        full = max(motor.peak_torque * jv.torque_scale, limit(0.0))
        share = np.where(brakes, np.abs(torque) / full, share)
        return (float(np.max(share)),
                _rms(torque, load.time) / (motor.continuous_torque * jv.torque_scale),
                float(np.abs(speed).max()) / _top_speed(motor))

    torque, speed = ask(ratio)
    peak, steady, fast = shares(ratio)
    tried = ratio * np.geomspace(1 / 30, 30, 137)
    fits = [(n, s) for n in tried if max(s := shares(float(n))) <= 1.0]
    steps = drive.gearbox.ratio / ratio  # gear ratio per motor rad and output unit
    return {
        "torque_peak": float(np.abs(torque).max()), "torque_rms": _rms(torque, load.time),
        "speed_peak": float(np.abs(speed).max()),
        "torque_share": _finite(peak), "continuous_share": steady, "speed_share": fast,
        "inertia_ratio": float(load.inertia.max()) / (motor.rotor_inertia * ratio**2),
        "ratio": drive.gearbox.ratio,
        # an end that is None lies further off than a factor of 30
        "ratio_range": [None if fits[0][0] == tried[0] else float(fits[0][0] * steps),
                        None if fits[-1][0] == tried[-1] else float(fits[-1][0] * steps)]
        if fits else None,
        # the largest share decides how close a ratio is to its limit
        "ratio_best": float(min(fits, key=lambda f: max(f[1]))[0] * steps) if fits else None}


def _top_speed(motor: Any) -> float:
    return float(motor.torque_speed[-1][0] if motor.torque_speed else motor.max_speed)


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


def requirements(model: MechanicalModel, task: _Task, joints: Sequence[str] | None = None,
                 ) -> dict[str, Any]:
    """Loads of the joints and, where a drive is defined, how well it covers them."""
    found = joint_loads(model, task, joints)
    drives = model.spec.drives
    variant = model.nominal_variant() if any(n in drives for n in found) else None
    rows = []
    for name, load in found.items():
        row = load.summary()
        if name in drives and variant is not None:
            row["drive"] = drive_check(load, drives[name], variant.joints[name])
        rows.append(row)
    return {"joints": rows, "payload_mass": task.payload_mass,
            "assumptions": ["the joints follow the command exactly; the links are rigid",
                            "joints without a drive stay where they are",
                            "nominal dimensions, no backlash, no joint limits",
                            "friction and mesh loss of the drives as in the simulation"]}


# ---------------------------------------------------------------- a drive to start with

RATIOS = (1, 2, 3, 5, 7, 10, 15, 20, 30, 50, 80, 100, 120, 160)
LEADS = (0.002, 0.005, 0.01, 0.02, 0.04, 0.1)
SHAFT_SPEED = 300.0  # rad/s, about 2900 rpm
POSES = 200
PAYLOAD = 0.2  # kg at the reported point, as in the tasks the web app starts with
DAMPING = 0.1


def undriven(model: MechanicalModel) -> list[str]:
    """Joints to drive or hold so that none is left loose. A joint that follows another one (a
    mimic joint, the passive joints of a linkage) is not among them."""
    m, names = model.mj_model, model.joint_names()
    if m is None:
        raise ModelError("this model is geometry only: it has no joints to drive")
    given = [i for i, name in enumerate(names)
             if name in model.spec.drives or name in model.spec.held_joints]
    return [str(names[j]) for j in independent_joints(m, given)
            if names[j] and int(m.jnt_type[j]) in ONE_AXIS]


def _worst(model: MechanicalModel, joint: str) -> tuple[float, float, float]:
    """Largest load at rest, smallest and largest inertia of ``joint`` over the workspace."""
    m0 = model.mj_model
    assert m0 is not None
    moving = {name: jid for jid, name in enumerate(model.joint_names())
              if int(m0.jnt_type[jid]) in ONE_AXIS
              and (name == joint or name not in model.spec.held_joints)}
    held = [m0.joint(j).id for j in model.spec.held_joints if j != joint]
    m = _machine(model, moving, PAYLOAD)
    data = mujoco.MjData(m)
    _held(model, data, m)
    rng = np.random.default_rng(0)
    low, high = [], []
    for jid in moving.values():
        wide = (0.0, 0.0) if m.jnt_type[jid] == mujoco.mjtJoint.mjJNT_SLIDE else (-math.pi, math.pi)
        lo, hi = m.jnt_range[jid] if m.jnt_limited[jid] else wide
        low.append(lo)
        high.append(hi)
    # joints that others move along are not ours to place
    placed = [moving[joint], *(j for j in independent_joints(m, [moving[joint], *held])
                               if j in moving.values())]
    picked = [list(moving.values()).index(jid) for jid in placed]
    low, high = [low[i] for i in picked], [high[i] for i in picked]
    qadr = m.jnt_qposadr[placed]
    couplings, linked = _linked(m, [int(d) for d in m.jnt_dofadr[[*placed, *held]]])
    linked.qpos[:] = data.qpos
    dof = int(m.jnt_dofadr[moving[joint]])
    full = np.zeros((m.nv, m.nv))
    load, light, heavy = 0.0, math.inf, 0.0
    # closing a linkage takes many small steps per pose
    for _ in range(POSES // 4 if couplings.active else POSES):
        linked.qpos[qadr] = rng.uniform(low, high)
        try:
            couplings.close(linked)
        except CouplingError:  # not every pose can be reached
            continue
        data.qpos[:] = linked.qpos
        mujoco.mj_inverse(m, data)
        through = couplings.share(linked, data.qfrc_inverse)
        load = max(load, abs(float(data.qfrc_inverse[dof] - through[dof])))
        mujoco.mj_fullM(m, data, full)
        way = couplings.ride(linked, dof)
        light, heavy = min(light, float(way @ full @ way)), max(heavy, float(way @ full @ way))
    return load, light, heavy


def _round(value: float, digits: int = 2) -> float:
    return float(f"{value:.{digits}g}")


def suggest_drive(model: MechanicalModel, joint: str) -> dict[str, Any]:
    """An invented drive that can hold and move ``joint`` anywhere in its travel.

    Peak load: the limit stated in the model file when that holds the joint (and is no fantasy),
    otherwise 1.5 times what gravity and a brisk move need. The remaining values follow from common
    proportions of servo drives: 300 rad/s at the motor, a rotor of 3e-5 kg*m2 per N*m, 3 mrad (or
    20 um) of windup at the peak load, but no stiffer than a light link allows at the model's time
    step.
    """
    jid = _joint_ids(model, [joint])[joint]
    m = model.mj_model
    assert m is not None
    slides = int(m.jnt_type[jid]) == int(mujoco.mjtJoint.mjJNT_SLIDE)
    known = (model.inventory.get("dynamics") or {}).get("joints", [])
    stated: dict[str, Any] = next((j for j in known if j["name"] == joint), {})
    limits = [float(v) for v in m.jnt_range[jid]] if m.jnt_limited[jid] else None
    travel = min(limits[1] - limits[0] if limits else math.inf, 0.5 if slides else math.pi / 2)
    # a smooth move over that travel in one second, unless the file states a speed
    speed = float(stated.get("velocity") or 0.0)
    if not 0.0 < speed < (5.0 if slides else 50.0):  # some files state 10 000 rad/s
        speed = 1.875 * travel
    acceleration = 1.64 * speed**2 / max(travel, 1e-9)
    gravity, light, inertia = _worst(model, joint)
    need = gravity + inertia * acceleration
    effort = float(stated.get("effort") or 0.0)
    from_file = gravity < effort < (1e5 if slides else 5e3)
    peak = effort if from_file else max(1.5 * need, 1e-3)
    unit = "N" if slides else "N*m"
    why = (f"the {effort:.3g} {unit} the model file allows" if from_file else
           f"1.5 times the {need:.3g} {unit} that its weight, {PAYLOAD:g} kg at the tool and a "
           "brisk move need")
    efficiency = 0.9
    if slides:
        lead = next((p for p in LEADS if speed / p * 2 * math.pi <= SHAFT_SPEED), LEADS[-1])
        ratio, n = 1.0, 2 * math.pi / lead
    else:
        ratio = float(max((r for r in RATIOS if r * speed <= SHAFT_SPEED), default=1))
        lead, n = None, ratio
    windup = 2e-5 if slides else 3e-3
    steady = max(peak / 2.5, 1.1 * gravity) / n / efficiency
    rotor = max(3e-5 * steady, 1e-7)
    # rotor and link swing on the spring: the step has to resolve that, and its damping
    ease, geared = 1 / light + 1 / (rotor * n * n), rotor * n * n
    rate = 0.6 / model.spec.simulation.timestep
    follows = min(rate**2 / ease, (rate / ease / (2 * DAMPING)) ** 2 / geared)
    stiffness = max(min(peak / windup, follows), 1.5 * need / windup)
    torque = peak / n / efficiency + rotor * n * min(acceleration, peak / max(inertia, 1e-9))
    source = f"placeholder sized for {why} - replace with data sheet values"
    return {
        "motor": {"model": None, "continuous_torque": _round(steady),
                  "peak_torque": _round(max(torque, steady), 3),
                  "max_speed": _round(1.25 * max(speed * n, 1.0)), "torque_speed": [],
                  "rotor_inertia": _round(rotor), "friction_torque": 0.0, "source": source,
                  "confidence": "assumed"},
        "gearbox": {"ratio": ratio, **({"travel_per_rev": lead} if lead else {}),
                    "efficiency": efficiency, "backlash": 0.0,
                    "stiffness": _round(stiffness),
                    "damping_ratio": DAMPING, "source": source, "confidence": "assumed"},
        "controller": {"bandwidth": 40.0}, "friction": 0.0, "damping": 0.0}
