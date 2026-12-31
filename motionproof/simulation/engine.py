"""Task-level dynamics of a geared mechanism (Fidelity 2, reduced order).

MuJoCo integrates the rigid multibody system. Each driven joint gets a drive train that is
integrated alongside it:

    motor rotor (output-referred angle th_r, inertia J_m * N^2)
        -- backlash dead band (half-width b/2) + torsional spring k + damper c --
    link joint (MuJoCo DOF, angle th_o)

    gap  = th_r + TE(th_r) + zero_offset - th_o
    s    = gap - clip(gap, -b/2, +b/2)            # engaged deflection, 0 inside the dead band
    tau_c = k*s + c*(w_r - w_o) while engaged (never pulling across the gap)

Gearbox losses are a load-dependent mesh friction ``(1 - eta) * |tau_c|`` opposing output
motion (solved implicitly as a MuJoCo friction-loss constraint, so it also produces stiction):
a driving gearbox delivers ``eta * tau_c``. The motor is position-controlled on
the *motor* side (PD plus load feedforward, limited by the torque-speed curve): lost motion
in the gearbox is therefore not corrected, as on a real stepper or a servo with a motor-side
encoder.

A joint that slides (a screw, belt or rack axis) works the same way with metres and newtons in
place of rad and N*m: th_r is then the travel the motor has asked for, and the gear ratio is in
motor rad per metre. Its figures carry their own metric names, so that a length and an angle are
never added up or compared.

No tooth contact is resolved, and parts never touch: collision shapes of an imported file are
ignored, and so are its actuators, gravity compensation and the armature of driven joints. See
docs/backlash-modelling.md for derivation and validation.
"""

from __future__ import annotations

import copy
import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import mujoco
import numpy as np
from scipy import linalg

from motionproof.core.schema import MechanicalModelSpec
from motionproof.core.transforms import (
    axis_angle_matrix,
    axis_frame,
    matrix_to_quat,
    normalize,
    quat_multiply,
    quat_to_matrix,
)
from motionproof.manufacturing.features import AxisShift, rotation_matrix
from motionproof.manufacturing.variants import JointVariant, Variant
from motionproof.simulation.couplings import (
    CouplingError,
    Couplings,
    fighting,
    loose_joints,
)
from motionproof.simulation.tasks import Plan, _Task, build_plan
from motionproof.transmissions.motor import (
    stepper_current_lag,
    stepper_torque_factor,
    torque_limit,
)

MAX_TRACE = 400
# Explicit integration of the drive train is unstable once (gain x step / inertia) or
# (frequency x step) reaches 2. Below STEP_LIMIT nothing is changed; above it the control loop is
# solved implicitly and the step is cut until the rotor-on-gearbox mode is at STEP_TARGET.
STEP_LIMIT = 1.5
STEP_TARGET = 0.75
# A sliding joint is stiffer (a screw: 10 to 100 N/um) and judged in micrometres, where friction
# windup counts. It is only right while the step resolves the carriage on the screw's stiffness;
# the damper just has to stay clear of its stability limit of 2. Lost motion of 36 reversals (mass
# 0.6 to 40 kg, damping ratio 0.05 to 0.6) against the converged value, in shares of 2 fc / k:
# median 2 %, at most 21 % below these limits; 6 to 70 % (median) at a spring step above 1.
SLIDE_SPRING_STEP = 0.7
SLIDE_DAMPER_STEP = 1.3
MAX_REFINEMENT = 100
# These limits hold for the motion of rotor against link. Under a heavy load that friction holds
# still, the solution comes loose from a spring step of 0.97 on (map of 896 runs: stiffness,
# damping ratio 0.02 to 0.6, payload up to 1 kg on a 0.3 kg arm). Such a run is found out by its
# energy or by MuJoCo, and is then done again with a step this many times finer.
SECOND_TRY = 5
# Share of its energy that a run may gain without a motor. Of all runs of the test suite none gains
# more than 0.001; a solution that came loose gains many times what it had.
ENERGY_GAIN = 0.05
# Impedance of the couplings of an over-constrained linkage (others: 0.999, see Couplings.give).
# Costs 0.1 um; at 0.999 a linkage tilted by 5 mrad needed twice the torque it should.
GIVING = 0.97
PATH_POSES = 17  # poses per move at which the modes of several joints in series are worked out
JOINT_TRACE = ("q_cmd", "q_motor", "q_out", "w_out", "acc_out", "tau_motor", "tau_out",
               "tau_available", "tracking_error")


@dataclass(frozen=True)
class Scale:
    """What counts as 'practically at rest', for a joint that turns (rad) or slides (m)."""

    vel_smooth: float    # 1/s, sign smoothing used when reporting friction
    held_band: float     # half-width of the range that locks an ideally held joint
    stick_speed: float   # 1/s: below this an output whose net load is within friction sticks


TURNS = Scale(vel_smooth=0.01, held_band=1e-7, stick_speed=1e-3)
SLIDES = Scale(vel_smooth=1e-3, held_band=1e-8, stick_speed=1e-4)
ROTOR_SMOOTH = 0.05        # rad/s (output-referred), smoothing of motor friction
MOTOR_SMOOTH = 1.0         # rad/s at the motor shaft, the same for a joint that slides


class SimulationError(RuntimeError):
    pass


