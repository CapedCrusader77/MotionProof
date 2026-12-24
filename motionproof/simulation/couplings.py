"""Joints that follow others: mimic joints and the passive joints of closed linkages.

A model file ties them with equality constraints. Only the driven and held joints of a pose are
given, so the others have to be moved to where the constraints want them, and the drives carry their
share of the load. With the Jacobian J of the constraints and forces lambda in them, the joints that
nothing drives are in balance when ``J_free' lambda`` supplies all they need; the drives then supply
what is left, ``tau = needed - J' lambda`` (principle of virtual work).

A linkage usually fits together in two ways: a slider-crank has its slider on either side. The right
one is reached by moving there from the pose of the file in small steps, as the machine would. At a
change point, where the two ways meet, it goes straight on, and `Couplings.passed` says so.

A planar loop of hinges is over-constrained: axes that are not quite parallel leave a gap across the
plane that no joint can close. In a machine, play and bending take it up. Such a gap is accepted up
to ``PLAY``, and the other joints go where it is smallest.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Iterable
from typing import Any

import mujoco
import numpy as np

Array = np.ndarray[Any, np.dtype[np.float64]]
STEP_ANGLE, STEP_LENGTH = 0.05, 0.005  # rad and m that a given joint moves between two solutions
MAX_STEPS = 20_000  # about 160 turns or 100 m away from the last pose
CLOSED = 1e-6  # m or rad: larger gaps mean that the linkage does not reach the pose
PLAY = 1e-3  # m or rad: what misaligned axes may leave open, see above
SETTLED = 1e-10  # rad or m
LOOSE = 1e-7
TIED = 1e-2  # share of a joint's motion that a coupling blocks; less is misalignment


class CouplingError(ValueError):
    """The joints of a linkage cannot be where a pose wants them."""


class Couplings:
    """The equality constraints of ``model``, seen from the joints in ``given`` (dof numbers)."""

    def __init__(self, model: mujoco.MjModel, given: Iterable[int]) -> None:
        self.model = model
        taken = set(given)
        self.free = [i for i in range(model.nv) if i not in taken]
        self.active = bool(model.neq) and bool(self.free)
        # the given joints that turn or slide: where they stand in qpos, and how far they may go
        # between two solutions
        self.own = [(int(model.jnt_qposadr[j]),
                     STEP_LENGTH if int(model.jnt_type[j]) == int(mujoco.mjtJoint.mjJNT_SLIDE)
                     else STEP_ANGLE)
                    for j in range(model.njnt) if int(model.jnt_dofadr[j]) in taken]
        self.dofs = [int(model.jnt_dofadr[j]) for j in range(model.njnt)
                     if int(model.jnt_dofadr[j]) in taken]
        self.pulls = np.zeros(model.nv, dtype=bool)  # joints that move the linkage at all
        self.known = np.array(model.qpos0)  # a pose in which the linkage is closed the right way
        self.passed: list[dict[str, float]] = []  # change points on the way, as given positions
        self.strain = 0.0  # largest gap on the way that no joint could close
        self._last = np.zeros(model.nv)  # how the joints moved in the last step
        self._frame: tuple[Array, Array] | None = None
        # joints that follow others in proportion have one place only: no need to go step by step
        self._direct = all(
            int(kind) == int(mujoco.mjtEq.mjEQ_JOINT) and not np.any(model.eq_data[i][2:5])
            for i, kind in enumerate(model.eq_type))

    def _rows(self, data: mujoco.MjData) -> tuple[Array, Array]:
        """Jacobian and violation of the constraints at the position of ``data``."""
        m = self.model
        rows = np.flatnonzero(data.efc_type == mujoco.mjtConstraint.mjCNSTR_EQUALITY)
        if mujoco.mj_isSparse(m):
            full = np.zeros((data.nefc, m.nv))
            if data.nefc:
                mujoco.mju_sparse2dense(full, data.efc_J, data.efc_J_rownnz, data.efc_J_rowadr,
                                        data.efc_J_colind)
        else:
            full = np.array(data.efc_J).reshape(data.nefc, m.nv)
        return full[rows], np.array(data.efc_pos[rows])

    def _solve(self, data: mujoco.MjData) -> float:
        """Newton's method from the position of ``data``; returns the gap that is left, infinite
        when the joints do not come to rest."""
        for _ in range(40):
            mujoco.mj_fwdPosition(self.model, data)
            jacobian, off = self._rows(data)
            self.pulls |= np.abs(jacobian).max(axis=0, initial=0.0) > 1e-9
            left = float(np.abs(off).max()) if len(off) else 0.0
            if left < 1e-12:
                return left
            step = np.zeros(self.model.nv)
            step[self.free] = -np.linalg.lstsq(jacobian[:, self.free], off, rcond=1e-10)[0]
            if not np.all(np.isfinite(step)):
                return math.inf
            if float(np.abs(step).max()) < SETTLED:
                return left
            mujoco.mj_integratePos(self.model, data.qpos, step, 1.0)
        mujoco.mj_fwdPosition(self.model, data)
        left = float(np.abs(self._rows(data)[1]).max(initial=0.0))
        return left if left < CLOSED else math.inf

    def _turned_over(self, data: mujoco.MjData) -> bool | None:
        """True when the linkage went through a change point since the last step; None at one, or
        stretched to its limit: there the free joints lose a direction."""
        jacobian = self._rows(data)[0][:, self.free]
        u, sizes, vt = np.linalg.svd(jacobian, full_matrices=False)
        rank = int(np.sum(sizes > 1e-4 * float(sizes.max(initial=1e-12))))
        old = self._frame
        if old is not None and rank < old[0].shape[1]:
            return None
        self._frame = (u[:, :rank], vt[:rank].T)
        if old is None or rank != old[0].shape[1]:
            return False
        return float(np.linalg.det(old[0].T @ jacobian @ old[1])) < 0.0

    def close(self, data: mujoco.MjData) -> None:
        """Move the joints that are not given to where the constraints hold.

        Raises CouplingError when there is no such place.
        """
        if not self.active:
            return
        wanted = np.array([float(data.qpos[at]) for at, _ in self.own])
        begin = np.array([float(self.known[at]) for at, _ in self.own])
        if not np.all(np.isfinite(wanted)):
            raise CouplingError("the pose has a joint position that is not a finite number")
        data.qpos[:] = self.known
        self._solve(data)
        far = max([0.0, *(abs(b - a) / most for a, b, (_, most), dof in
                          zip(begin, wanted, self.own, self.dofs, strict=True)
                          if self.pulls[dof])])
        steps = 1 if self._direct else max(1, math.ceil(min(far, 2.0 * MAX_STEPS)))
        if steps > MAX_STEPS:
            raise CouplingError(f"the pose {self._pose(wanted)} is too many turns away from the "
                                "pose of the file")
        self._turned_over(data)
        ahead = np.zeros(self.model.nv)
        ahead[self.dofs] = (wanted - begin) / steps
        last = self._last
        same = float(last[self.dofs] @ last[self.dofs])
        share = float(ahead[self.dofs] @ last[self.dofs]) / same if same > 0.0 else 0.0
        move = last * (share if abs(share) <= 2.0 else 0.0)
        for i in range(1, steps + 1):
            before = np.array(data.qpos)
            # start where the joints would be if they moved on as before: the smooth way through a
            # change point, and fewer iterations everywhere else
            move[self.dofs] = 0.0
            if not self._direct:
                mujoco.mj_integratePos(self.model, data.qpos, move, 1.0)
            for a, b, (at, _) in zip(begin, wanted, self.own, strict=True):
                data.qpos[at] = b if i == steps else a + (b - a) * i / steps
            gap = self._solve(data)
            over = None if gap > PLAY else self._turned_over(data)
            if gap > PLAY or (gap > CLOSED and over is None):
                left = "" if math.isinf(gap) else f": a gap of {gap:.2g} is left (m or rad)"
                raise CouplingError(f"the linkage does not reach the pose {self._pose(wanted)}"
                                    + left)
            self.strain = max(self.strain, gap)
            if over:
                self.passed.append(self._places(np.array([data.qpos[at] for at, _ in self.own])))
            move = np.zeros(self.model.nv)
            mujoco.mj_differentiatePos(self.model, move, 1.0, before, data.qpos)
        self.known, self._last = np.array(data.qpos), move

    def give(self, data: mujoco.MjData) -> None:
        """Let the pins take up the part of the gap that the free joints cannot close.

        A loop of rigid parts would jam instead, with forces that depend on nothing but the solver.
        MuJoCo asks a constraint for the acceleration ``-B speed - K gap``. The anchors are moved in
        the model until that is zero in the directions that the free joints cannot reach. The other
        directions stay rigid.
        """
        jacobian, off = self._rows(data)
        free = jacobian[:, self.free]
        rows = np.flatnonzero(data.efc_type == mujoco.mjtConstraint.mjCNSTR_EQUALITY)
        stiff, damp, impedance = data.efc_KBIP.reshape(-1, 4)[rows, :3].T
        rest = off + damp * (jacobian @ data.qvel) / (stiff * impedance)
        rest -= free @ np.linalg.lstsq(free, rest, rcond=1e-10)[0]
        m, of = self.model, data.efc_id[rows]
        for i in np.unique(of):
            if (int(m.eq_type[i]) == int(mujoco.mjtEq.mjEQ_CONNECT)
                    and int(m.eq_objtype[i]) == int(mujoco.mjtObj.mjOBJ_BODY)):
                turn = data.xmat[int(m.eq_obj2id[i])].reshape(3, 3)
                m.eq_data[i, 3:6] += turn.T @ rest[of == i]

    def _places(self, at: Array) -> dict[str, float]:
        names = [mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_JOINT, j)
                 for j in range(self.model.njnt) if int(self.model.jnt_dofadr[j]) in self.dofs]
        return dict(zip(names, map(float, at), strict=True))

    def _pose(self, at: Array) -> str:
        return ", ".join(f"{n} = {v:.4g}" for n, v in self._places(at).items())

    def ride(self, data: mujoco.MjData, dof: int) -> Array:
        """How fast every joint moves when joint ``dof`` moves at 1 and nothing else is driven."""
        out = np.zeros(self.model.nv)
        out[dof] = 1.0
        if self.active:
            jacobian, _ = self._rows(data)
            out[self.free] = -np.linalg.lstsq(jacobian[:, self.free], jacobian[:, dof],
                                              rcond=1e-10)[0]
        return out

    def swings(self, data: mujoco.MjData) -> Array:
        """The motions that are left when the given joints stand still: one column each. Empty when
        they determine every joint."""
        jacobian = self._rows(data)[0][:, self.free] if self.active else np.zeros(
            (0, len(self.free)))
        out = np.zeros((self.model.nv, len(self.free)))
        rank = 0
        if len(self.free):
            basis = np.eye(len(self.free))
            if len(jacobian):
                _, sizes, basis = np.linalg.svd(jacobian)
                rank = int(np.sum(sizes > 1e-9 * max(float(sizes.max()), 1e-12)))
            out[self.free] = basis.T
        return np.asarray(out[:, rank:])

    def share(self, data: mujoco.MjData, needed: Array) -> Array:
        """What the constraints supply of the generalised force ``needed`` when nothing drives the
        free joints. The rest is up to the drives."""
        if not self.active:
            return np.zeros(self.model.nv)
        jacobian, _ = self._rows(data)
        force = np.linalg.lstsq(jacobian[:, self.free].T, needed[self.free], rcond=1e-10)[0]
        out: Array = jacobian.T @ force
        return out

    def acting(self, data: mujoco.MjData) -> Array:
        """Generalised force of the constraints in the last solved step of a simulation."""
        jacobian, _ = self._rows(data)
        rows = np.flatnonzero(data.efc_type == mujoco.mjtConstraint.mjCNSTR_EQUALITY)
        out: Array = jacobian.T @ data.efc_force[rows]
        return out


def couplings_only(model: mujoco.MjModel) -> mujoco.MjModel:
    """The machine with the couplings of the file and no other constraint."""
    out = copy.copy(model)
    out.opt.disableflags = int(
        mujoco.mjtDisableBit.mjDSBL_CONTACT | mujoco.mjtDisableBit.mjDSBL_ACTUATION
        | mujoco.mjtDisableBit.mjDSBL_LIMIT | mujoco.mjtDisableBit.mjDSBL_FRICTIONLOSS)
    return out


def _dofs(model: mujoco.MjModel, joints: Iterable[int]) -> list[int]:
    return [int(model.jnt_dofadr[j]) for j in joints]


def loose_joints(model: mujoco.MjModel, given: Iterable[int]) -> list[int]:
    """Joints that can still move when the joints ``given`` stand still."""
    given = list(given)
    others = [j for j in range(model.njnt) if j not in given]
    if not model.neq:
        return others
    tied = couplings_only(model)
    found = set(others)
    # a dead centre looks loose for a moment: look at two places
    for nudge in (0.0, 0.03):
        couplings, data = Couplings(tied, _dofs(model, given)), mujoco.MjData(tied)
        data.qpos[:] = model.qpos0
        for at, most in couplings.own:
            data.qpos[at] += nudge * most / STEP_ANGLE
        try:
            couplings.close(data)
        except CouplingError:
            continue
        moving = np.abs(couplings.swings(data)).max(axis=1, initial=0.0)
        found &= {j for j in others if moving[int(model.jnt_dofadr[j])] > LOOSE}
    return sorted(found)


def independent_joints(model: mujoco.MjModel, given: Iterable[int]) -> list[int]:
    """The joints to drive next to those ``given`` so that nothing is left loose and no two drives
    are tied to each other. Of a mimic pair the one that leads is preferred."""
    given = list(given)
    after = {int(model.eq_obj1id[i]) for i in range(model.neq)
             if int(model.eq_type[i]) == int(mujoco.mjtEq.mjEQ_JOINT)
             and int(model.eq_obj2id[i]) >= 0}
    out: list[int] = []
    while loose := loose_joints(model, [*given, *out]):
        out.append(min(loose, key=lambda j: (j in after, j)))
    return sorted(out)


def moved_by(model: mujoco.MjModel, given: Iterable[int], joint: int) -> set[int]:
    """The joints that move when ``joint``, one of ``given``, moves and the others stand still."""
    given = list(given)
    if not model.neq:
        return {joint}
    tied, out = couplings_only(model), {joint}
    for nudge in (0.0, 0.03):  # at a dead centre a joint may stand still for a moment
        couplings, data = Couplings(tied, _dofs(model, given)), mujoco.MjData(tied)
        for at, most in couplings.own:
            data.qpos[at] += nudge * most / STEP_ANGLE
        try:
            couplings.close(data)
        except CouplingError:
            continue
        ride = np.abs(couplings.ride(data, int(model.jnt_dofadr[joint])))
        out |= {j for j in range(model.njnt) if ride[int(model.jnt_dofadr[j])] > LOOSE}
    return out


def fighting(model: mujoco.MjModel, given: Iterable[int]) -> bool:
    """True when the couplings of the file tie joints of ``given`` to each other."""
    if not model.neq:
        return False
    tied = couplings_only(model)
    data = mujoco.MjData(tied)
    mujoco.mj_fwdPosition(tied, data)
    couplings = Couplings(tied, _dofs(model, given))
    jacobian = couplings._rows(data)[0]
    if not len(jacobian) or not couplings.dofs:
        return False
    blocked = jacobian[:, couplings.dofs]  # what the free joints cannot make up for
    if couplings.free:
        free = jacobian[:, couplings.free]
        blocked = blocked - free @ np.linalg.lstsq(free, blocked, rcond=1e-10)[0]
    # each coupling against its own size: small linkages count as much as large ones
    of = data.efc_id[np.flatnonzero(data.efc_type == mujoco.mjtConstraint.mjCNSTR_EQUALITY)]
    return any(float(np.abs(blocked[of == i]).max()) > TIED * float(np.abs(jacobian[of == i]).max())
               for i in np.unique(of))
