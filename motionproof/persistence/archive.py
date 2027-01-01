"""A project as one file: its models, experiments, analyses and measurements.

``write`` packs a project into a zip file, ``read`` makes a new project of one, in the same or in
another workspace. Everything gets a new id there, so a project can be read twice or into a
workspace that already has other projects; ids and folders inside the files are changed to match.
What was simulated is copied as it is, so an experiment replays to the last bit where the same
version of MuJoCo is installed.

An archive may come from anybody. Its entries must lie inside the project, no file in it may refer
to one outside, and its size is limited before anything is unpacked.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from motionproof import __version__
from motionproof.core.files import write_atomic
from motionproof.core.schema import MechanicalModelSpec
from motionproof.persistence.store import Store

FORMAT = "motionproof.project/1"
MAX_FILES = 50_000
MAX_BYTES = 4 * 1024**3        # unpacked
MAX_PACKED = 1024**3           # as it is sent
MAX_TEXT = 512 * 1024**2       # one file that has to be read as a whole
MAX_RATIO = 200                # of a file to its packed size, beyond the first megabytes
# of a model only what belongs to it: its folder may lie anywhere when the command line made it
MODEL_FILES = ("model.yaml", "calibration.json")
MODEL_FOLDERS = ("geometry", "original", "history")
MACHINES = (".xml", ".urdf", ".mjcf")  # what MuJoCo may be given to read
MADE_AGAIN = ("as-made", "report")  # caches


class ArchiveError(ValueError):
    pass


def _files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()
                  and not any(part in MADE_AGAIN for part in p.relative_to(folder).parts[:-1])
                  and not p.name.endswith((".tmp", ".part")))


def _model_files(row: dict[str, Any]) -> list[Path]:
    """What belongs to a model, wherever it lies; refused when it could not be read again."""
    home = Path(row["directory"])
    if not (home / "model.yaml").is_file():
        raise ArchiveError(f"the files of the model {row['name']!r} are not at {home} any more; "
                           "bring them back, or delete the model first")
    paths = [home / f for f in MODEL_FILES if (home / f).is_file()]
    paths += [p for f in MODEL_FOLDERS if (home / f).is_dir() for p in _files(home / f)]
    source = yaml.safe_load((home / "model.yaml").read_text(encoding="utf-8")).get(
        "source", {}).get("file")
    if source:
        paths += [p for p in _belonging(home, home / source) if p not in paths]
    _look(home, paths)
    return paths


def _belonging(home: Path, main: Path) -> list[Path]:
    """A dynamics model and every file it refers to, for a model written by hand that keeps them
    beside ``model.yaml``."""
    root = main.parent
    found, waiting = [main], [main]
    folders: set[Path] = {root}
    named: list[tuple[str, str]] = []
    while waiting:
        path = waiting.pop()
        try:
            tree = ET.fromstring(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ET.ParseError) as exc:
            raise ArchiveError(f"{path.name} cannot be read: {exc}") from exc
        for el in tree.iter():
            for key, value in el.attrib.items():
                if key.endswith("dir"):
                    folders.add(root / value)
                elif key.startswith("file") and value:
                    named.append((el.tag, value))
                    if el.tag in ("include", "model") and (root / value) not in found:
                        found.append(root / value)
                        waiting.append(root / value)
    for tag, value in named:
        if tag in ("include", "model"):
            continue
        at = [f / v for f in folders for v in (value, Path(value).name) if (f / v).is_file()]
        if not at:
            raise ArchiveError(f"{main.name} refers to {value!r}, which was not found")
        found += [p for p in at if p not in found]
    found = list(dict.fromkeys(found))  # one file may be named by several ways
    for p in found:
        if not p.resolve().is_relative_to(home.resolve()):
            raise ArchiveError(f"{main.name} refers to {p}, which lies outside the folder of the "
                               "model; put it there to pack the project")
    return found


def write(store: Store, project_id: str, target: Path) -> dict[str, int]:
    """Pack a project into ``target``. What is still running is packed as far as it is. Nothing is
    left behind when it cannot be packed so that it can be read again."""
    work = target.with_name(f".{target.name}.part")
    try:
        said = _write(store, project_id, work)
        if work.stat().st_size > MAX_PACKED:
            raise ArchiveError(f"the project would take {work.stat().st_size / 1e9:.1f} GB as a "
                               f"file; {MAX_PACKED / 1e9:.1f} GB can be opened again. Delete scans "
                               "or experiments that are not needed")
        work.replace(target)
    finally:
        work.unlink(missing_ok=True)
    return said | {"bytes": target.stat().st_size}


def _write(store: Store, project_id: str, target: Path) -> dict[str, int]:
    project = store.project(project_id)
    models, experiments = store.models(project_id), store.experiments(project_id)
    artifacts = store.artifacts(project_id=project_id)
    count = size = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        def add(path: Path, name: str) -> None:
            nonlocal count, size
            count, size = count + 1, size + path.stat().st_size
            if count >= MAX_FILES or size > MAX_BYTES:
                raise ArchiveError("the project is larger than a project file can be "
                                   f"({MAX_BYTES / 1e9:.0f} GB, {MAX_FILES:,} files). Delete scans "
                                   "or experiments that are not needed")
            z.write(path, name)

        for kind, rows in (("models", models), ("experiments", experiments),
                           ("artifacts", artifacts)):
            for r in rows:
                home = Path(r["directory"])
                paths = (_model_files(r) if kind == "models" else
                         _files(home) if home.is_dir() else [])
                for p in paths:
                    add(p, f"{kind}/{r['id']}/{p.relative_to(home).as_posix()}")
        shared = store.home / "projects" / project_id / "measurements"
        for p in _files(shared) if shared.is_dir() else []:
            add(p, f"measurements/{p.relative_to(shared).as_posix()}")
        said = ("id", "name", "created", "note", "status", "kind", "synthetic", "model_id",
                "experiment_id", "summary")

        def rows_of(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [{k: r[k] for k in said if k in r} for r in rows]
        z.writestr("project.json", json.dumps({
            "format": FORMAT, "motionproof": __version__,
            "project": {k: project[k] for k in ("id", "name", "description", "created")},
            "models": rows_of(models), "experiments": rows_of(experiments),
            "artifacts": rows_of(artifacts)}, indent=1))
    return {"files": count, "models": len(models), "experiments": len(experiments)}


# ----------------------------------------------------------------------------- reading


def _checked(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The entries, after a look at their names and sizes."""
    entries = [e for e in z.infolist() if not e.is_dir()]
    if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_BYTES:
        raise ArchiveError("this archive is larger than a project can be")
    for e in entries:
        p = PurePosixPath(e.filename)
        if p.is_absolute() or ".." in p.parts or "\\" in e.filename or ":" in e.filename \
                or any(not part.strip(". ") for part in p.parts):
            raise ArchiveError(f"the archive holds a file outside the project: {e.filename!r}")
        if e.file_size > 8 * 1024**2 and e.file_size > MAX_RATIO * max(1, e.compress_size):
            raise ArchiveError(f"{e.filename} is packed too tightly to be a file of a project")
        if (e.external_attr >> 16) & 0o170000 == 0o120000:
            raise ArchiveError(f"{e.filename} is a link")
    return entries