@dataclass
class SimResult:
    valid: bool
    metrics: dict[str, float]
    measurements: list[dict[str, Any]]
    trace: dict[str, list[float]] = field(default_factory=dict)
    message: str = ""
    joints: dict[str, str] = field(default_factory=dict)  # driven joints: revolute | prismatic
    focus: str = ""  # the joint whose columns the trace shows first
    loose: bool = False  # the numerical solution diverged; a finer time step may hold it

    def to_dict(self, with_trace: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {"valid": self.valid, "metrics": self.metrics,
                             "measurements": self.measurements, "message": self.message}
        if with_trace:
            d |= {"joints": self.joints, "focus": self.focus}
            d["trace"] = self.trace
        return d


def apply_joint_geometry(model: mujoco.MjModel, joint_id: int, tilt_x: float, tilt_y: float,
                         offset: tuple[float, float, float]) -> None:
    """Misalign a joint: rotate its child body about the joint anchor and shift it.

    ``tilt_x`` rotates about e1 = axis x up (horizontal for a horizontal axis) and ``tilt_y``
    about e2 = axis x e1; both are perpendicular to the joint axis. ``offset`` is expressed in
    the parent frame. This is a kinematic (Level C) representation of the misalignment.
    """
    body = int(model.jnt_bodyid[joint_id])
    r_body = quat_to_matrix(model.body_quat[body])
    anchor = model.body_pos[body] + r_body @ model.jnt_pos[joint_id]
    axis = normalize(r_body @ model.jnt_axis[joint_id])
    e1, e2 = axis_frame(axis)
    rot = axis_angle_matrix(e2, tilt_y) @ axis_angle_matrix(e1, tilt_x)
    model.body_pos[body] = anchor + rot @ (model.body_pos[body] - anchor) + np.asarray(offset)
    model.body_quat[body] = quat_multiply(matrix_to_quat(rot), model.body_quat[body])


def apply_carriage_tilt(model: mujoco.MjModel, joint_id: int, angle: float) -> None:
    """Lean a sliding part in its guide without turning its travel.

    About e1, as ``tilt_x``: for a horizontal axis this is the vertical plane, the way a carriage
    tips in its play under its own weight."""
    if angle == 0.0:
        return
    body = int(model.jnt_bodyid[joint_id])
    travel = quat_to_matrix(model.body_quat[body]) @ model.jnt_axis[joint_id]
    apply_joint_geometry(model, joint_id, angle, 0.0, (0.0, 0.0, 0.0))
    model.jnt_axis[joint_id] = quat_to_matrix(model.body_quat[body]).T @ travel


def apply_axis_shift(model: mujoco.MjModel, joint_id: int, shift: AxisShift) -> None:
    """Move a joint axis to where the features that carry it really are (Level B).

    The parent's seats move the axis in the parent, and the moving part goes with it. A journal
    that is off centre is off centre in the moving part: the part then turns about the journal's
    real axis, so its error turns with the joint instead of staying put.
    """
    body = int(model.jnt_bodyid[joint_id])
    pos = np.array(model.body_pos[body], dtype=float)
    rot = quat_to_matrix(model.body_quat[body])
    quat = np.array(model.body_quat[body], dtype=float)
    if shift.seat is not None:
        point, offset, rotation = shift.seat
        r = rotation_matrix(rotation)
        pos = point + r @ (pos - point) + offset
        rot, quat = r @ rot, quat_multiply(matrix_to_quat(r), quat)
    if shift.journal is not None:
        point, offset, rotation = shift.journal
        r = rotation_matrix(rotation)
        model.jnt_pos[joint_id] = point + r @ (model.jnt_pos[joint_id] - point) + offset
        model.jnt_axis[joint_id] = r @ model.jnt_axis[joint_id]
        # put the journal's real axis back onto the seat's
        pos = pos + rot @ (point - r.T @ (point + offset))
        quat = quat_multiply(quat, matrix_to_quat(r.T))
    model.body_pos[body] = pos
    model.body_quat[body] = quat


def apply_axes(model: mujoco.MjModel, variant: Variant) -> None:
    """Move every joint axis that is carried by features of the parts (see AxisShift)."""
    for name, shift in variant.axes.items():
        jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
        if jid < 0:
            raise SimulationError(f"joint axis {name!r} does not exist in the dynamics model")
        apply_axis_shift(model, jid, shift)


def apply_payload(model: mujoco.MjModel, body: int, mass: float, position: np.ndarray) -> None:
    """Add a point mass rigidly to ``body`` at ``position`` (body frame)."""
    if mass <= 0:
        return
    m0 = float(model.body_mass[body])
    c0 = model.body_ipos[body].copy()
    r0 = quat_to_matrix(model.body_iquat[body])
    i0 = r0 @ np.diag(model.body_inertia[body]) @ r0.T
    total = m0 + mass
    com = (m0 * c0 + mass * position) / total

    def shift(inertia: np.ndarray, m: float, d: np.ndarray) -> np.ndarray:
        return inertia + m * (float(d @ d) * np.eye(3) - np.outer(d, d))

    inertia = shift(i0, m0, c0 - com) + shift(np.zeros((3, 3)), mass, position - com)
    w, v = np.linalg.eigh(inertia)
    if np.linalg.det(v) < 0:
        v[:, 2] = -v[:, 2]
    model.body_mass[body] = total
    model.body_ipos[body] = com
    model.body_inertia[body] = np.maximum(w, 1e-12)
    model.body_iquat[body] = matrix_to_quat(v)


def machine(nominal: mujoco.MjModel, spec: MechanicalModelSpec) -> mujoco.MjModel:
    """A copy of the model file's machine that only the drives of ``spec`` move and carry."""
    model = copy.copy(nominal)
    model.opt.gravity[:] = spec.simulation.gravity
    # Parts do not touch each other here: the shapes of a URDF or MJCF file usually overlap
    # around the joints, and MuJoCo would push them apart with tens of kN.
    # What moves the joints are the drives of the model, not actuators of the file: at zero
    # control a position actuator pulls its joint to zero. For the same reason nothing else may
    # carry the weight, and the rotor is not counted twice (as the file's armature and the
    # motor's own inertia).
    # Any other switch of the file is put back: friction and held joints are constraints that
    # a <flag> could have turned off.
    model.opt.disableflags = int(mujoco.mjtDisableBit.mjDSBL_CONTACT
                                 | mujoco.mjtDisableBit.mjDSBL_ACTUATION)
    model.opt.enableflags = 0
    if model.opt.integrator == mujoco.mjtIntegrator.mjINT_RK4:  # evaluates a step four times,
        model.opt.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST  # the drive only once
    model.body_gravcomp[:] = 0.0
    return model


def joint_load(data: mujoco.MjData, dof: int) -> float:
    """Torque (or force) gravity, motion and joint springs exert on a joint."""
    return float(data.qfrc_spring[dof] - data.qfrc_bias[dof])


class _Drive:
    """Run-time state of one drive train."""

    def __init__(self, name: str, jv: JointVariant, spec: MechanicalModelSpec,
                 model: mujoco.MjModel, link_inertia: float):
        drive = spec.drives[name]
        self.name = name
        self.jv = jv
        self.motor = drive.motor
        self.jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
        if self.jid < 0:
            raise SimulationError(f"drive joint {name!r} does not exist in the dynamics model")
        self.qadr = int(model.jnt_qposadr[self.jid])
        self.dadr = int(model.jnt_dofadr[self.jid])
        self.sprung = bool(np.any(model.jnt_stiffness[self.jid] != 0))
        n = jv.ratio
        self.n = n
        self.slides = jv.slides
        self.scale = SLIDES if jv.slides else TURNS
        self.rotor_smooth = MOTOR_SMOOTH / n if jv.slides else ROTOR_SMOOTH
        self.distorts = bool(jv.te) or jv.lead_error != 0.0 or jv.periodic_error != 0.0
        self.j_rotor = self.motor.rotor_inertia * n * n
        self.k = jv.stiffness
        self.c = 2.0 * jv.damping_ratio * math.sqrt(self.k * self.j_rotor)
        self.half = jv.backlash / 2.0
        self.link_inertia = link_inertia
        j_total = self.j_rotor + link_inertia
        ctl = drive.controller
        w = ctl.bandwidth
        self.kp = ctl.kp if ctl.kp is not None else j_total * w * w
        self.kd = ctl.kd if ctl.kd is not None else 1.8 * j_total * w
        # friction: Coulomb level fc, breakaway level fs >= fc, Stribeck speed vs
        self.fc = jv.friction
        self.fs = max(jv.static_friction, jv.friction) if jv.static_friction is not None \
            else jv.friction
        self.stribeck = self.fs > self.fc
        self.vs = drive.stribeck_velocity
        # position sensing: which shaft is measured and the output-referred quantum
        self.stepper = ctl.kind == "stepper"
        self.output_feedback = ctl.feedback == "output" and not self.stepper
        counts = ctl.encoder_counts
        # (a linear scale on a sliding output has counts per metre)
        turn = 1.0 if self.slides and self.output_feedback else 2.0 * math.pi
        self.quantum = 0.0 if counts is None else (
            turn / counts if self.output_feedback else turn / (counts * n))
        # stepper: electrical angle per output-referred rotor angle, magnetic stiffness, damping
        self.elec = float(ctl.pole_pairs) * n
        self.pole_pairs = ctl.pole_pairs
        k_mag = self.motor.peak_torque * jv.torque_scale * n * self.elec
        self.c_step = 2.0 * ctl.stepper_damping_ratio * math.sqrt(k_mag * self.j_rotor)
        self.detent = ctl.detent_torque * n  # output-referred; rotor angle 0 sits on a detent
        # driver resolution: the field moves in microsteps of a quarter electrical period / m
        self.microstep = 0.0 if ctl.microsteps is None else \
            0.5 * math.pi / (self.elec * ctl.microsteps)
        # The magnetic spring is stiff against the small rotor inertia: integrate the rotor in
        # sub-steps so that omega * h stays well inside the explicit stability limit.
        k_stepper = k_mag + 4.0 * self.elec * self.detent
        omega = math.sqrt(k_stepper / self.j_rotor)
        self.substeps = max(1, math.ceil(omega * float(model.opt.timestep) / 0.3)) \
            if self.stepper else 1
        self.load_angle_max = 0.0
        self.last_load_angle = 0.0  # field - rotor, electrical rad, wrapped
        self.k_outer = ctl.outer_bandwidth if ctl.outer_bandwidth is not None else w / 5.0
        self.trim = 0.0  # set-point correction from the output loop, rad
        self.sum_tau2 = 0.0  # shaft torque squared, summed over steps
        self.tau_peak = 0.0
        # a stepper's driver keeps the phase current up whatever the load is: the torque that this
        # current could give, squared and summed, and its greatest value
        self.sum_field2 = 0.0
        self.field_peak = 0.0
        self.heat_before = 0.0  # sum_heat2 at the last point of the trace
        self.speed_peak = 0.0  # output-referred rotor speed, rad/s
        self.motor_friction = self.motor.friction_torque * n
        self.available = torque_limit(self.motor, jv.torque_scale, jv.voltage_scale)
        self.brake = max(self.motor.peak_torque * jv.torque_scale, self.available(0.0)) * n
        self.saturated = 0  # steps at the torque limit
        self.work = 0.0  # what the motor has put in, J
        self.max_acc = 0.0
        self.max_vel = 0.0
        self.max_gap = 0.0  # largest deflection of the transmission, backlash included
        self.max_err = 0.0  # tracking error while the command moves
        self.sum_err2 = 0.0
        self.moving = 0
        self.trace: dict[str, list[float]] = {}
        # load-dependent bearing friction from the joint's radial reaction force
        self.bearing_arm = jv.bearing_friction_arm  # per variant: a tolerance can drive it
        self.body = int(model.jnt_bodyid[self.jid])
        self.radial_max = 0.0
        # end stops
        self.limits = drive.limits
        self.stop_contact = False
        self.stop_hits = 0
        self.stop_speed = 0.0
        self.th_r = 0.0
        self.w_r = 0.0
        # static friction: while stuck the joint is held by a narrow range (see Engine._run)
        self.stuck = False
        self.free_limit = (int(model.jnt_limited[self.jid]), model.jnt_range[self.jid].copy(),
                           model.jnt_solref[self.jid].copy(), model.jnt_solimp[self.jid].copy())

        # a light rotor under a loop sized for the whole joint: see STEP_LIMIT
        dt = float(model.opt.timestep)
        self.implicit = not self.stepper and max(
            self.kd * dt / self.j_rotor,
            math.sqrt(max(self.kp, 0.0) / self.j_rotor) * dt) > STEP_LIMIT
        light = 1.0 / self.j_rotor + 1.0 / max(link_inertia, 1e-12)
        self.spring_step = math.sqrt(self.k * light) * dt
        self.damper_step = self.c * light * dt

    @property
    def sum_heat2(self) -> float:
        """Squared torque that the winding current stands for, summed over steps."""
        return self.sum_field2 if self.stepper else self.sum_tau2

    @property
    def mode_step(self) -> float:
        """Step times rate of the fastest motion of rotor against link."""
        return max(self.spring_step, self.damper_step)

    def refinement(self) -> int:
        """How many times shorter the time step must be for this drive."""
        if self.slides:
            return max(1, math.ceil(self.spring_step / SLIDE_SPRING_STEP),
                       math.ceil(self.damper_step / SLIDE_DAMPER_STEP))
        return math.ceil(self.mode_step / STEP_TARGET) if self.mode_step > STEP_LIMIT else 1

    def te(self, th_r: float) -> float:
        return self.jv.distortion(th_r)

    def sense(self, angle: float) -> float:
        """Position as the encoder reports it (quantised when a resolution is given)."""
        q = self.quantum
        return angle if q == 0.0 else q * math.floor(angle / q + 0.5)

    def place_field(self, angle: float) -> float:
        """Stepper field angle the driver can produce for a commanded angle (microsteps)."""
        m = self.microstep
        return angle if m == 0.0 else m * math.floor(angle / m + 0.5)

    def kinetic_friction(self, w_o: float) -> float:
        """Friction level while sliding: Stribeck fall from fs to fc."""
        if not self.stribeck:
            return self.fc
        return self.fc + (self.fs - self.fc) * math.exp(-(w_o / self.vs) ** 2)


class _Audit:
    """Energy that no motor supplied. Every loss of the machine takes energy out, so what links,
    rotors and springs hold can never exceed what they held at first plus the work of the motors.
    A solution that comes loose does: it gains energy from nothing."""

    def __init__(self, model: mujoco.MjModel, data: mujoco.MjData, drives: list[_Drive], dt: float,
                 steps: int) -> None:
        self.model, self.data, self.drives, self.dt = model, data, drives, dt
        self.every = max(1, steps // 60)
        self.start = self._held()
        self.excess = 0.0
        # what counts as much: at least the energy of a gearbox wound up by its motor
        self.scale = sum(0.5 * r.brake**2 / r.k for r in drives)

    def _held(self) -> float:
        m, d = self.model, self.data
        mujoco.mj_energyPos(m, d)
        mujoco.mj_energyVel(m, d)
        total = float(d.energy[0] + d.energy[1])
        self.moving = float(d.energy[1])
        for r in self.drives:
            gap = r.th_r + r.te(r.th_r) + r.jv.zero_offset - float(d.qpos[r.qadr])
            s = max(abs(gap) - r.half, 0.0)
            total += 0.5 * r.j_rotor * r.w_r * r.w_r + 0.5 * r.k * s * s
            self.moving += 0.5 * r.j_rotor * r.w_r * r.w_r + 0.5 * r.k * s * s
        return total

    def look(self) -> None:
        work = sum(r.work for r in self.drives)
        self.excess = max(self.excess, self._held() - self.start - work)
        self.scale = max(self.scale, abs(work), self.moving)

    def gained(self) -> float:
        """Energy from nowhere as a share of the largest energy that was in motion."""
        return self.excess / self.scale if self.scale > 0 else 0.0


class Engine:
    """Simulates tasks for one mechanical model. Reusable across variants."""

    def __init__(self, spec: MechanicalModelSpec, model: mujoco.MjModel):
        self.spec = spec
        self.nominal = model
        self.driven = list(spec.drives)
        if not self.driven:
            raise SimulationError("the model defines no drives: nothing can be actuated")
        for name in [*self.driven, *spec.held_joints]:
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            if jid < 0:
                raise SimulationError(f"joint {name!r} does not exist in the dynamics model")
            kind = int(model.jnt_type[jid])
            if kind not in (int(mujoco.mjtJoint.mjJNT_HINGE), int(mujoco.mjtJoint.mjJNT_SLIDE)):
                raise SimulationError(f"joint {name!r}: only revolute and prismatic joints can be "
                                      "driven or held")
            drive = spec.drives.get(name)
            if drive is not None and drive.slides != (kind == int(mujoco.mjtJoint.mjJNT_SLIDE)):
                raise SimulationError(
                    f"joint {name!r} turns, but its gearbox has a travel_per_rev, which is for "
                    "sliding joints" if drive.slides else
                    f"joint {name!r} slides: its gearbox needs travel_per_rev, the metres of "
                    "travel per turn (the lead of a screw, the belt a pulley moves per turn)")
        for ja in spec.joint_axes:
            if mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, ja.joint) < 0:
                raise SimulationError(f"joint axis {ja.joint!r} does not exist in the dynamics "
                                      "model")
        ee = spec.end_effector
        if ee is None:
            raise SimulationError("the model has no end effector defined")
        self.ee_body = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, ee.body)
        if self.ee_body < 0:
            raise SimulationError(f"end-effector body {ee.body!r} does not exist")
        self.ee_offset = np.asarray(ee.offset, dtype=float)
        self._ref_data = mujoco.MjData(model)
        self.given = [int(model.jnt_dofadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, j)])
                      for j in [*self.driven, *spec.held_joints]]
        self._rigid = rigid = machine(model, spec)
        own = [mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, j)
               for j in [*self.driven, *spec.held_joints]]
        self.loose, self.fighting = loose_joints(rigid, own), fighting(rigid, own)

    # ------------------------------------------------------------------ helpers

    def _ee(self, data: mujoco.MjData) -> np.ndarray:
        return np.asarray(data.xpos[self.ee_body]
                          + data.xmat[self.ee_body].reshape(3, 3) @ self.ee_offset,
                          dtype=float)

    def reference_ee(self, pose: dict[str, float]) -> np.ndarray:
        """End-effector position of the nominal design at a commanded pose."""
        return self.reference_tool(pose)[0]

    def reference_tool(self, pose: dict[str, float], couplings: Couplings | None = None
                       ) -> tuple[np.ndarray, np.ndarray]:
        """Position and rotation matrix of the nominal end effector at a commanded pose.

        ``couplings`` that are on their way somewhere go on from where they are; otherwise a
        linkage gets there from the pose of the file.
        """
        d = self._ref_data
        mujoco.mj_resetData(self.nominal, d)
        for name, value in {**self.spec.held_joints, **pose}.items():
            jid = mujoco.mj_name2id(self.nominal, mujoco.mjtObj.mjOBJ_JOINT, name)
            d.qpos[self.nominal.jnt_qposadr[jid]] = value
        (couplings or Couplings(self._rigid, self.given)).close(d)
        mujoco.mj_kinematics(self.nominal, d)
        return self._ee(d).copy(), d.xmat[self.ee_body].reshape(3, 3).copy()

    def turned(self, data: mujoco.MjData, reference: np.ndarray) -> float:
        """Angle between the end effector and its ``reference`` rotation, rad."""
        off = data.xmat[self.ee_body].reshape(3, 3) - reference
        return 2.0 * math.asin(min(float(np.linalg.norm(off)) / math.sqrt(8.0), 1.0))

    def motion(self, variant: Variant, trace: dict[str, list[float]], frames: int = 160
               ) -> dict[str, Any]:
        """Where every body is along a recorded run: of the nominal machine that follows the
        command, and of the assembly that was simulated. For looking at, not for metrics."""
        n = len(trace.get("t", []))
        if n < 2:
            return {}
        # the last moment of the run is always shown
        picks = sorted({*np.linspace(0, n - 1, min(frames, n)).round().astype(int).tolist()})

        def column(key: str, joint: str) -> list[float]:
            return trace[f"{key}@{joint}"] if f"{key}@{joint}" in trace else trace[key]

        out: dict[str, Any] = {"t": [trace["t"][i] for i in picks]}
        for which, model, key in (("nominal", self._rigid, "q_cmd"),
                                  ("actual", self.build_model(variant, 0.0), "q_out")):
            data = mujoco.MjData(model)
            couplings = Couplings(model, self.given)  # goes on from where a linkage is
            pos, quat = (np.empty((len(picks), model.nbody, k)) for k in (3, 4))
            tool = np.empty((len(picks), 3))
            for name, value in self.spec.held_joints.items():
                jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
                data.qpos[model.jnt_qposadr[jid]] = value
            columns = [(int(model.jnt_qposadr[mujoco.mj_name2id(
                model, mujoco.mjtObj.mjOBJ_JOINT, name)]), column(key, name))
                for name in self.driven]
            for row, i in enumerate(picks):
                for adr, values in columns:
                    data.qpos[adr] = values[i]
                couplings.close(data)
                mujoco.mj_kinematics(model, data)
                pos[row], quat[row], tool[row] = data.xpos, data.xquat, self._ee(data)
            out[which] = {
                "bodies": {mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, b) or "world":
                           {"pos": np.round(pos[:, b], 9).tolist(),
                            "quat": np.round(quat[:, b], 9).tolist()}
                           for b in range(model.nbody)},
                "tool": np.round(tool, 9).tolist()}
        return out

    def focus(self, task: _Task) -> str:
        """The joint a task is about (the one it names, or the first that moves)."""
        return self.driven[build_plan(task, self.driven).focus]

    def build_model(self, variant: Variant, payload_mass: float,
                    refine: int = 1) -> mujoco.MjModel:
        model = machine(self.nominal, self.spec)
        model.opt.timestep = self.spec.simulation.timestep / refine
        for name, jv in variant.joints.items():
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            apply_joint_geometry(model, jid, jv.tilt_x, jv.tilt_y, jv.offset)
            apply_carriage_tilt(model, jid, jv.carriage_tilt)
            dof = model.jnt_dofadr[jid]
            model.dof_armature[dof] = 0.0
            model.dof_frictionloss[dof] = jv.friction  # updated every step by the drive
            model.dof_damping[dof] = jv.damping
            # Coulomb friction is hard: MuJoCo's default friction constraint (time constant
            # 0.02 s) lets a slowly sliding output run on below the friction limit and so
            # releases spring windup that friction would trap.
            model.dof_solref[dof] = (2.0 * model.opt.timestep, 1.0)
            model.dof_solimp[dof, :3] = (0.999, 0.9999, 1e-6)
        apply_axes(model, variant)
        # Mechanical end stops: a stiff, critically damped one-sided joint limit. The range in a
        # model file is often a limit of the software, so it stays as soft as MuJoCo makes it: a
        # drive that holds at the end of the range carries its load itself.
        for name, drive in self.spec.drives.items():
            if drive.limits is None:
                continue
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            model.jnt_limited[jid] = 1
            model.jnt_range[jid] = drive.limits
            model.jnt_solref[jid] = (max(4.0 * model.opt.timestep, 2e-3), 1.0)
            model.jnt_solimp[jid, :3] = (0.99, 0.999, 1e-4)
        if model.neq:  # couplings and closed linkages of the file: as rigid as the links
            model.eq_solref[:] = (2.0 * model.opt.timestep, 1.0)
            model.eq_solimp[:, :3] = (0.999, 0.9999, 1e-6)
        # Held joints (ideal servo): a zero-width joint range enforced by the constraint
        # solver. This is unconditionally stable, unlike a stiff explicit PD loop.
        for name, value in self.spec.held_joints.items():
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            model.jnt_limited[jid] = 1
            band = (SLIDES if model.jnt_type[jid] == mujoco.mjtJoint.mjJNT_SLIDE
                    else TURNS).held_band
            model.jnt_range[jid] = (value - band, value + band)
            model.jnt_solref[jid] = (2.0 * model.opt.timestep, 1.0)
            model.jnt_solimp[jid, :3] = (0.999, 0.9999, 1e-6)
        apply_payload(model, self.ee_body, payload_mass, self.ee_offset)
        return model

    def _swinging(self, model: mujoco.MjModel) -> list[str]:
        """Joints that nothing moves or holds: whatever they do is part of the result."""
        loose = [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j) or f"joint {j}"
                 for j in self.loose]
        what = "is neither driven nor held and moves" if len(loose) == 1 else \
            "are neither driven nor held and move"
        return [f"{', '.join(loose)} {what} freely"] * bool(loose) + [
            "the file ties driven or held joints to each other: they work against the coupling"
        ] * self.fighting

    def _beyond_travel(self, model: mujoco.MjModel, plan: Plan) -> list[str]:
        """Joints that the task sends past the end of their travel."""
        out = []
        for i, name in enumerate(self.driven):
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            if not model.jnt_limited[jid]:
                continue
            asked = [pose[i] for pose in plan.poses]
            swing = plan.sine_amplitude if plan.sines and plan.sine_joint == i else 0.0
            low, high = (float(v) for v in model.jnt_range[jid])
            unit = "m" if model.jnt_type[jid] == mujoco.mjtJoint.mjJNT_SLIDE else "rad"
            for value, end, past in ((min(asked) - swing, low, min(asked) - swing < low - 1e-9),
                                     (max(asked) + swing, high, max(asked) + swing > high + 1e-9)):
                if past:
                    out.append(f"the task sends {name!r} to {value:.4g} {unit}, past the end of "
                               f"its travel at {end:.4g} {unit}, which holds it back")
        return out

    def _along(self, model: mujoco.MjModel, plan: Plan) -> Couplings:
        """The linkages of ``model`` after they went through the poses of ``plan``."""
        couplings, data = Couplings(model, self.given), mujoco.MjData(model)
        for pose in plan.poses:
            for name, value in {**self.spec.held_joints,
                                **dict(zip(self.driven, pose, strict=True))}.items():
                jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
                data.qpos[model.jnt_qposadr[jid]] = value
            couplings.close(data)
        return couplings

    def _change_points(self, plan: Plan) -> list[str]:
        """Places on the way where a linkage can fold either way."""
        passed = self._along(self._rigid, plan).passed
        if not passed:
            return []
        where = ", ".join(f"{k} = {v:.3g}" for k, v in passed[0].items()
                          if k not in self.spec.held_joints)
        return [f"the linkage passes a change point near {where}, where it can fold either way: "
                "the reference is the linkage that goes straight on"]

    # ------------------------------------------------------------------ simulation

    def run(self, variant: Variant, task: _Task, keep_trace: bool = False,
            trace_points: int = MAX_TRACE) -> SimResult:
        plan = build_plan(task, self.driven)
        if plan.sines and trace_points == MAX_TRACE:
            # resolve the sine: about 25 points per cycle at the highest frequency
            trace_points = int(min(6000, max(MAX_TRACE, 25 * plan.sines[-1].freq
                                              * plan.duration)))
        try:
            res = self._run(variant, plan, task.payload_mass, keep_trace, trace_points)
            if res.loose:
                again = self._run(variant, plan, task.payload_mass, keep_trace, trace_points,
                                  SECOND_TRY)
                res = again if again.valid else res
            return res
        except (FloatingPointError, mujoco.FatalError, CouplingError) as exc:
            return SimResult(False, {}, [], message="; ".join(
                [*self._swinging(self.nominal), f"simulation aborted: {exc}"]))

    def _start(self, variant: Variant, plan: Plan, payload: float, refine: int
               ) -> tuple[mujoco.MjModel, mujoco.MjData, list[_Drive]]:
        """The model at the first pose of the task, and its drives."""
        spec = self.spec
        model = self.build_model(variant, payload, refine)
        data = mujoco.MjData(model)
        q0, _ = plan.command(0.0)

        for name, value in spec.held_joints.items():
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            data.qpos[model.jnt_qposadr[jid]] = value
        for name, q in zip(self.driven, q0, strict=True):
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            data.qpos[model.jnt_qposadr[jid]] = q
        couplings = Couplings(model, self.given)
        couplings.close(data)
        mujoco.mj_forward(model, data)

        def dof_inertia(dof: int) -> float:
            unit, res = couplings.ride(data, dof), np.zeros(model.nv)
            mujoco.mj_mulM(model, data, res, unit)
            return float(unit @ res) if couplings.active else float(res[dof])

        drives = [
            _Drive(n, variant.joints[n], spec, model, dof_inertia(int(model.jnt_dofadr[
                mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)])))
            for n in self.driven
        ]
        if len(drives) > 1 or couplings.active:
            try:
                self._couple(model, plan, drives)
            except np.linalg.LinAlgError:
                raise FloatingPointError("the masses of the machine are too far apart to compute "
                                         "how it swings; check the links and the payload") from None
        return model, data, drives

    def _couple(self, model: mujoco.MjModel, plan: Plan, drives: list[_Drive]) -> None:
        """Joints in series: raise the steps of each drive to those of the coupled system.

        Seen from one joint, the links behind it are not rigidly attached but sit on the next
        gearbox, so a light link between two joints swings far faster than its joint's own
        inertia says. The modes of all rotors and links together tell. They change along the way:
        an arm that passes through its straight pose has next to no inertia against folding there,
        so the whole path counts, not only the poses it stops at. Joints that follow others by a
        coupling of the file add their inertia to the ones they follow.
        """
        n, nv, dt = len(drives), model.nv, float(model.opt.timestep)
        held = {int(model.jnt_dofadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, j)])
                for j in self.spec.held_joints}
        couplings = Couplings(model, self.given)
        dofs = [i for i in range(nv) if i not in held]
        size, at = n + len(dofs), [n + dofs.index(d.dadr) for d in drives]
        if couplings.active:  # independent motions: one per drive, and what is left to swing
            size, at = 2 * n + len(couplings.free), [n + i for i in range(n)]
        spring, damper = np.zeros((2, size, size))
        for i, d in enumerate(drives):
            pair = np.ix_((i, at[i]), (i, at[i]))
            spring[pair] += d.k * np.array([[1.0, -1.0], [-1.0, 1.0]])
            damper[pair] += d.c * np.array([[1.0, -1.0], [-1.0, 1.0]])
        data, full = mujoco.MjData(model), np.zeros((nv, nv))
        for joint, value in self.spec.held_joints.items():
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, joint)
            data.qpos[model.jnt_qposadr[jid]] = value

        def inertias(poses: np.ndarray) -> np.ndarray:
            out = np.zeros((len(poses), *spring.shape))
            for i, d in enumerate(drives):
                out[:, i, i] = d.j_rotor
            for k, pose in enumerate(poses):
                for d, q in zip(drives, pose, strict=True):
                    data.qpos[d.qadr] = q
                couplings.close(data)
                mujoco.mj_forward(model, data)
                mujoco.mj_fullM(model, data, full)
                if not couplings.active:
                    out[k, n:, n:] = full[np.ix_(dofs, dofs)]
                    continue
                ways = np.hstack([*(couplings.ride(data, d.dadr)[:, None] for d in drives),
                                  couplings.swings(data)])
                # how many swing depends on the pose; the places left over swing at no speed
                used = n + ways.shape[1]
                out[k, n:, n:] = np.eye(size - n)
                out[k, n:used, n:used] = ways.T @ full @ ways
            return out

        def fastest(matrix: np.ndarray, masses: np.ndarray) -> np.ndarray:
            """Largest eigenvalue of ``matrix`` against each of ``masses``."""
            root = np.linalg.inv(np.linalg.cholesky(masses))
            found: np.ndarray = np.linalg.eigvalsh(
                root @ matrix @ root.transpose(0, 2, 1))[:, -1]
            return found

        ways = {(tuple(a), tuple(b)) for a, b in itertools.pairwise(plan.poses) if a != b}
        ways = {way for way in ways if way[::-1] not in ways or way[0] < way[1]}
        ways |= {(tuple(p), tuple(p)) for p in plan.poses[:1]} if not ways else set()
        path = [np.linspace(a, b, PATH_POSES if a != b else 1) for a, b in sorted(ways)]
        masses = [inertias(poses) for poses in path]
        for matrix, of_spring in ((spring, True), (damper, False)):
            rates = [fastest(matrix, m) for m in masses]
            w = max(range(len(path)), key=lambda i: float(rates[i].max()))
            poses, mass, rate = path[w], masses[w], rates[w]
            for _ in range(2 if len(poses) > 1 else 0):  # closer around the fastest pose
                k = int(np.argmax(rate))
                poses = np.linspace(poses[max(k - 1, 0)], poses[min(k + 1, len(poses) - 1)], 9)
                mass = inertias(poses)
                rate = fastest(matrix, mass)
            values, modes = linalg.eigh(matrix, mass[int(np.argmax(rate))])
            mode, top = np.abs(modes[:, -1]), max(float(values[-1]), 0.0)
            worst = drives[int(np.argmax([mode[i] + mode[at[i]] for i in range(n)]))]
            if of_spring:
                worst.spring_step = max(worst.spring_step, math.sqrt(top) * dt)
            else:
                worst.damper_step = max(worst.damper_step, top * dt)

    def _run(self, variant: Variant, plan: Plan, payload: float, keep_trace: bool,
             trace_points: int = MAX_TRACE, finer: int = 1) -> SimResult:
        model, data, drives = self._start(variant, plan, payload, 1)
        notes = self._swinging(model) + self._beyond_travel(model, plan)
        fastest = max(drives, key=lambda d: d.refinement())
        refine = fastest.refinement() * finer
        if refine > 1:
            step = self.spec.simulation.timestep / refine
            why = (f"the rotor and the link of {fastest.name!r} swing on the gearbox stiffness "
                   "faster than the time step can follow")
            if fastest.refinement() > MAX_REFINEMENT:
                return SimResult(False, {}, [], message=(
                    f"{why}: it would take a step of {step:.2g} s. Check the rotor inertia, gear "
                    "ratio, stiffness and damping ratio, and the link: its inertia as this joint "
                    f"sees it is {fastest.link_inertia:.2g} "
                    f"{'kg' if fastest.slides else 'kg m2'}"))
            model, data, drives = self._start(variant, plan, payload, refine)
            if finer > 1:
                notes.append(f"time step cut to {step:.3g} s: the solution came loose at "
                             f"{step * finer:.3g} s")
            elif fastest.mode_step > STEP_LIMIT:
                notes.append(f"time step cut to {step:.3g} s: {why}")
        dt = float(model.opt.timestep)
        q0, _ = plan.command(0.0)
        couplings = Couplings(model, self.given)
        coupled = couplings.active
        nominal = Couplings(self._rigid, self.given)
        gives = False
        if coupled:
            notes += self._change_points(plan)
            gives = not self.fighting and self._along(model, plan).strain > 1e-9
        if gives:
            model.eq_solimp[:, :2] = GIVING
        # start in static equilibrium: the load rests on one flank of the dead band
        for d, q in zip(drives, q0, strict=True):
            d.th_r = q
            for _ in range(4):
                mujoco.mj_forward(model, data)
                load = joint_load(data, d.dadr)  # torque the load exerts on the joint
                if coupled:
                    load += float(couplings.share(data, data.qfrc_bias - data.qfrc_spring)[d.dadr])
                s = -load / d.k
                gap = s + math.copysign(d.half, s) if s != 0.0 else 0.0
                data.qpos[d.qadr] = d.th_r + d.te(d.th_r) + d.jv.zero_offset - gap
                if coupled:
                    couplings.close(data)
        if gives:
            mujoco.mj_fwdPosition(model, data)
            couplings.give(data)

        n_steps = int(math.ceil(plan.duration / dt))
        stride = max(1, n_steps // max(trace_points, 1))
        marks = sorted(plan.measurements)
        mark_idx = 0
        measurements: list[dict[str, Any]] = []
        # the columns follow the joint the task is about; with several drives every joint gets its
        # own columns next to them, named "column@joint" (see _joined_trace)
        focus = drives[plan.focus]
        trace: dict[str, list[float]] = {"t": [], "ee_error": []} if keep_trace else {}
        if keep_trace:
            for d in drives:
                d.trace = {k: [] for k in JOINT_TRACE}

        # one view of each array for the whole run: asking MuJoCo for it at every step costs more
        # than the arithmetic done with it
        qpos, qvel, qacc = data.qpos, data.qvel, data.qacc
        qfrc, bias, frictionloss = data.qfrc_applied, data.qfrc_bias, model.dof_frictionloss
        mj_step, isfinite, tanh = mujoco.mj_step, math.isfinite, math.tanh

        # stepped sine: full-rate samples of command and output inside each fit window
        windows = [s.fit_window() for s in plan.sines]
        fit_t: list[list[float]] = [[] for _ in windows]
        fit_out: list[list[float]] = [[] for _ in windows]
        win = 0
        sj = drives[plan.sine_joint] if plan.sines else None

        bearing = [d for d in drives if d.bearing_arm > 0.0]
        audit = _Audit(model, data, drives, dt, n_steps)
        for step in range(n_steps + 1):
            t = step * dt
            q_cmd, qd_cmd = plan.command(t)
            if bearing:
                mujoco.mj_rnePostConstraint(model, data)  # joint reaction forces
            if coupled:
                through = couplings.acting(data)  # what the other joints of a linkage pass on
            if sj is not None:
                while win < len(windows) and t > windows[win][1]:
                    win += 1
                if win < len(windows) and t >= windows[win][0]:
                    fit_t[win].append(t)
                    fit_out[win].append(float(qpos[sj.qadr]))
            for i, d in enumerate(drives):
                th_o = float(qpos[d.qadr])
                w_o = float(qvel[d.dadr])
                jv = d.jv
                gap = (d.th_r + d.te(d.th_r) if d.distorts else d.th_r) + jv.zero_offset - th_o
                half = d.half
                s = gap - half if gap > half else gap + half if gap < -half else 0.0
                tau_c = 0.0
                if s != 0.0:
                    tau_c = d.k * s + d.c * (d.w_r - w_o)
                    if tau_c * s < 0.0:  # a flank can push, never pull
                        tau_c = 0.0
                # Output friction: constant friction plus the load-dependent mesh loss
                # (1 - eta) * |tau_c|. While sliding MuJoCo solves it implicitly. MuJoCo's
                # friction constraint is soft, so at rest a torque below the friction limit
                # (spring windup trapped by friction) would slowly creep out; a stuck output is
                # therefore held in place instead, until the torque on it exceeds friction.
                mesh = (1.0 - jv.efficiency) * abs(tau_c)
                if d.bearing_arm > 0.0:
                    # radial part of the force the parent exerts on the child body
                    f = data.cfrc_int[d.body, 3:6]
                    axis = data.xaxis[d.jid]
                    radial = float(np.linalg.norm(f - float(f @ axis) * axis))
                    d.radial_max = max(d.radial_max, radial)
                    mesh += d.bearing_arm * radial
                loss = jv.friction + mesh
                loss_k = loss
                if d.stribeck:  # breakaway at fs, sliding friction falls towards fc
                    loss = d.fs + mesh
                    loss_k = d.kinetic_friction(w_o) + mesh
                net = tau_c - float(bias[d.dadr])
                if d.sprung:  # a counterbalance spring carries part of the load
                    net += float(data.qfrc_spring[d.dadr])
                if coupled:
                    net += float(through[d.dadr])
                if d.stuck and abs(net) > loss:
                    d.stuck = False
                    lim, rng, sref, simp = d.free_limit
                    model.jnt_limited[d.jid] = lim
                    model.jnt_range[d.jid] = rng
                    model.jnt_solref[d.jid] = sref
                    model.jnt_solimp[d.jid] = simp
                elif (not d.stuck and loss > 0.0 and abs(w_o) < d.scale.stick_speed
                      and abs(net) <= loss):
                    d.stuck = True
                    model.jnt_limited[d.jid] = 1
                    band = d.scale.held_band
                    model.jnt_range[d.jid] = (th_o - band, th_o + band)
                    model.jnt_solref[d.jid] = (2.0 * dt, 1.0)
                    model.jnt_solimp[d.jid, :3] = (0.999, 0.9999, 1e-6)
                frictionloss[d.dadr] = 0.0 if d.stuck else loss_k
                qfrc[d.dadr] = tau_c
                if d.limits is not None:
                    on_stop = th_o <= d.limits[0] or th_o >= d.limits[1]
                    if on_stop and not d.stop_contact:
                        d.stop_hits += 1
                        d.stop_speed = max(d.stop_speed, abs(w_o))
                    d.stop_contact = on_stop

                fric_m = d.motor_friction * tanh(d.w_r / d.rotor_smooth) \
                    if d.motor_friction else 0.0
                avail = d.available(d.w_r * d.n) * d.n
                if d.stepper:
                    # Open-loop stepper: the stator field sits at the commanded angle and pulls
                    # the rotor with T(w) sin(electrical error); no feedback, no feedforward.
                    # Cogging pulls the rotor towards the nearest full step.
                    field = d.place_field(q_cmd[i])
                    e_el = d.elec * (field - d.th_r)
                    wrapped = math.remainder(e_el, 2.0 * math.pi)
                    d.last_load_angle = wrapped
                    d.load_angle_max = max(d.load_angle_max, abs(wrapped))
                    if abs(wrapped) > 0.5 * math.pi:
                        d.saturated += 1
                    lag = 0.0
                    if d.motor.winding_inductance is not None:
                        # the current follows the commanded field through L/R: smaller, and
                        # behind it by atan(p w L / R) at the field's speed
                        field_speed = qd_cmd[i] * d.n
                        avail *= stepper_torque_factor(d.motor, d.pole_pairs, field_speed)
                        lag = stepper_current_lag(d.motor, d.pole_pairs, field_speed)
                    h = dt / d.substeps
                    for k in range(d.substeps):
                        # the field moves on during the step (no zero-order hold of the
                        # command: at speed that alone would lag half a step)
                        field = d.place_field(q_cmd[i] + qd_cmd[i] * (k + 0.5) * h)
                        e_el = d.elec * (field - d.th_r) - lag
                        tau_m = avail * math.sin(e_el) + d.c_step * (qd_cmd[i] - d.w_r)
                        if d.detent:
                            tau_m -= d.detent * math.sin(4.0 * d.elec * d.th_r)
                        d.w_r += h * (tau_m - tau_c - fric_m) / d.j_rotor
                        d.th_r += h * d.w_r
                        d.work += h * tau_m * d.w_r
                else:
                    # Position control with load feedforward: the drive cancels the coupling
                    # torque and its own friction, so within its torque limit the rotor follows
                    # its set point. With the sensor on the motor, lost motion in the gearbox is
                    # not corrected; an output sensor trims the set point (dual loop).
                    step_trim = 0.0
                    if d.output_feedback:
                        step_trim = dt * d.k_outer * (q_cmd[i] - d.sense(th_o))
                        d.trim += step_trim
                        err = q_cmd[i] + d.trim - d.th_r
                    else:
                        err = q_cmd[i] - (d.sense(d.th_r) if d.quantum else d.th_r)
                    if d.implicit:
                        # the same loop, evaluated at the end of the step: stable at any gain
                        g = dt / d.j_rotor
                        w_new = (d.w_r + g * (d.kp * err + d.kd * qd_cmd[i])) / (
                            1.0 + g * (d.kd + dt * d.kp))
                        want = (w_new - d.w_r) / g + tau_c + fric_m
                    else:
                        want = d.kp * err + d.kd * (qd_cmd[i] - d.w_r) + tau_c + fric_m
                    # The torque-speed curve limits driving. Braking is limited by the current
                    # alone: a motor above its top speed still slows its load down.
                    upper = lower = avail
                    if d.w_r > 0.0:
                        lower = d.brake
                    elif d.w_r < 0.0:
                        upper = d.brake
                    tau_m = min(max(want, -lower), upper)
                    if tau_m != want:
                        d.saturated += 1
                        # anti-windup: the output loop does not integrate further into a
                        # torque limit the motor is already at
                        if step_trim * (want - tau_m) > 0.0:
                            d.trim -= step_trim
                if not d.stepper:
                    d.w_r += dt * (tau_m - tau_c - fric_m) / d.j_rotor
                    d.th_r += dt * d.w_r
                    d.work += dt * tau_m * d.w_r
                else:
                    field_tau = avail / d.n
                    d.sum_field2 += field_tau * field_tau
                    if field_tau > d.field_peak:
                        d.field_peak = field_tau

                shaft_tau = abs(tau_m) / d.n
                d.sum_tau2 += shaft_tau * shaft_tau
                if shaft_tau > d.tau_peak:
                    d.tau_peak = shaft_tau
                speed = abs(d.w_r)
                if speed > d.speed_peak:
                    d.speed_peak = speed
                e_out = q_cmd[i] - th_o
                size = abs(gap)
                if size > d.max_gap:
                    d.max_gap = size
                if qd_cmd[i] != 0.0:
                    d.moving += 1
                    d.sum_err2 += e_out * e_out
                    size = abs(e_out)
                    if size > d.max_err:
                        d.max_err = size
                size = abs(w_o)
                if size > d.max_vel:
                    d.max_vel = size
                if keep_trace and step % stride == 0:
                    col = d.trace
                    col["q_cmd"].append(q_cmd[i])
                    col["q_motor"].append(d.th_r)
                    col["q_out"].append(th_o)
                    col["w_out"].append(w_o)
                    col["acc_out"].append(float(qacc[d.dadr]))
                    col["tau_motor"].append(tau_m / d.n)
                    col["tau_out"].append(tau_c - loss_k * tanh(w_o / d.scale.vel_smooth))
                    col["tau_available"].append(avail / d.n)
                    col["tracking_error"].append(e_out)
                    if d.stepper:
                        col.setdefault("load_angle", []).append(d.last_load_angle)
                    if d.motor.electrical:
                        # the current that heats as much as the real one since the last point
                        heat = d.sum_heat2 - d.heat_before
                        d.heat_before = d.sum_heat2
                        col.setdefault("current_rms", []).append(
                            math.sqrt(heat / (stride if step else 1))
                            / (d.motor.torque_constant or 1.0))
            if keep_trace and step % stride == 0:
                ref = self.reference_tool(
                    dict(zip(self.driven, q_cmd, strict=True)), nominal)[0]
                trace["t"].append(t)
                trace["ee_error"].append(float(np.linalg.norm(self._ee(data) - ref)))

            while mark_idx < len(marks) and t >= marks[mark_idx][0] - 0.5 * dt:
                label = marks[mark_idx][1]
                pose = dict(zip(self.driven, q_cmd, strict=True))
                ee = self._ee(data)
                ref, straight = self.reference_tool(pose, nominal)
                measurements.append({
                    "label": label, "time": t,
                    "commanded": pose,
                    "output": {d.name: float(data.qpos[d.qadr]) for d in drives},
                    "motor": {d.name: d.th_r for d in drives},
                    "angle_error": {d.name: float(pose[d.name] - data.qpos[d.qadr])
                                    for d in drives},
                    "residual_speed": max((abs(float(data.qvel[d.dadr])) for d in drives
                                           if not d.slides), default=0.0),
                    **({} if not any(d.slides for d in drives) else {
                        "residual_travel_speed": max(abs(float(data.qvel[d.dadr]))
                                                     for d in drives if d.slides)}),
                    "ee": ee.tolist(), "ee_reference": ref.tolist(),
                    "ee_error": float(np.linalg.norm(ee - ref)),
                    # with one joint this is that joint's own error
                    **({"ee_rotation_error": self.turned(data, straight)} if len(drives) > 1
                       else {}),
                })
                mark_idx += 1

            mj_step(model, data)
            if gives:
                couplings.give(data)
            if step % audit.every == 0:
                audit.look()
            for d in drives:
                size = abs(float(qacc[d.dadr]))
                if size > d.max_acc:
                    d.max_acc = size
                if not (isfinite(float(qpos[d.qadr])) and isfinite(d.th_r)):
                    return SimResult(False, {}, measurements, _joined_trace(trace, drives, focus),
                                     f"non-finite state of {d.name!r} at t = {t:.4f} s",
                                     loose=True)
        trace = _joined_trace(trace, drives, focus)
        if data.warning[mujoco.mjtWarning.mjWARN_BADQACC].number:
            return SimResult(False, {}, measurements, trace, "; ".join(
                [*notes, "MuJoCo reported unstable qacc"]), loose=True)

        if audit.gained() > ENERGY_GAIN:
            return SimResult(False, {}, measurements, trace, "; ".join([*notes, (
                "the numerical solution came loose: the machine gained energy that no motor "
                "supplied. Reduce the time step or the stiffness of the gearboxes")]), loose=True)
        steps = n_steps + 1
        metrics = self._metrics(variant, measurements, focus, drives)
        # with several motors these are the values of the one that is worst off
        metrics.update({
            "torque_utilisation_peak": max(
                _ratio(d.tau_peak, d.motor.peak_torque * d.jv.torque_scale) for d in drives),
            "torque_rms_ratio": max(_ratio(math.sqrt(d.sum_tau2 / steps),
                                           d.motor.continuous_torque * d.jv.torque_scale)
                                    for d in drives),
            "motor_speed_ratio_peak": max(d.speed_peak * d.n / d.motor.max_speed for d in drives),
            "saturated_fraction": max(d.saturated for d in drives) / steps,
        })
        for group, name in _by_motion(drives):
            moving = sum(d.moving for d in group)
            metrics.update({
                name("tracking_error_max"): max(d.max_err for d in group),
                name("tracking_error_rms"): math.sqrt(sum(d.sum_err2 for d in group) / moving)
                if moving else 0.0,
                name("transmission_deflection_max"): max(d.max_gap for d in group),
                name("output_velocity_max"): max(d.max_vel for d in group),
                name("output_acceleration_max"): max(d.max_acc for d in group),
            })
        metrics["task_duration"] = plan.duration
        steppers = [d for d in drives if d.stepper]
        if steppers:
            q_end, _ = plan.command(plan.duration)
            lost = [abs(round(d.elec * (q - d.th_r) / (2.0 * math.pi))) * 4
                    for d, q in zip(drives, q_end, strict=True) if d.stepper]
            metrics["steps_lost"] = float(max(lost))
            metrics["stepper_load_angle_peak"] = max(d.load_angle_max for d in steppers) / (
                0.5 * math.pi)
        electric = [d for d in drives if d.motor.electrical]
        if electric:
            # winding current from the torque constant; copper loss I^2 R averaged over the task
            metrics["current_peak"] = max((d.field_peak if d.stepper else d.tau_peak)
                                          / (d.motor.torque_constant or 1.0) for d in electric)
            losses = [(d.motor.winding_resistance or 0.0) * d.sum_heat2 / steps
                      / (d.motor.torque_constant or 1.0) ** 2 for d in electric]
            metrics["copper_loss_mean"] = sum(losses)
            # steady winding temperature rise if the task were repeated without a pause
            rises = [loss * d.motor.thermal_resistance for d, loss in zip(electric, losses,
                                                                           strict=True)
                     if d.motor.thermal_resistance is not None]
            if rises:
                metrics["winding_temperature_rise"] = max(rises)
        if sj is not None:
            frf = _frequency_response(plan, fit_t, fit_out)
            metrics.update(frf.pop("metrics"))
            if keep_trace:
                trace.update(frf)
        if bearing:
            metrics["bearing_radial_load_max"] = max(d.radial_max for d in bearing)
        stops = [d for d in drives if d.limits is not None]
        if stops:
            metrics["end_stop_hits"] = float(sum(d.stop_hits for d in stops))
            for group, name in _by_motion(stops):
                metrics[name("end_stop_impact_speed")] = max(d.stop_speed for d in group)
        return SimResult(True, metrics, measurements, trace, "; ".join(notes),
                         {d.name: "prismatic" if d.slides else "revolute" for d in drives},
                         focus.name)

    def _metrics(self, variant: Variant, meas: list[dict[str, Any]],
                 focus: _Drive, drives: list[_Drive]) -> dict[str, float]:
        ee_err = np.array([m["ee_error"] for m in meas]) if meas else np.zeros(1)
        out: dict[str, float] = {
            "ee_error_final": float(ee_err[-1]),
            "ee_error_max": float(ee_err.max()),
            "ee_error_mean": float(ee_err.mean()),
            "ee_error_rms": float(np.sqrt(np.mean(ee_err**2))),
            "radial_play": float(max((j.radial_play for j in variant.joints.values()),
                                     default=0.0)),
        }
        if meas and "ee_rotation_error" in meas[0]:
            turned = [m["ee_rotation_error"] for m in meas]
            out |= {"ee_rotation_error_final": turned[-1], "ee_rotation_error_max": max(turned)}
        for group, name in _by_motion(drives):
            err = np.array([max(abs(m["angle_error"][d.name]) for d in group) for m in meas]
                           ) if meas else np.zeros(1)
            speed = "residual_travel_speed" if group[0].slides else "residual_speed"
            out.update({
                name("angle_error_final"): float(err[-1]),
                name("angle_error_max"): float(err.max()),
                name("settling_speed_final"): float(meas[-1][speed]) if meas else 0.0,
                name("backlash"): float(sum(d.jv.backlash for d in group)),
            })
        if variant.axes:  # joints carried by real features of the parts (Level B)
            sizes = [a.size() for a in variant.axes.values()]
            out["axis_offset"] = max(s[0] for s in sizes)
            out["axis_tilt"] = max(s[1] for s in sizes)
        if variant.gaps:
            out["min_running_gap"] = min(g.gap for g in variant.gaps) * 1e-3
        by_label: dict[str, list[dict[str, Any]]] = {}
        for m in meas:
            by_label.setdefault(m["label"], []).append(m)
        if "approach_up" in by_label and "approach_down" in by_label:
            up = by_label["approach_up"][-1]["output"][focus.name]
            down = by_label["approach_down"][-1]["output"][focus.name]
            out["travel_lost_motion" if focus.slides else "lost_motion"] = abs(down - up)
            out["direction_error_ee"] = float(np.linalg.norm(
                np.array(by_label["approach_down"][-1]["ee"])
                - np.array(by_label["approach_up"][-1]["ee"])))
        spreads = []
        for visits in by_label.values():
            if len(visits) > 1:
                pts = np.array([m["ee"] for m in visits])
                spreads.append(float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0))))
        if spreads:
            out["repeatability"] = max(spreads)
        if variant.stages:
            out["min_mesh_backlash_mm"] = min(s.min_mesh_backlash_mm for s in variant.stages)
        if variant.fits:
            out["min_fit_clearance"] = min(f.clearance for f in variant.fits)
            out["max_fit_interference"] = max(-f.clearance for f in variant.fits)
        return out


