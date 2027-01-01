"""``MechanicalModel``: a validated model file bound to its geometry and dynamics model."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import mujoco
import numpy as np
import yaml
from pydantic import ValidationError

from motionproof.core.files import write_atomic
from motionproof.core.schema import MechanicalModelSpec
from motionproof.manufacturing.variants import Variant, nominal_values, resolve_variant
from motionproof.simulation.couplings import CouplingError, Couplings, loose_joints
from motionproof.simulation.engine import Engine, SimResult, apply_axes
from motionproof.simulation.tasks import _Task

JOINT_TYPES = {0: "free", 1: "ball", 2: "prismatic", 3: "revolute"}  # mujoco.mjtJoint


class ModelError(ValueError):
    pass


def _safe_child(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if root.resolve() not in path.parents and path != root.resolve():
        raise ModelError(f"path {relative!r} escapes the model directory")
    return path


class MechanicalModel:
    """A mechanical model: specification + geometry inventory + MuJoCo dynamics model."""

    def __init__(self, spec: MechanicalModelSpec, directory: Path):
        self.spec = spec
        self.directory = directory
        self.inventory: dict[str, Any] = {}
        src = spec.source
        self.xml_path: Path | None = None
        self.mj_model: mujoco.MjModel | None = None
        self.floating: list[str] = []  # bodies with a free joint in the file, which are held here
        self.geometry_dir = directory / "geometry"
        if src.kind == "reference_design":
            from motionproof.reference import nema17_arm

            if src.generator != nema17_arm.GENERATOR:
                raise ModelError(f"unknown reference generator {src.generator!r}")
            if not (self.geometry_dir / "inventory.json").is_file():
                nema17_arm.write_geometry(self.geometry_dir, src.parameters or None)
            self.xml_path = self.geometry_dir / "model.xml"
        elif src.kind in ("mjcf", "urdf"):
            if not src.file:
                raise ModelError("source.file is required for mjcf/urdf models")
            self.xml_path = _safe_child(directory, src.file)
        inv = self.geometry_dir / "inventory.json"
        if inv.is_file():
            self.inventory = json.loads(inv.read_text(encoding="utf-8"))
        if self.xml_path is not None:
            if not self.xml_path.is_file():
                raise ModelError(f"dynamics model file not found: {self.xml_path}")
            try:
                self.mj_model = mujoco.MjModel.from_xml_path(str(self.xml_path))
                if np.any(self.mj_model.jnt_type == mujoco.mjtJoint.mjJNT_FREE):
                    from motionproof.cad.robots import fix_floating

                    parsed = mujoco.MjSpec.from_file(str(self.xml_path))
                    self.floating = fix_floating(parsed)
                    self.mj_model = parsed.compile()
            except ValueError as exc:
                raise ModelError(
                    f"MuJoCo could not compile {self.xml_path.name}: {exc}") from exc
        self._engine: Engine | None = None

    # ------------------------------------------------------------------ loading

    @classmethod
    def load(cls, path: str | Path) -> MechanicalModel:
        p = Path(path)
        if p.is_dir():
            p = p / "model.yaml"
        if not p.is_file():
            raise ModelError(f"model file not found: {p}")
        try:
            raw = yaml.safe_load(p.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ModelError(f"{p.name} is not valid YAML: {exc}") from exc
        return cls.from_dict(raw, p.parent)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], directory: str | Path) -> MechanicalModel:
        try:
            spec = MechanicalModelSpec.model_validate(raw)
        except ValidationError as exc:
            lines = [f"  {'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
            raise ModelError("invalid model definition:\n" + "\n".join(lines)) from exc
        return cls(spec, Path(directory))

    def with_drives(self, drives: dict[str, Any]) -> MechanicalModel:
        """A copy of this model with other drive trains (what-if runs; nothing is saved).

        The MuJoCo model is shared, not recompiled: drives change only the drive-train state.
        """
        raw = self.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
        raw["drives"] = drives
        try:
            spec = MechanicalModelSpec.model_validate(raw)
        except ValidationError as exc:
            lines = [f"  {'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
            raise ModelError("invalid drive definition:\n" + "\n".join(lines)) from exc
        other = copy.copy(self)
        other.spec = spec
        other._engine = None
        return other

    def save(self) -> Path:
        path = self.directory / "model.yaml"
        data = self.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
        return write_atomic(path, yaml.safe_dump(data, sort_keys=False))

    # ------------------------------------------------------------------ identity

    @property
    def fingerprint(self) -> str:
        """Hash of the specification and the dynamics model file."""
        h = hashlib.sha256()
        data = self.spec.model_dump(mode="json", by_alias=True)
        for key in ("geometry_effects", "joint_axes", "mechanism"):
            if not data[key]:  # unused: the fingerprint of an existing model does not change
                del data[key]
        for drive in data["drives"].values():
            for key in ("travel_per_rev", "thermal_expansion"):
                if drive["gearbox"][key] is None:
                    del drive["gearbox"][key]
            for key in ("thermal_time_constant", "winding_housing_resistance",
                        "winding_time_constant", "max_winding_temperature"):
                if drive["motor"][key] is None:
                    del drive["motor"][key]
        for body in data.get("mechanism", {}).get("bodies", []):
            if body["motion"] == "revolute":
                del body["motion"]
        h.update(json.dumps(data, sort_keys=True).encode())
        if self.xml_path is not None:
            h.update(self.xml_path.read_bytes())
        return h.hexdigest()[:16]

    def geometry_fingerprint(self) -> str:
        h = hashlib.sha256()
        for f in sorted(self.geometry_dir.rglob("*")):
            if "as-made" in f.relative_to(self.geometry_dir).parts:
                continue  # regenerated variants: made from the model, not part of it
            if f.is_file() and f.suffix.lower() in {".stl", ".step", ".stp", ".obj", ".xml"}:
                h.update(f.name.encode())
                h.update(f.read_bytes())
        return h.hexdigest()[:16]

    # ------------------------------------------------------------------ behaviour

    @property
    def engine(self) -> Engine:
        if self.mj_model is None:
            raise ModelError("this model is geometry only: attach a dynamics model (MJCF or "
                             "URDF) before simulating")
        if self._engine is None:
            self._engine = Engine(self.spec, self.mj_model)
        return self._engine

    def nominal_variant(self) -> Variant:
        return resolve_variant(self.spec, nominal_values(self.spec))

    def variant(self, values: dict[str, float]) -> Variant:
        unknown = sorted(set(values) - {t.id for t in self.spec.tolerances})
        if unknown:
            raise ModelError(f"no tolerance is named {', '.join(map(repr, unknown[:5]))}")
        return resolve_variant(self.spec, {**nominal_values(self.spec), **values})

    def simulate(self, task: _Task, values: dict[str, float] | None = None,
                 keep_trace: bool = True) -> SimResult:
        return self.engine.run(self.variant(values or {}), task, keep_trace)

    def joint_names(self) -> list[str]:
        if self.mj_model is None:
            return []
        return [mujoco.mj_id2name(self.mj_model, mujoco.mjtObj.mjOBJ_JOINT, i)
                for i in range(self.mj_model.njnt)]

    def body_poses(self, pose: dict[str, float] | None = None,
                   values: dict[str, float] | None = None) -> dict[str, Any]:
        """World pose of every body for a joint configuration (viewer and comparison).

        With ``values`` the joint misalignment of that manufactured variant is applied.
        """
        if self.mj_model is None:
            return {"bodies": {}}
        if values is None or not (self.spec.drives or self.spec.joint_axes):
            model = self.mj_model
        elif self.spec.drives:
            model = self.engine.build_model(self.variant(values), 0.0)
        else:  # a mechanism without a drive yet
            model = copy.copy(self.mj_model)
            apply_axes(model, self.variant(values))
        data = mujoco.MjData(model)
        for name, value in {**self.spec.held_joints, **(pose or {})}.items():
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            if jid < 0:
                raise ModelError(f"unknown joint {name!r}")
            data.qpos[model.jnt_qposadr[jid]] = value
        follow: set[int] = set()
        if model.neq and self.spec.drives:  # the joints of a linkage follow the driven ones
            own = [j for j, name in enumerate(self.joint_names())
                   if name in self.spec.drives or name in self.spec.held_joints]
            place, loose = np.array(data.qpos), loose_joints(model, own)
            follow = set(range(model.njnt)) - set(own) - set(loose)
            try:
                Couplings(model, [int(model.jnt_dofadr[j]) for j in [*own, *loose]]).close(data)
            except CouplingError:  # shown torn apart, as the sliders put it
                data.qpos[:] = place
        mujoco.mj_kinematics(model, data)
        bodies = {}
        for b in range(model.nbody):
            name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, b) or "world"
            bodies[name] = {"pos": data.xpos[b].tolist(), "quat": data.xquat[b].tolist()}
        joints = []
        for j in range(model.njnt):
            joints.append({
                "name": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j),
                "type": JOINT_TYPES[int(model.jnt_type[j])],
                "anchor": data.xanchor[j].tolist(), "axis": data.xaxis[j].tolist(),
                "range": model.jnt_range[j].tolist() if model.jnt_limited[j] else None,
                "driven": mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j)
                in self.spec.drives, "follows": j in follow,
                "value": float(data.qpos[model.jnt_qposadr[j]])})
        return {"bodies": bodies, "joints": joints}