def _unpack(z: zipfile.ZipFile, e: zipfile.ZipInfo, target: Path) -> None:
    """Never more than the entry says it holds, whatever its data turns out to be."""
    target.parent.mkdir(parents=True, exist_ok=True)
    left = e.file_size
    with z.open(e) as f, target.open("wb") as out:
        while chunk := f.read(1 << 20):
            left -= len(chunk)
            if left < 0:
                raise ArchiveError(f"{e.filename} is larger than the archive says")
            out.write(chunk)


def _inside(value: str) -> bool:
    """Whether a reference from one file to another stays in the folder of the model."""
    v = value.replace("\\", "/")
    return not (v.startswith("/") or re.match(r"^[A-Za-z]:|^[a-z]+://", v)
                or ".." in PurePosixPath(v).parts)


def _machine(value: Any) -> bool:
    """Whether a model may name this as its dynamics file: inside its folder, checked by ``_look``,
    and not one of the original robot files, which may refer to anything and are only kept."""
    v = str(value).replace("\\", "/")
    p = PurePosixPath(v)
    parts = [x for x in p.parts if x != "."]
    return _inside(v) and p.suffix.lower() in MACHINES and parts[0] != "original"


def _look(folder: Path, files: list[Path] | None = None) -> None:
    """Refuse a model that refers to files outside its folder."""
    files = sorted(p for p in folder.rglob("*") if p.is_file()) if files is None else files
    if folder / "model.yaml" not in files:
        raise ArchiveError("a model without a model.yaml")
    for path in files:
        first = path.relative_to(folder).parts[0]
        if path == folder / "model.yaml" or (first == "history" and path.suffix == ".yaml"):
            try:
                raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (yaml.YAMLError, UnicodeDecodeError) as exc:
                raise ArchiveError(f"{path.name} cannot be read: {exc}") from exc
            source = (raw.get("source") or {}).get("file") if isinstance(raw, dict) else None
            if source is not None and not _machine(source):
                raise ArchiveError(f"{path.name} refers to a file outside the model")
        # package:// paths were resolved at the import; the original robot files are kept unread
        elif path.suffix.lower() in MACHINES and first != "original":
            _look_at_machine(path, folder)
    inventory = folder / "geometry" / "inventory.json"
    if inventory in files:
        for c in json.loads(inventory.read_text(encoding="utf-8")).get("components", []):
            for key, value in c.items():
                if isinstance(value, str) and key in ("mesh", "brep", "step", "file") \
                        and not _inside(value):
                    raise ArchiveError("the parts list refers to a file outside the model")