# metrics of joints that turn -> the same of joints that slide (m, m/s, m/s^2 instead of rad)
TRAVEL_NAMES = {
    "angle_error_final": "travel_error_final", "angle_error_max": "travel_error_max",
    "tracking_error_max": "travel_tracking_error_max",
    "tracking_error_rms": "travel_tracking_error_rms",
    "transmission_deflection_max": "travel_deflection_max",
    "output_velocity_max": "travel_speed_max", "output_acceleration_max": "travel_acceleration_max",
    "settling_speed_final": "travel_settling_speed_final", "backlash": "travel_backlash",
    "end_stop_impact_speed": "travel_impact_speed",
}


def _by_motion(drives: list[_Drive]) -> list[tuple[list[_Drive], Callable[[str], str]]]:
    """The drives that turn and those that slide, each with the names of its metrics."""
    turning, sliding = ([d for d in drives if d.slides is s] for s in (False, True))
    out: list[tuple[list[_Drive], Callable[[str], str]]] = []
    if turning:
        out.append((turning, lambda name: name))
    if sliding:
        out.append((sliding, TRAVEL_NAMES.__getitem__))
    return out


def _ratio(value: float, limit: float) -> float:
    return value / limit if limit > 0 else math.inf


def _joined_trace(trace: dict[str, list[float]], drives: list[_Drive], focus: _Drive
                  ) -> dict[str, list[float]]:
    """The columns of the joint the task is about; with several joints, those of each as well."""
    if not trace:
        return trace
    out = {"t": trace["t"], **focus.trace, "ee_error": trace["ee_error"]}
    if len(drives) > 1:
        out |= {f"{k}@{d.name}": v for d in drives for k, v in d.trace.items()}
    return out


