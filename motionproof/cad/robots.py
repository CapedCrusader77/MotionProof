"""URDF and MJCF files that refer to other files: meshes, includes, ``package://`` paths.

A robot description is a folder. Its model file names meshes in subfolders, by a ROS package path or
through ``<include>``, and often in formats MuJoCo cannot read. ``assemble`` finds what is there and
returns three things:

* the compiled model, for the inventory and the pictures;
* one self-contained MJCF text with the bodies, joints and masses of that model and without its
  meshes, which is what simulations load. It is compiled again and compared with the original;
* the files used, to keep next to the model.

Files are only taken from inside ``root``. An upload can therefore not name files of the server.
"""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote

import mujoco
import numpy as np

from motionproof.cad.importers import ImportFailure, quote_name

Array = np.ndarray[Any, np.dtype[np.float64]]
MESHES = {".stl", ".obj", ".msh"}  # the formats MuJoCo reads
MAX_LISTED = 5000  # files looked at below the folder of the model
VAGUE = {"robot", "model", "scene", "main", "urdf", "mjcf"}  # file names that name no machine
UPWARDS = 4  # folders above the model in which a package:// path is looked for


@dataclass
class Assembled:
    drawing: mujoco.MjModel
    dynamics: mujoco.MjModel
    text: str | None  # None: the file stands alone and is used as it is
    files: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    limits: dict[str, dict[str, float]] = field(default_factory=dict)  # effort, velocity per joint
    name: str | None = None  # what the file calls the machine, when its own name says nothing
    collision: bool = True  # draw collision shapes also where a body has shapes made for looking

    def shapes(self, body: int) -> list[int]:
        """The shapes to draw for ``body``."""
        m = self.drawing
        own = [g for g in range(m.ngeom) if int(m.geom_bodyid[g]) == body]
        looks = [g for g in own if m.geom_contype[g] == 0 and m.geom_conaffinity[g] == 0]
        return own if self.collision or not looks else looks


def _parts(name: str) -> tuple[str, ...]:
    for scheme in ("package://", "model://", "file://"):
        name = name.removeprefix(scheme)
    return tuple(p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("/", "."))


def _listed(names: Iterable[str], limit: int = 4) -> str:
    unique = list(dict.fromkeys(PurePosixPath(n.replace("\\", "/")).name for n in names))
    more = f" and {len(unique) - limit} more" if len(unique) > limit else ""
    return ", ".join(unique[:limit]) + more


class _Files:
    """Finds the files a model refers to. ``root`` None: the user's own disk, not an upload."""

    def __init__(self, main: Path, root: Path | None) -> None:
        self.main = main.resolve()
        self.root = root.resolve() if root else None
        self.name = unquote(main.name) if root else main.name
        self.used: list[Path] = [self.main]
        self._index: dict[str, list[tuple[tuple[str, ...], Path]]] | None = None

    def _allowed(self, path: Path) -> Path | None:
        path = path.resolve()
        if self.root is not None and self.root not in path.parents:
            return None
        return path if path.is_file() else None

    def _candidates(self, name: str, folder: str) -> Iterable[Path]:
        here = self.main.parent
        if self.root is not None:  # uploaded files are stored under quoted names
            scheme = next((s for s in ("package://", "model://") if name.startswith(s)), "")
            name = scheme + "/".join(quote_name(p) for p in name.removeprefix(scheme).replace(
                "\\", "/").split("/"))
            folder = "/".join(quote_name(p) for p in folder.replace("\\", "/").split("/"))
        parts = _parts(name)
        if name.startswith(("package://", "model://")):
            for above in (here, *here.parents[:UPWARDS]):
                yield above.joinpath(*parts)
                if parts and above.name == parts[0]:
                    yield above.joinpath(*parts[1:])
        else:
            plain = name.removeprefix("file://").replace("\\", "/")
            yield here / folder.replace("\\", "/") / plain
            yield here / plain

    def _by_name(self, parts: tuple[str, ...]) -> Path | None:
        """The file whose path ends most like ``parts``: an upload may come without its folders."""
        if self._index is None:
            self._index = {}
            top, seen = self.root or self.main.parent, 0
            for folder, folders, names in os.walk(top):
                folders[:] = sorted(f for f in folders if not f.startswith("."))
                for n in sorted(names):
                    p = Path(folder) / n
                    key = tuple((unquote(x) if self.root else x).lower()
                                for x in p.relative_to(top).parts)
                    self._index.setdefault(key[-1], []).append((key, p))
                seen += len(names)
                if seen > MAX_LISTED:
                    break
        wanted = tuple(p.lower() for p in parts)
        best: list[Path] = []
        length = 0
        for key, path in self._index.get(wanted[-1], []) if wanted else []:
            same = 1  # trailing parts of the two paths that agree
            while same < min(len(key), len(wanted)) and key[-1 - same] == wanted[-1 - same]:
                same += 1
            if same > length:
                best, length = [path], same
            elif same == length:
                best.append(path)
        if len(best) > 1 and len({p.read_bytes() for p in best}) > 1:
            raise ImportFailure(
                f"{self.name} names {'/'.join(parts)}, and there are {len(best)} different "
                f"files of that name. Import the folder of the model instead of single files.")
        return self._allowed(best[0]) if best else None

    def find(self, name: str, folder: str = "") -> Path | None:
        if not name:
            return None
        found = None
        for candidate in self._candidates(name, folder):
            found = self._allowed(candidate)
            if found:
                break
        found = found or self._by_name(_parts(name))
        if found and found not in self.used:
            self.used.append(found)
        return found


    def mesh(self, name: str, folder: str = "") -> Path | None:
        """A mesh file that MuJoCo can read."""
        return self.find(name, folder) if _suffix(name) in MESHES else None


