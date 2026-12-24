"""Joints that follow others: mimic joints and the passive joints of closed linkages.

A model file ties them with equality constraints. Only the driven and held joints of a pose are
given, so the others have to be moved to where the constraints want them, and the drives carry their
share of the load. With the Jacobian J of the constraints and forces lambda in them, the joints that
nothing drives are in balance when ``J_free' lambda`` supplies all they need; the drives then supply
what is left, ``tau = needed - J' lambda`` (principle of virtual work).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import mujoco
import numpy as np

Array = np.ndarray[Any, np.dtype[np.float64]]


class Couplings:
    """The equality constraints of ``model``, seen from the joints in ``given`` (dof numbers)."""

    def __init__(self, model: mujoco.MjModel, given: Iterable[int]) -> None:
        self.model = model
        taken = set(given)
        self.free = [i for i in range(model.nv) if i not in taken]
        self.active = bool(model.neq) and bool(self.free)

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

    def close(self, data: mujoco.MjData) -> None:
        """Move the joints that are not given until the constraints hold (Newton's method)."""
        if not self.active:
            return
        for _ in range(50):
            mujoco.mj_fwdPosition(self.model, data)
            jacobian, off = self._rows(data)
            if not len(off) or float(np.abs(off).max()) < 1e-12:
                return
            step = np.zeros(self.model.nv)
            step[self.free] = -np.linalg.lstsq(jacobian[:, self.free], off, rcond=1e-10)[0]
            mujoco.mj_integratePos(self.model, data.qpos, step, 1.0)

    def ride(self, data: mujoco.MjData, dof: int) -> Array:
        """How fast every joint moves when joint ``dof`` moves at 1 and nothing else is driven."""
        out = np.zeros(self.model.nv)
        out[dof] = 1.0
        if self.active:
            jacobian, _ = self._rows(data)
            out[self.free] = -np.linalg.lstsq(jacobian[:, self.free], jacobian[:, dof],
                                              rcond=1e-10)[0]
        return out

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


def followers(model: mujoco.MjModel) -> set[int]:
    """Joints that the constraints of the file tie to others: they are not free to swing."""
    out: set[int] = set()
    for i in range(model.neq):
        first, second = int(model.eq_obj1id[i]), int(model.eq_obj2id[i])
        if not model.eq_active0[i]:
            continue
        kind = int(model.eq_type[i])
        if kind == int(mujoco.mjtEq.mjEQ_JOINT):
            out |= {j for j in (first, second) if j >= 0}
        elif kind in (int(mujoco.mjtEq.mjEQ_CONNECT), int(mujoco.mjtEq.mjEQ_WELD)):
            sites = int(model.eq_objtype[i]) == int(mujoco.mjtObj.mjOBJ_SITE)
            for body in (int(model.site_bodyid[b]) if sites else b for b in (first, second)):
                while body > 0:  # every joint of the loop
                    start = int(model.body_jntadr[body])
                    out |= set(range(start, start + int(model.body_jntnum[body])))
                    body = int(model.body_parentid[body])
    return out