def _look_at_machine(path: Path, folder: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    if "<!ENTITY" in text:
        raise ArchiveError(f"{path.name} declares entities")
    try:
        tree = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ArchiveError(f"{path.name} cannot be read: {exc}") from exc
    for el in tree.iter():
        for key, value in el.attrib.items():
            if not (key.startswith("file") or key.endswith("dir") or key == "url"):
                continue
            fine = _inside(value)
            if fine and el.tag in ("include", "model") and key == "file":
                # read as another model, so it must be one that is looked at too
                at = (path.parent / value).relative_to(folder)
                fine = _machine(at.as_posix()) and _machine(value)
            if not fine:
                raise ArchiveError(f"{path.name} refers to a file outside the model: {value!r}")


def _renamed(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {ids.get(k, k): _renamed(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        # numbers make up nearly all of an experiment and hold no ids
        return [v if isinstance(v, float | int) else _renamed(v, ids) for v in value]
    return ids.get(value, value) if isinstance(value, str) else value


def read(store: Store, source: Path) -> dict[str, Any]:
    """Make a new project of an archive. Nothing is left behind when it cannot be read."""
    try:
        z = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError("this is not a project file of MotionProof") from exc
    with z:
        entries = _checked(z)
        try:
            head = z.getinfo("project.json")
        except KeyError:
            raise ArchiveError("this is not a project file of MotionProof") from None
        if head.file_size > MAX_TEXT:
            raise ArchiveError("this archive is larger than a project can be")
        try:
            index = json.loads(z.read(head))
            if index["format"] != FORMAT:
                raise ArchiveError(f"this project file has another format ({index['format']}); "
                                   "update MotionProof to read it")
            rows = {kind: [r for r in index[kind] if re.fullmatch(r"[A-Z]{3}_\d+", r["id"])]
                    for kind in ("models", "experiments", "artifacts")}
            title = str(index["project"]["name"])[:120] or "Project"
            about = str(index["project"].get("description") or "")
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, ArchiveError):
                raise
            raise ArchiveError("the list of contents of this project file is damaged") from exc
        project = store.create_project(title, about)
        try:
            return _fill(store, project, z, entries, rows)
        except Exception as exc:
            store.delete_project(project["id"])
            if isinstance(exc, KeyError | TypeError | AttributeError | zipfile.BadZipFile
                          | json.JSONDecodeError):
                raise ArchiveError("this project file is damaged") from exc
            raise


def _fill(store: Store, project: dict[str, Any], z: zipfile.ZipFile,
          entries: list[zipfile.ZipInfo], rows: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    pid = project["id"]
    ids: dict[str, str] = {}
    homes: dict[str, Path] = {}
    for r in rows["models"]:
        ids[r["id"]], homes[r["id"]] = store.new_model_dir(pid)
    for r in rows["experiments"]:
        ids[r["id"]], homes[r["id"]] = store.new_experiment_dir(pid)
    for r in rows["artifacts"]:
        if r["kind"] not in store.PREFIX or (r.get("model_id") or r.get("experiment_id")) not in (
                None, *ids):
            continue
        ids[r["id"]], homes[r["id"]] = store.new_artifact(
            r["kind"], pid, str(r["name"]), ids.get(r.get("model_id") or ""),
            ids.get(r.get("experiment_id") or ""))
    for e in entries:
        parts = PurePosixPath(e.filename).parts
        if parts[0] == "measurements":
            _unpack(z, e, store.home.joinpath("projects", pid, *parts))
        elif len(parts) > 2 and parts[1] in homes:
            _unpack(z, e, homes[parts[1]].joinpath(*parts[2:]))

    for r in rows["models"]:
        _look(homes[r["id"]])
        store.register_model(ids[r["id"]], pid, str(r["name"])[:200], str(r["kind"]),
                             bool(r["synthetic"]), homes[r["id"]])
        store.describe("models", ids[r["id"]], note=str(r.get("note") or ""))
    for r in rows["experiments"]:
        home = homes[r["id"]]
        for path in home.glob("*.json"):
            if path.stat().st_size > MAX_TEXT:
                raise ArchiveError(f"{path.name} is larger than it can be")
            data = _renamed(json.loads(path.read_text(encoding="utf-8")), ids)
            if path.name == "manifest.json":
                MechanicalModelSpec.model_validate(data["model"]["spec"])
                file = (data["model"]["spec"].get("source") or {}).get("file")
                if file is not None and not _machine(file):
                    raise ArchiveError("an experiment refers to a file outside its model")
                data["model"]["directory"] = str(homes[r["model_id"]])
            write_atomic(path, json.dumps(data, indent=1 if path.name == "manifest.json" else None))
        if not (home / "manifest.json").is_file():
            raise ArchiveError(f"experiment {r['id']} has no manifest")
        eid = ids[r["id"]]
        store.register_experiment(eid, pid, ids[r["model_id"]], str(r["name"])[:200], home)
        store.describe("experiments", eid, note=str(r.get("note") or ""))
        status = r["status"] if r["status"] in ("created", "completed", "cancelled", "failed",
                                                "interrupted") else "interrupted"
        store.update_experiment(eid, status, r.get("summary"))
    for r in rows["artifacts"]:
        if r["id"] not in ids:
            continue
        for path in homes[r["id"]].glob("*.json"):
            write_atomic(path, json.dumps(_renamed(json.loads(path.read_text(encoding="utf-8")),
                                                   ids)))
        status = r["status"] if r["status"] != "running" else "interrupted"
        store.update_artifact(ids[r["id"]], str(status), _renamed(r.get("summary"), ids))
    store.audit("project.import", {"id": pid, "models": len(rows["models"]),
                                   "experiments": len(rows["experiments"])})
    return store.project(pid)


def file_name(project: dict[str, Any]) -> str:
    stem = re.sub(r"[^\w-]+", "_", str(project["name"])).strip("_")[:60] or project["id"]
    return f"{stem}.motionproof.zip"