def _suffix(name: str) -> str:
    return PurePosixPath(name.replace("\\", "/")).suffix.lower()


def _parse(path: Path) -> ET.Element:
    data = path.read_bytes()
    start = data.find(b"<?xml")
    if start > 0 and b"<" not in re.sub(rb"<!--.*?-->", b"", data[:start], flags=re.S):
        data = data[start:]  # blank lines or comments before the declaration
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ImportFailure(f"{unquote(path.name)} is not valid XML: {exc}") from exc
    if any("xacro" in e.tag for e in root.iter() if isinstance(e.tag, str)):
        raise ImportFailure(f"{unquote(path.name)} is a xacro template, not a finished URDF. "
                            "Expand it first: xacro robot.urdf.xacro > robot.urdf")
    return root


TRIPLES = ("xyz", "rpy", "scale")
BALL = 2700.0  # kg/m3


def _tidy(files: _Files, urdf: ET.Element) -> list[str]:
    """Puts right what other programs overlook in a URDF and MuJoCo refuses. Whatever changes a
    number is said in a warning."""
    said: list[str] = []
    cut = 0
    for element in urdf.iter():
        for key in TRIPLES:
            text = element.get(key)
            if text is None:
                continue
            try:
                numbers = [float(v) for v in re.split(r"[,\s]+", text.strip())]
            except ValueError:
                hint = " It looks like xacro: expand the file first." if "$" in text else ""
                raise ImportFailure(f"{files.name}: {key}={text!r} is no list of numbers."
                                    f"{hint}") from None
            if len(numbers) > 3:
                cut += 1
            element.set(key, " ".join(repr(v) for v in numbers[:3]))
        axes = element.findall("axis")
        for extra in axes[1:]:
            if extra.attrib == axes[0].attrib:
                element.remove(extra)
    if cut:
        said.append(f"{cut} vectors have more than three numbers: the first three were used")
    moving = {child.get("link") for joint in urdf.findall("joint") if joint.get("type") != "fixed"
              for child in joint.findall("child")}
    bent, balls, light = [], [], []
    for link in urdf.findall("link"):
        name = link.get("name", "")
        inertial = link.find("inertial")
        stated = None if inertial is None else inertial.find("mass")
        mass = _number(files, name, stated, "value") if stated is not None else 0.0
        if mass <= 0:
            if name in moving and (inertial is not None or link.find("collision") is None):
                if inertial is not None:
                    link.remove(inertial)
                inertial = ET.SubElement(link, "inertial")
                ET.SubElement(inertial, "mass", {"value": "1e-6"})
                _set_inertia(inertial, np.eye(3) * 1e-9)
                light.append(name)
            continue
        assert inertial is not None
        given = inertial.find("inertia")
        if given is None:
            values, axes_ = np.zeros(3), np.eye(3)
        else:
            i = {k: _number(files, name, given, k)
                 for k in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")}
            values, axes_ = np.linalg.eigh(np.array([
                [i["ixx"], i["ixy"], i["ixz"]], [i["ixy"], i["iyy"], i["iyz"]],
                [i["ixz"], i["iyz"], i["izz"]]]))
        if values.max() <= 0:
            radius = (3 * mass / (4 * np.pi * BALL)) ** (1 / 3)
            _set_inertia(inertial, np.eye(3) * 0.4 * mass * radius**2)
            balls.append(name)
        elif values[0] < 1e-9 * values[2] or values[0] + values[1] < values[2] * (1 - 1e-9):
            values = np.maximum(values, 1e-6 * values[2])
            values[:2] += max(values[2] * (1 + 1e-6) - values[0] - values[1], 0.0) / 2
            _set_inertia(inertial, axes_ @ np.diag(values) @ axes_.T)
            bent.append(name)
    if bent:
        said.append(f"no solid body can have the inertia stated for {_some(bent)}: the smaller "
                    "moments were raised to the least that is possible")
    if balls:
        said.append(f"{_some(balls)}: a mass without an inertia. That of a solid aluminium ball of "
                    "the same mass was used")
    if light:
        said.append(f"{_some(light)}: moves but has no mass. A negligible one (1 mg) was used")
    return said


def _number(files: _Files, link: str, element: ET.Element, key: str) -> float:
    text = element.get(key, "0")
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ImportFailure(f"{files.name}: the {element.tag} of link {link!r} has {key}={text!r}, "
                            "which is no number") from None
    return value


def _set_inertia(inertial: ET.Element, tensor: Array) -> None:
    for old in inertial.findall("inertia"):
        inertial.remove(old)
    t = 0.5 * (tensor + tensor.T)
    ET.SubElement(inertial, "inertia", {k: repr(float(t[at])) for k, at in (
        ("ixx", (0, 0)), ("iyy", (1, 1)), ("izz", (2, 2)), ("ixy", (0, 1)), ("ixz", (0, 2)),
        ("iyz", (1, 2)))})


def _some(names: list[str]) -> str:
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


# elements whose files are looked up here, before MuJoCo sees them; it opens those of any other
# element by itself, wherever they are on the disk
LOOKED_UP = {"mesh", "texture", "hfield", "skin"}


def _only_own_files(files: _Files, tree: ET.Element) -> None:
    for element in tree.iter():
        if element.tag in LOOKED_UP:
            continue
        if element.tag in ("include", "extension") or any(k.startswith("file")
                                                          for k in element.attrib):
            raise ImportFailure(
                f"{files.name}: <{element.tag}> refers to another file in a way that is not "
                "supported. Load the model in MuJoCo and save it as one file "
                "(mj_saveLastXML), then import that.")


def _inline(files: _Files, element: ET.Element, seen: set[Path] | None = None) -> bool:
    """Puts the contents of included files where the <include> stands; True when there was one.
    As in MuJoCo, a file can be included once."""
    seen = {files.main} if seen is None else seen
    found = False
    for parent in list(element.iter()):
        for at, inc in reversed([(i, e) for i, e in enumerate(parent) if e.tag == "include"]):
            name = inc.get("file", "")
            path = files.find(name)
            if path is None:
                raise ImportFailure(f"{files.name} includes {name!r}, which was not found. Import "
                                    "the whole folder of the model.")
            if path in seen:
                raise ImportFailure(f"{files.name} includes {name!r} more than once")
            seen.add(path)
            content = _parse(path)
            _inline(files, content, seen)
            parent.remove(inc)
            for child in reversed(list(content)):
                parent.insert(at, child)
            found = True
    return found


def _mesh_bytes(path: Path) -> bytes:
    """The content of a mesh file; an STL in text form is turned into the binary form."""
    data = path.read_bytes()
    if path.suffix.lower() != ".stl" or not data[:80].lstrip().startswith(b"solid"):
        return data
    if len(data) >= 84 and len(data) == 84 + 50 * int.from_bytes(data[80:84], "little"):
        return data  # a binary file whose header happens to start with "solid"
    import trimesh

    mesh: Any = trimesh.load(io.BytesIO(data), file_type="stl", force="mesh")
    binary: Any = mesh.export(file_type="stl")
    return bytes(binary)


def _carries_mass(spec: Any, geom: Any) -> bool:
    """True when the mass or inertia of a moving body is computed from this shape."""
    if geom.mass == 0 or geom.density == 0:
        return False
    body = geom.parent
    always = spec.compiler.inertiafromgeom == mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_TRUE
    if (body.explicitinertial and not always) or \
            spec.compiler.inertiafromgeom == mujoco.mjtInertiaFromGeom.mjINERTIAFROMGEOM_FALSE:
        return False
    while body is not None and body.name != "world":
        if body.joints:
            return True
        body = body.parent
    return False


def _unique_meshes(urdf: ET.Element) -> dict[str, str]:
    """MuJoCo knows the mesh of a URDF by its bare file name, and takes visual/link0.stl for
    collision/link0.stl. Gives every file (and scale) a name of its own; returns the old ones."""
    names: dict[tuple[str, str], str] = {}
    for mesh in urdf.iter("mesh"):
        old = mesh.get("filename", "")
        key = (old, mesh.get("scale", ""))
        names.setdefault(key, f"{len(names)}_{'_'.join(_parts(old)[-1:]) or 'mesh'}")
        mesh.set("filename", names[key])
    return {new: old for (old, _), new in names.items()}


def _compile(files: _Files, text: str, renamed: dict[str, str],
             ) -> tuple[Any, mujoco.MjModel, list[str], list[str], bool]:
    """Compile ``text`` with the meshes that can be found and read. Also returns the names of the
    other meshes and of the bodies that floated, and whether anything without a name got one."""
    left_out: list[str] = []
    try:
        spec = mujoco.MjSpec.from_string(text)
        folder, assets = spec.meshdir or "", {}
        for mesh in list(spec.meshes):
            if not mesh.file:
                continue  # vertices or a primitive given in the model file itself
            file = renamed.get(mesh.file, mesh.file)
            path = files.mesh(file, folder)
            # shapes refer to a mesh without a name by the file name in the model file
            mesh.name = mesh.name or PurePosixPath(*_parts(mesh.file)).stem
            if path is not None:
                content = _mesh_bytes(path)
                # MuJoCo caches meshes under their name for the whole process: the name has to
                # belong to this content, or the next robot gets the meshes of this one
                key = hashlib.sha256(content).hexdigest()[:32] + _suffix(file)
                assets[key], mesh.file = content, key
                continue
            for geom in [g for g in spec.geoms if g.meshname == mesh.name]:
                if _carries_mass(spec, geom):
                    raise ImportFailure(
                        f"{files.name}: the mass of {geom.parent.name or 'a body'!r} follows "
                        f"from the mesh {file!r}, which was not found or cannot be read (STL, OBJ "
                        "and MSH can). Import the whole folder of the model, or state an "
                        "<inertial> for that body.")
                spec.delete(geom)
            left_out.append(file)
            spec.delete(mesh)
        _drop_pictures(spec)
        named = _name_all(spec)
        floating = fix_floating(spec)
        spec.meshdir, spec.strippath, spec.assets = "", False, assets
        spec.compiler.saveinertial = True
        try:
            model = spec.compile()
        except ValueError as exc:
            if "balanceinertia" not in str(exc):
                raise
            spec.compiler.balanceinertia = True  # an impossible inertia in an MJCF file
            model = spec.compile()
        return spec, model, left_out, floating, named
    except ImportFailure:
        raise
    except (ValueError, mujoco.FatalError) as exc:
        raise ImportFailure(f"MuJoCo could not compile {files.name}: {exc}") from exc


def fix_floating(spec: Any) -> list[str]:
    """Nail down bodies that float: contacts are not simulated, so they would fall for ever.
    Returns their names."""
    loose = [j for j in spec.joints if j.type == mujoco.mjtJoint.mjJNT_FREE]
    bodies = [str(j.parent.name) for j in loose]
    for joint in loose:
        for group in (spec.actuators, spec.sensors, spec.equalities):
            for item in [i for i in group if joint.name and joint.name in (
                    getattr(i, "target", None), getattr(i, "objname", None),
                    getattr(i, "name1", None), getattr(i, "name2", None))]:
                spec.delete(item)
        spec.delete(joint)
    if loose:
        for key in list(spec.keys):  # their positions no longer fit
            spec.delete(key)
    return bodies


def _name_all(spec: Any) -> bool:
    """Drives and reports refer to joints and bodies by name: give one to those without."""
    named = False
    for kind, items in (("body", spec.bodies), ("joint", spec.joints)):
        taken = {item.name for item in items}
        for i, item in enumerate(items):
            if not item.name:
                name = f"{kind}_{i}"
                while name in taken:
                    name += "_"
                taken.add(name)
                item.name, named = name, True
    return named


def _drop_pictures(spec: Any) -> None:
    """Textures, height fields and skins change nothing about how a machine moves."""
    for item in (*spec.geoms, *spec.sites, *spec.tendons):
        item.material = ""
    for geom in [g for g in spec.geoms if g.type == mujoco.mjtGeom.mjGEOM_HFIELD]:
        spec.delete(geom)
    for group in (spec.materials, spec.textures, spec.hfields, spec.skins):
        for item in list(group):
            spec.delete(item)


def _without_frames(root: ET.Element, model: mujoco.MjModel) -> None:
    """Takes the contents of every <frame> out of it. The compiled poses that are written for bodies
    and joints include the frame; sites and shapes get theirs here."""
    poses = {"site": (model.nsite, mujoco.mjtObj.mjOBJ_SITE, model.site_pos, model.site_quat),
             "geom": (model.ngeom, mujoco.mjtObj.mjOBJ_GEOM, model.geom_pos, model.geom_quat)}
    while any(True for _ in root.iter("frame")):
        for parent in list(root.iter()):
            for at, frame in reversed([(i, e) for i, e in enumerate(parent) if e.tag == "frame"]):
                parent.remove(frame)
                inside = []
                for child in frame:
                    if style := frame.get("childclass"):
                        key = "childclass" if child.tag in ("body", "frame") else "class"
                        child.attrib.setdefault(key, style)
                    if child.tag in poses:
                        count, kind, pos, quat = poses[child.tag]
                        i = mujoco.mj_name2id(model, kind, child.get("name", ""))
                        if not 0 <= i < count:
                            continue  # nothing can refer to it
                        for other in ("axisangle", "euler", "xyaxes", "zaxis", "fromto"):
                            child.attrib.pop(other, None)
                        child.set("pos", _numbers(pos[i]))
                        child.set("quat", _numbers(quat[i]))
                    elif child.tag not in ("body", "joint", "freejoint", "frame"):
                        continue  # cameras and lights
                    inside.append(child)
                for child in reversed(inside):
                    parent.insert(at, child)


def _numbers(values: Any) -> str:
    return " ".join(repr(float(v)) for v in np.atleast_1d(values))


def _self_contained(spec: Any, model: mujoco.MjModel) -> str:
    """MJCF of ``model`` without meshes. MuJoCo writes six digits: the numbers that place and
    weigh the bodies are written again in full from the compiled model."""
    root = ET.fromstring(spec.to_xml())
    for section in ("asset", "sensor", "keyframe", "contact", "visual", "statistic", "deformable",
                    "custom"):
        for element in root.findall(section):
            root.remove(element)
    for parent in root.iter():
        parent.attrib.pop("material", None)  # a default class may still name one
        for geom in parent.findall("geom"):
            if geom.get("mesh") or geom.get("type") in ("mesh", "hfield", "sdf"):
                parent.remove(geom)
    _without_frames(root, model)
    compiler = root.find("compiler")
    if compiler is None:
        compiler = ET.SubElement(root, "compiler")
    keep = {k: v for k, v in compiler.attrib.items() if k in ("angle", "autolimits")}
    compiler.attrib.clear()
    compiler.attrib.update(keep | {"inertiafromgeom": "false"})
    world = root.find("worldbody")
    bodies = list(world.iter("body")) if world is not None else []
    if len(bodies) != model.nbody - 1:
        raise ImportFailure(f"{spec.modelname}: the bodies could not be written")
    joint = 0
    for i, body in enumerate(bodies, start=1):
        for other in ("axisangle", "euler", "xyaxes", "zaxis"):
            body.attrib.pop(other, None)
        body.set("pos", _numbers(model.body_pos[i]))
        body.set("quat", _numbers(model.body_quat[i]))
        for old in body.findall("inertial"):
            body.remove(old)
        if model.body_mass[i] > 0:
            body.insert(0, ET.Element("inertial", {
                "pos": _numbers(model.body_ipos[i]), "quat": _numbers(model.body_iquat[i]),
                "mass": _numbers(model.body_mass[i]),
                "diaginertia": _numbers(model.body_inertia[i])}))
        for element in body:
            if element.tag in ("joint", "freejoint"):
                if element.tag == "joint" and element.get("type") != "free":
                    element.set("pos", _numbers(model.jnt_pos[joint]))
                    element.set("axis", _numbers(model.jnt_axis[joint]))
                    if model.jnt_limited[joint]:
                        element.set("range", _numbers(model.jnt_range[joint]))
                joint += 1
    ET.indent(root)
    return ET.tostring(root, encoding="unicode") + "\n"


SAME = (("body_parentid", 0.0), ("body_pos", 1e-9), ("body_quat", 1e-9), ("body_ipos", 1e-9),
        ("body_mass", 1e-9), ("jnt_type", 0.0), ("jnt_bodyid", 0.0), ("jnt_pos", 1e-9),
        ("jnt_axis", 1e-9), ("jnt_limited", 0.0), ("jnt_range", 1e-9), ("jnt_stiffness", 1e-5),
        ("dof_damping", 1e-5), ("dof_frictionloss", 1e-5), ("dof_armature", 1e-5),
        ("qpos0", 1e-5), ("qpos_spring", 1e-5), ("eq_type", 0.0), ("tendon_stiffness", 1e-5))


def _inertia(model: mujoco.MjModel) -> np.ndarray:
    """Inertia tensors in the frames of the bodies (principal axes may come in any order)."""
    out = np.zeros((model.nbody, 3, 3))
    turn = np.zeros(9)
    for i in range(model.nbody):
        mujoco.mju_quat2Mat(turn, model.body_iquat[i])
        r = turn.reshape(3, 3)
        out[i] = r @ np.diag(model.body_inertia[i]) @ r.T
    return out


def differences(a: mujoco.MjModel, b: mujoco.MjModel) -> list[str]:
    """What two models disagree on, of everything that decides how they move."""
    out = [n for n in ("nbody", "njnt", "nv", "neq", "ntendon", "nu") if getattr(a, n) !=
           getattr(b, n)]
    if out:
        return out
    for name, tolerance in SAME:
        x, y = np.asarray(getattr(a, name), float), np.asarray(getattr(b, name), float)
        if x.shape != y.shape or not np.allclose(x, y, rtol=tolerance, atol=tolerance * 1e-3):
            out.append(name)
    ia, ib = _inertia(a), _inertia(b)
    if not np.allclose(ia, ib, rtol=1e-9, atol=1e-9 * max(float(np.abs(ia).max()), 1e-12)):
        out.append("body_inertia")
    return out


def _for_drawing(files: _Files, urdf: ET.Element, renamed: dict[str, str]
                 ) -> tuple[ET.Element, list[str]]:
    """The URDF with its visual shapes, which MuJoCo leaves out unless told otherwise. A link whose
    visual shape we can read is drawn with it, any other with its collision shape."""
    shown = ET.fromstring(ET.tostring(urdf))
    left_out: list[str] = []
    for link in shown.iter("link"):
        for visual in link.findall("visual"):
            meshes = [renamed[m.get("filename", "")] for m in visual.iter("mesh")]
            unread = [m for m in meshes if files.mesh(m) is None]
            left_out += unread
            if unread:
                link.remove(visual)
        if link.find("visual") is not None:
            for collision in link.findall("collision"):
                link.remove(collision)
    extension = shown.find("mujoco")
    if extension is None:
        extension = ET.SubElement(shown, "mujoco")
    compiler = extension.find("compiler")
    if compiler is None:
        compiler = ET.SubElement(extension, "compiler")
    compiler.set("discardvisual", "false")
    compiler.set("inertiafromgeom", "false")
    compiler.set("boundmass", "1e-9")  # nothing is computed from the drawing
    compiler.set("boundinertia", "1e-15")
    return shown, left_out


def assemble(main: Path, root: Path | None = None) -> Assembled:
    """Read a URDF or MJCF file with everything it refers to (see the module text)."""
    files = _Files(main, root)
    tree = _parse(main)
    urdf = tree.tag == "robot"
    name = tree.get("name" if urdf else "model") if Path(files.name).stem.lower() in VAGUE else None
    renamed: dict[str, str] = {}
    includes = False
    repaired: list[str] = []
    if urdf:
        repaired = _tidy(files, tree)
        renamed = _unique_meshes(tree)
    else:
        includes = _inline(files, tree)
    _only_own_files(files, tree)
    spec, dynamics, left_out, floating, named = _compile(
        files, ET.tostring(tree, encoding="unicode"), renamed)
    limits = _stated_limits(tree) if urdf else _actuator_limits(dynamics)
    warnings = repaired
    if spec.compiler.balanceinertia and "balanceinertia" not in ET.tostring(tree, "unicode"):
        warnings.append("no solid body can have one of the inertias stated in the file: MuJoCo "
                        "evened its moments out")
    if floating:
        warnings.append(f"{', '.join(floating)} {'floats' if len(floating) == 1 else 'float'} in "
                        "the file and is held in place here, because contacts with the ground are "
                        "not simulated")
    if left_out:
        warnings.append(f"{_count(left_out)} not found or in a format that cannot be read: "
                        f"{_listed(left_out)}. Those shapes are not drawn; masses and inertias "
                        "come from the model file.")
    drawing = dynamics
    if urdf and any(True for _ in tree.iter("visual")):
        shown, hidden = _for_drawing(files, tree, renamed)
        if hidden:
            warnings.append(f"{_count(hidden)} not found or in a format that cannot be read: "
                            f"{_listed(hidden)}. Collision shapes are drawn instead.")
        try:
            _, model, _, _, _ = _compile(files, ET.tostring(shown, encoding="unicode"), renamed)
            drawing = model if model.nbody == dynamics.nbody else dynamics
        except ImportFailure as exc:
            warnings.append(f"the visual shapes could not be read ({exc}): collision shapes are "
                            "drawn")
    alone = not (repaired or named or floating or includes or left_out or len(spec.meshes)
                 or any(e.get("file") for e in tree.iter())) and _loads(main)
    if alone:
        return Assembled(drawing, dynamics, None, files.used, warnings, limits, name, urdf)
    out = _self_contained(spec, dynamics)
    try:
        written = mujoco.MjModel.from_xml_string(out)
    except ValueError as exc:
        raise ImportFailure(f"{files.name}: the copy without meshes does not compile: "
                            f"{exc}") from exc
    wrong = differences(dynamics, written)
    if wrong:
        raise ImportFailure(f"{files.name}: the copy without meshes differs from the original in "
                            f"{', '.join(wrong)}")
    return Assembled(drawing, dynamics, out, files.used, warnings, limits, name, urdf)


def _stated_limits(urdf: ET.Element) -> dict[str, dict[str, float]]:
    """Largest torque (or force) and speed of every joint, as a URDF states them."""
    out: dict[str, dict[str, float]] = {}
    for joint in urdf.findall("joint"):
        limit = joint.find("limit")
        for key in ("effort", "velocity"):
            try:
                value = float(limit.get(key, "0")) if limit is not None else 0.0
            except ValueError:
                continue
            if 0.0 < value < 1e6:
                out.setdefault(joint.get("name", ""), {})[key] = value
    return out


def _actuator_limits(model: mujoco.MjModel) -> dict[str, dict[str, float]]:
    """Largest torque (or force) the actuators of an MJCF file can put on every joint."""
    out: dict[str, dict[str, float]] = {}
    for j in range(model.njnt):
        effort = 0.0
        for a in np.flatnonzero((model.actuator_trntype == mujoco.mjtTrn.mjTRN_JOINT)
                                & (model.actuator_trnid[:, 0] == j)):
            gear = abs(float(model.actuator_gear[a, 0]))
            if model.actuator_forcelimited[a]:
                effort += gear * float(np.abs(model.actuator_forcerange[a]).max())
            elif model.actuator_ctrllimited[a] and \
                    model.actuator_gaintype[a] == mujoco.mjtGain.mjGAIN_FIXED and \
                    model.actuator_biastype[a] == mujoco.mjtBias.mjBIAS_NONE:
                effort += gear * abs(float(model.actuator_gainprm[a, 0])) * float(
                    np.abs(model.actuator_ctrlrange[a]).max())
        if model.jnt_actfrclimited[j]:
            allowed = float(np.abs(model.jnt_actfrcrange[j]).max())
            effort = min(effort, allowed) if effort else allowed
        if 0.0 < effort < 1e6:
            out[str(mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j))] = {"effort": effort}
    return out


def _loads(path: Path) -> bool:
    """True when MuJoCo reads the file just as it is."""
    try:
        mujoco.MjModel.from_xml_path(str(path))
        return True
    except (ValueError, mujoco.FatalError):
        return False


def _count(names: list[str]) -> str:
    n = len(set(names))
    return f"{n} mesh file{'s' if n > 1 else ''}"


def common_folder(files: list[Path]) -> Path:
    """The deepest folder that holds all ``files``."""
    return Path(os.path.commonpath([str(f.parent) for f in files]))