def _frequency_response(plan: Plan, fit_t: list[list[float]],
                        fit_out: list[list[float]]) -> dict[str, Any]:
    """Gain and phase of the output against the commanded sine at each frequency.

    Least squares of ``a sin + b cos + c`` over whole cycles; gain = |(a, b)| / amplitude,
    phase = atan2(b, a) (negative = output lags).
    """
    freqs, gains, phases, distortion = [], [], [], []
    amp = plan.sine_amplitude
    for seg, ts, ys in zip(plan.sines, fit_t, fit_out, strict=True):
        if len(ts) < 8:
            continue
        tau = np.asarray(ts) - seg.t0
        w = 2.0 * math.pi * seg.freq
        basis = np.column_stack([np.sin(w * tau), np.cos(w * tau), np.ones_like(tau)])
        y = np.asarray(ys)
        coef, *_ = np.linalg.lstsq(basis, y, rcond=None)
        a, b = float(coef[0]), float(coef[1])
        freqs.append(seg.freq)
        gains.append(float(math.hypot(a, b) / amp))
        phases.append(float(math.atan2(b, a)))
        # what the sine does not explain (harmonics from backlash, friction, saturation), as
        # RMS over the fitted amplitude's RMS: 0 for a linear response
        resid = float(np.sqrt(np.mean((y - basis @ coef) ** 2)))
        fitted = math.hypot(a, b) / math.sqrt(2.0)
        distortion.append(resid / fitted if fitted > 0 else math.inf)
    metrics: dict[str, float] = {}
    if gains:
        ref = gains[0]
        peak = int(np.argmax(gains))
        metrics["frf_gain_peak"] = gains[peak]
        metrics["frf_peak_frequency"] = freqs[peak]
        # first crossing of -3 dB relative to the lowest frequency, interpolated in log f
        bw = math.inf
        for i in range(1, len(gains)):
            if gains[i] < ref / math.sqrt(2.0):
                g0, g1 = gains[i - 1], gains[i]
                x0, x1 = math.log(freqs[i - 1]), math.log(freqs[i])
                target = ref / math.sqrt(2.0)
                frac = (g0 - target) / (g0 - g1) if g0 != g1 else 0.0
                bw = math.exp(x0 + frac * (x1 - x0))
                break
        metrics["frf_bandwidth"] = bw if math.isfinite(bw) else freqs[-1]
        metrics["frf_phase_low"] = phases[0]
        metrics["frf_distortion_max"] = max(distortion)
    return {"metrics": metrics, "frf_frequency": freqs, "frf_gain": gains,
            "frf_phase": phases, "frf_distortion": distortion}
