"""MotionProof REST API (FastAPI). Thin layer over ``motionproof.services`` and the engine."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.background import BackgroundTask

import motionproof
from motionproof import services
from motionproof.ai.assistant import explain as ai_explain
from motionproof.ai.assistant import status as ai_status
from motionproof.api.jobs import JobManager
from motionproof.api.security import SecurityConfig
from motionproof.api.security import install as install_security
from motionproof.cad.importers import (
    MAX_UPLOAD_BYTES,
    ImportFailure,
    quote_name,
    safe_name,
)
from motionproof.cad.mechanism import MechanismRequest, find_pairs
from motionproof.calibration.fit import (
    CalibrationConfig,
    CalibrationError,
    calibrate,
    preview_csv,
    read_csv,
)
from motionproof.core.files import write_atomic
from motionproof.core.schema import Feature, MechanicalModelSpec, Tolerance
from motionproof.experiments.runner import (
    Constraint,
    Experiment,
    ExperimentConfig,
    ExperimentError,
    default_workers,
    evaluate_scenario,
    longer_name,
    versions,
)
from motionproof.model import ModelError
from motionproof.optimisation import allocation as alloc
from motionproof.optimisation import procurement as proc
from motionproof.optimisation import worst_case
from motionproof.persistence import archive, history
from motionproof.persistence.store import NotFound, Store, default_home
from motionproof.reporting import report as reporting
from motionproof.sensitivity import analysis as sens
from motionproof.sensitivity import mechanisms
from motionproof.simulation.engine import SimulationError
from motionproof.simulation.tasks import Task
from motionproof.statistics import batch, population, promise, tighten, versus
from motionproof.statistics.robustness import histogram, summarise
from motionproof.tolerances import iso286
from motionproof.tolerances import table as tolerance_tables
from motionproof.tolerances.sampling import SamplingError, SamplingMethod, VariableSpace

log = logging.getLogger("motionproof.api")
API = "/api/v1"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ProjectIn(_Body):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class ProjectEdit(_Body):
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=4000)


class Description(_Body):
    name: str | None = Field(None, min_length=1, max_length=200)
    note: str | None = Field(None, max_length=4000)


class ExtendIn(_Body):
    samples: int = Field(ge=2, le=100_000, description="assemblies of the longer experiment, those "
                                                       "already simulated included")
    name: str | None = Field(None, min_length=1, max_length=200)


class JudgeIn(_Body):
    constraints: list[Constraint] = Field(max_length=100)
    name: str | None = Field(None, min_length=1, max_length=200)


class TighterIn(_Body):
    scales: dict[str, float] = Field(description="tolerance -> share of its present width")


class ModelRef(_Body):
    project_id: str


class VariantRequest(_Body):
    model_id: str
    method: SamplingMethod = "monte_carlo"
    samples: int = Field(default=20, ge=1, le=500)
    seed: int = Field(default=0, ge=0)


class VariantValues(_Body):
    model_id: str
    values: dict[str, float] = Field(default_factory=dict)


class AsMadeRequest(VariantValues):
    magnify: float = Field(default=1.0, gt=0, le=1000,
                           description="deviations drawn this many times larger, for display")
    step: bool = Field(default=False, description="also write the changed parts as STEP")


class PoseRequest(_Body):
    pose: dict[str, float] = Field(default_factory=dict)
    values: dict[str, float] | None = None


class MechanicsIn(_Body):
    model_id: str
    drives: dict[str, Any] | None = None
    held_joints: dict[str, float] | None = None
    end_effector: dict[str, Any] | None = None
    effects: list[dict[str, Any]] | None = None
    fits: list[dict[str, Any]] | None = None
    radial_supports: list[dict[str, Any]] | None = None
    gear_stages: list[dict[str, Any]] | None = None
    correlations: list[dict[str, Any]] | None = None
    datums: list[dict[str, Any]] | None = None
    geometry_effects: list[dict[str, Any]] | None = None
    joint_axes: list[dict[str, Any]] | None = None


class TaskRun(_Body):
    model_id: str
    task: Task
    values: dict[str, float] = Field(default_factory=dict)
    # what-if: run with these drive trains instead of the saved ones (nothing is saved)
    drives: dict[str, Any] | None = None
    motion: bool = Field(False, description="also say where every body is along the run")


class HeatRun(TaskRun):
    pause: float = Field(0.0, ge=0, le=86_400, description="s between two runs")
    hold: bool = Field(False, description="the motors go on holding the load during the pause")
    ambient: float = Field(25.0, ge=-100, le=200, description="degC around the motors")
    hours: float = Field(8.0, gt=0, le=1000)


class DrivesIn(_Body):
    model_id: str
    joints: list[str] = Field(min_length=1)


class ExperimentIn(_Body):
    model_id: str
    config: ExperimentConfig


class ReplayIn(_Body):
    scenario: str
    motion: bool = Field(False, description="also say where every body is along the run")


class OptimiseIn(_Body):
    kind: Literal["worst_case", "minimise", "allocation", "sobol", "one_at_a_time", "comparison",
                  "procurement", "gates", "budget", "closer"]
    metric: str | None = None
    direction: Literal["maximise", "minimise"] = "maximise"
    algorithm: worst_case.Algorithm = "differential_evolution"
    budget: int = Field(default=300, ge=10, le=20000)
    seed: int = Field(default=0, ge=0)
    scenario: str | None = None
    allocation: alloc.AllocationConfig | None = None
    base_samples: int = Field(default=32, ge=8, le=1024)
    variables: list[str] | None = None
    variants: dict[str, dict[str, float]] | None = None
    samples: int = Field(default=100, ge=10, le=5000)
    procurement: proc.ProcurementConfig | None = None
    batches: dict[str, str] | None = Field(
        None, description="'slot/option' -> CSV text of a measured batch for that option")
    gates: list[population.Gate] | None = Field(
        None, max_length=40, description="bands of the parts that a verification run accepts")
    matches: list[population.Match] | None = Field(
        None, max_length=20, description="dimensions by which parts are sorted and mated")


class GatesIn(_Body):
    gates: list[population.Gate] = Field(default_factory=list, max_length=40)
    matches: list[population.Match] = Field(default_factory=list, max_length=20)


class TableIn(_Body):
    text: str = Field(max_length=2_000_000, description="the table, comma or semicolon separated")
    apply: bool = Field(False, description="write it; otherwise only say what would happen")


class CalibrationIn(_Body):
    model_id: str
    calibration_file: str
    holdout_file: str | None = None
    config: CalibrationConfig


class AiIn(_Body):
    experiment_id: str
    question: str = Field(min_length=1, max_length=2000)


def create_app(home: str | Path | None = None) -> FastAPI:
    from motionproof.api.auth import UserStores
    from motionproof.api.auth import install as install_auth

    root = Path(home).resolve() if home else default_home()
    root.mkdir(parents=True, exist_ok=True)
    # every route sees the signed-in user's own workspace through this stand-in
    store: Store = UserStores(root)  # type: ignore[assignment]
    for home_dir in (root, *sorted((root / "users").glob("*"))):
        if (home_dir / "motionproof.db").is_file():
            Store(home_dir).recover()
    security_cfg = SecurityConfig.from_env()
    jobs = JobManager(workers=1, max_per_user=security_cfg.max_jobs_per_user)
    app = FastAPI(title="MotionProof", version=motionproof.__version__,
                  description="Tolerance-to-dynamics engineering lab API",
                  docs_url="/docs" if security_cfg.docs else None,
                  redoc_url="/redoc" if security_cfg.docs else None,
                  openapi_url="/openapi.json" if security_cfg.docs else None)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173",
                                                      "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"], allow_credentials=True)
    app.state.store, app.state.jobs = store, jobs

    install_auth(app, root, API, security_cfg)

    def problem(status: int, message: str) -> JSONResponse:
        return JSONResponse(status_code=status, content={"error": message})

    for exc_type, code in ((NotFound, 404), (ModelError, 422), (ImportFailure, 422),
                           (ExperimentError, 422), (SamplingError, 422),
                           (SimulationError, 422), (CalibrationError, 422),
                           (ValidationError, 422), (KeyError, 404), (ValueError, 422)):
        def handler(_req: Any, exc: Exception, _code: int = code) -> JSONResponse:
            msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
            return problem(_code, str(msg))
        app.add_exception_handler(exc_type, handler)

    def experiment(eid: str) -> Experiment:
        row = store.experiment(eid)
        exp = Experiment.open(row["directory"])
        exp.manifest["name"] = row["name"]  # it may have been renamed; the file stays as it was
        return exp

    def refuse_if_busy(ids: set[str], what: str) -> None:
        busy = [j for j in jobs.active() if j["subject"] in ids]
        if busy:
            raise HTTPException(409, f"a job ({busy[0]['kind'].replace('_', ' ')}) is still "
                                     f"running {what}; stop it or wait for it first")

    def measurement_path(project_id: str, name: str) -> Path:
        root = store.home / "projects" / project_id / "measurements"
        path = (root / safe_name(name)).resolve()
        if path.parent != root.resolve() or not path.is_file():
            raise NotFound(f"measurement file {name!r} not found")
        return path

    # ------------------------------------------------------------------ system

    @app.get(f"{API}/health")
    def health() -> dict[str, Any]:
        # public: says only that the server is up
        return {"status": "ok"}

    @app.get(f"{API}/system")
    def system(request: Request) -> dict[str, Any]:
        ai_state = ai_status()
        if ai_state.get("cloud") and ai_state["available"]:
            ai_state["used_today"] = request.app.state.auth.ai_used(request.state.user["id"])
        is_admin = request.state.user["admin"]
        # the server's folder layout is for the administrator only
        return {"status": "ok", "versions": versions(),
                "workspace": str(store.home) if is_admin else "your own workspace",
                "active_jobs": len(jobs.active()), "ai": ai_state}

    @app.get(f"{API}/jobs/{{job_id}}")
    def job(job_id: str) -> dict[str, Any]:
        return jobs.get(job_id)

    @app.post(f"{API}/jobs/{{job_id}}/cancel")
    def job_cancel(job_id: str) -> dict[str, Any]:
        return jobs.cancel(job_id)

    # ------------------------------------------------------------------ projects

    @app.post(f"{API}/projects", status_code=201)
    def project_create(body: ProjectIn) -> dict[str, Any]:
        return store.create_project(body.name, body.description)

    @app.get(f"{API}/projects")
    def project_list() -> list[dict[str, Any]]:
        out = []
        for p in store.projects():
            out.append(p | {"models": len(store.models(p["id"])),
                            "experiments": len(store.experiments(p["id"]))})
        return out

    @app.get(f"{API}/projects/{{project_id}}")
    def project_get(project_id: str) -> dict[str, Any]:
        return store.project(project_id) | {
            "models": store.models(project_id), "experiments": store.experiments(project_id)}

    @app.patch(f"{API}/projects/{{project_id}}")
    def project_edit(project_id: str, body: ProjectEdit) -> dict[str, Any]:
        store.describe("projects", project_id, name=body.name, description=body.description)
        return store.project(project_id)

    @app.delete(f"{API}/projects/{{project_id}}")
    def project_delete(project_id: str, confirm: str = Query(...)) -> dict[str, Any]:
        if confirm != project_id:
            raise HTTPException(400, "confirm must equal the project id")
        mine = {project_id} | {row["id"] for rows in (
            store.models(project_id), store.experiments(project_id),
            store.artifacts(project_id=project_id)) for row in rows}
        refuse_if_busy(mine, "in this project")
        store.delete_project(project_id)
        return {"deleted": project_id}

    @app.get(f"{API}/projects/{{project_id}}/archive")
    def project_archive(project_id: str) -> FileResponse:
        """The whole project as one file, to keep, to send or to open in another workspace."""
        project = store.project(project_id)
        with tempfile.NamedTemporaryFile(prefix="mp_archive_", suffix=".zip", delete=False) as tmp:
            path = Path(tmp.name)
        try:
            archive.write(store, project_id, path)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return FileResponse(path, media_type="application/zip",
                            filename=archive.file_name(project),
                            background=BackgroundTask(path.unlink, missing_ok=True))

    @app.post(f"{API}/projects/import", status_code=201)
    async def project_import(file: UploadFile = File(...)) -> dict[str, Any]:
        """A project from a file that ``GET /projects/{id}/archive`` made, as a new one."""
        with tempfile.TemporaryDirectory(prefix="mp_archive_") as tmp:
            path, total = Path(tmp) / "project.zip", 0
            with path.open("wb") as f:
                while chunk := await file.read(1 << 20):
                    total += len(chunk)
                    if total > archive.MAX_PACKED:
                        raise HTTPException(413, "the file exceeds the "
                                                 f"{archive.MAX_PACKED >> 20} MB limit")
                    f.write(chunk)
            return await run_in_threadpool(archive.read, store, path)

    # ------------------------------------------------------------------ models

    @app.post(f"{API}/models/import", status_code=201)
    async def model_import(project_id: str = Form(...), name: str | None = Form(None),
                           mesh_units: str | None = Form(None), main: str | None = Form(None),
                           files: list[UploadFile] = File(...)) -> dict[str, Any]:
        """A file name may carry folders (robot/meshes/link1.stl): a URDF or MJCF file finds its
        meshes there. ``main`` names the model among several files; otherwise it is the first."""
        store.project(project_id)
        with tempfile.TemporaryDirectory(prefix="mp_upload_") as tmp:
            saved: dict[str, Path] = {}
            total = 0
            for up in files:
                sent = up.filename or "upload"
                parts = [quote_name(p) for p in sent.replace("\\", "/").split("/")
                         if p not in ("", ".", "..")]
                target = Path(tmp).joinpath(*(parts or ["upload"]))
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("wb") as f:
                    while chunk := await up.read(1 << 20):
                        total += len(chunk)
                        if total > MAX_UPLOAD_BYTES:
                            raise HTTPException(413, "the upload exceeds the "
                                                     f"{MAX_UPLOAD_BYTES >> 20} MB limit")
                        f.write(chunk)
                saved[sent] = target
            if main and main not in saved:
                raise HTTPException(422, f"{main!r} is not among the uploaded files")
            title = (main or next(iter(saved))).replace("\\", "/").rsplit("/", 1)[-1]
            if name is None and "~" in quote_name(title) and "~" not in title:
                name = Path(title).stem[:120]  # stored under a shortened name
            # a large file takes seconds: the server goes on answering meanwhile
            return await run_in_threadpool(
                services.import_model, store, project_id, saved[main or next(iter(saved))], name,
                mesh_units or None, Path(tmp))

    @app.get(f"{API}/reference/{{name}}.step")
    def reference_step(name: Literal["hinge", "slide"]) -> Response:
        """A small synthetic STEP assembly to try the import with: an arm on a hinge, or a ram
        that slides in two bushings (three parts each)."""
        from motionproof.reference.hinge import write_hinge_step
        from motionproof.reference.slide import write_slide_step

        write = write_hinge_step if name == "hinge" else write_slide_step
        with tempfile.TemporaryDirectory(prefix="mp_example_") as tmp:
            data = write(Path(tmp) / f"{name}.step").read_bytes()
        return Response(data, media_type="application/step", headers={
            "Content-Disposition": f'attachment; filename="{name}.step"'})

    @app.get(f"{API}/reference/arm.urdf")
    def reference_arm() -> Response:
        """A synthetic six-axis arm to try the import of robots with."""
        from motionproof.reference import EXAMPLE_ARM

        return Response(EXAMPLE_ARM.read_bytes(), media_type="application/xml", headers={
            "Content-Disposition": 'attachment; filename="arm.urdf"'})

    @app.post(f"{API}/models/reference", status_code=201)
    def model_reference(body: ModelRef) -> dict[str, Any]:
        return services.create_reference_model(store, body.project_id)

    @app.get(f"{API}/models")
    def model_list(project_id: str | None = None) -> list[dict[str, Any]]:
        return store.models(project_id)

    @app.get(f"{API}/models/{{model_id}}")
    def model_get(model_id: str) -> dict[str, Any]:
        return services.model_detail(store, model_id)

    @app.patch(f"{API}/models/{{model_id}}")
    def model_describe(model_id: str, body: Description) -> dict[str, Any]:
        store.describe("models", model_id, name=body.name, note=body.note)
        return store.model(model_id)

    @app.delete(f"{API}/models/{{model_id}}")
    def model_delete(model_id: str, confirm: str = Query(...)) -> dict[str, Any]:
        """A model with all experiments and analyses that were made from it."""
        if confirm != model_id:
            raise HTTPException(400, "confirm must equal the model id")
        row = store.model(model_id)
        gone = {e["id"] for e in store.experiments(row["project_id"])
                if e["model_id"] == model_id}
        refuse_if_busy({model_id} | gone | {a["id"] for a in store.artifacts(model_id=model_id)},
                       "on this model")
        store.delete_model(model_id)
        return {"deleted": model_id, "experiments": sorted(gone)}

    @app.put(f"{API}/models/{{model_id}}/spec")
    def model_put_spec(model_id: str, spec: dict[str, Any]) -> dict[str, Any]:
        services.save_spec(store, model_id, spec)
        return services.model_detail(store, model_id)

    @app.get(f"{API}/models/{{model_id}}/history")
    def model_history(model_id: str) -> list[dict[str, Any]]:
        """The edits of a model, the latest first, with what each of them changed."""
        return history.versions(Path(store.model(model_id)["directory"]))

    @app.post(f"{API}/models/{{model_id}}/history/{{number}}/restore")
    def model_restore(model_id: str, number: int) -> dict[str, Any]:
        services.restore_spec(store, model_id, number)
        return services.model_detail(store, model_id)

    @app.post(f"{API}/models/{{model_id}}/validate")
    def model_validate(model_id: str) -> dict[str, Any]:
        return services.readiness(services.load_model(store, model_id))

    @app.get(f"{API}/models/{{model_id}}/components")
    def model_components(model_id: str) -> list[dict[str, Any]]:
        comps: list[dict[str, Any]] = services.load_model(store, model_id).inventory.get(
            "components", [])
        return comps

    @app.get(f"{API}/models/{{model_id}}/meshes/{{component_id}}")
    def model_mesh(model_id: str, component_id: str, v: str | None = None) -> FileResponse:
        # a view asks for dozens of these at once: the inventory says which file, without
        # compiling the machine for each of them
        geometry = (Path(store.model(model_id)["directory"]) / "geometry").resolve()
        if not (geometry / "inventory.json").is_file():
            services.load_model(store, model_id)  # the reference design makes its geometry here
        inventory = json.loads((geometry / "inventory.json").read_text(encoding="utf-8")) \
            if (geometry / "inventory.json").is_file() else {}
        comp = next((c for c in inventory.get("components", []) if c["id"] == component_id), None)
        if comp is None or not comp.get("mesh"):
            raise NotFound(f"component {component_id!r} has no mesh")
        path = (geometry / comp["mesh"]).resolve()
        if geometry not in path.parents:
            raise HTTPException(400, "invalid mesh path")
        # the address holds the fingerprint of the geometry: under it, the file never changes
        return FileResponse(path, media_type="model/stl", headers={
            "Cache-Control": "private, max-age=31536000, immutable"} if v else None)

    @app.post(f"{API}/models/{{model_id}}/pose")
    def model_pose(model_id: str, body: PoseRequest) -> dict[str, Any]:
        return services.load_model(store, model_id).body_poses(body.pose, body.values)

    @app.get(f"{API}/models/{{model_id}}/feature-suggestions")
    def model_suggestions(model_id: str) -> dict[str, Any]:
        sugg: dict[str, Any] = services.load_model(store, model_id).inventory.get(
            "feature_suggestions", {})
        return sugg

    @app.get(f"{API}/models/{{model_id}}/shaft-bore-pairs")
    def model_pairs(model_id: str) -> list[dict[str, Any]]:
        """Shafts that sit in a bore of another part of a STEP import: candidate joints."""
        return find_pairs(services.load_model(store, model_id).inventory)

    @app.post(f"{API}/models/{{model_id}}/mechanism")
    def model_mechanism(model_id: str, body: MechanismRequest) -> dict[str, Any]:
        """Build the dynamics model of a STEP import from its moving parts, joints, materials."""
        services.build_mechanism(store, model_id, body)
        return services.model_detail(store, model_id)

    @app.get(f"{API}/models/{{model_id}}/as-made/{{key}}/{{name}}")
    def model_as_made_file(model_id: str, key: str, name: str) -> FileResponse:
        """One regenerated part of ``POST /assemblies/as-made``, as STL or STEP."""
        model = services.load_model(store, model_id)
        folder = services.as_made_directory(model, safe_name(key)).resolve()
        path = (folder / safe_name(name)).resolve()
        if path.parent != folder or path.suffix not in (".stl", ".step") or not path.is_file():
            raise NotFound(f"no regenerated part {name!r}; regenerate the variant first")
        return FileResponse(path, media_type="model/stl" if path.suffix == ".stl"
                            else "application/step", filename=path.name)

    @app.get(f"{API}/models/{{model_id}}/features")
    def feature_list(model_id: str) -> list[dict[str, Any]]:
        spec = services.load_model(store, model_id).spec
        return [f.model_dump(mode="json") for f in spec.features]

    @app.post(f"{API}/models/{{model_id}}/features", status_code=201)
    def feature_upsert(model_id: str, feature: Feature) -> list[dict[str, Any]]:
        def mutate(raw: dict[str, Any]) -> None:
            raw["features"] = [f for f in raw.get("features", []) if f["id"] != feature.id]
            raw["features"].append(feature.model_dump(mode="json", exclude_none=True))
        model = services.edit_spec(store, model_id, mutate)
        return [f.model_dump(mode="json") for f in model.spec.features]

    @app.delete(f"{API}/models/{{model_id}}/features/{{feature_id}}")
    def feature_delete(model_id: str, feature_id: str) -> dict[str, Any]:
        def mutate(raw: dict[str, Any]) -> None:
            before = len(raw.get("features", []))
            raw["features"] = [f for f in raw.get("features", []) if f["id"] != feature_id]
            if len(raw["features"]) == before:
                raise NotFound(f"feature {feature_id!r} not found")
        services.edit_spec(store, model_id, mutate)
        return {"deleted": feature_id}

    # ------------------------------------------------------------------ tolerances

    @app.get(f"{API}/tolerances")
    def tolerance_list(model_id: str) -> dict[str, Any]:
        model = services.load_model(store, model_id)
        return {"tolerances": [t.model_dump(mode="json") for t in model.spec.tolerances],
                "correlations": [c.model_dump(mode="json") for c in model.spec.correlations],
                **services.tolerance_review(model)}

    @app.post(f"{API}/tolerances", status_code=201)
    def tolerance_create(model_id: str, tol: Tolerance) -> dict[str, Any]:
        def mutate(raw: dict[str, Any]) -> None:
            if any(t["id"] == tol.id for t in raw.get("tolerances", [])):
                raise ValueError(f"tolerance {tol.id!r} already exists")
            raw.setdefault("tolerances", []).append(tol.model_dump(mode="json",
                                                                   exclude_none=True))
        services.edit_spec(store, model_id, mutate)
        return tolerance_list(model_id)

    @app.get(f"{API}/tolerances/iso")
    def tolerance_class(size: float = Query(gt=0, le=500, description="nominal size, mm"),
                        code: str = Query(max_length=12, description="for example g6 or H7")
                        ) -> dict[str, Any]:
        """The limits of a size in an ISO 286 tolerance class, in mm."""
        found = iso286.limits(size, code)
        return {"nominal": found.nominal, "lower": found.lower, "upper": found.upper,
                "name": found.name, "hole": found.hole}

    @app.get(f"{API}/tolerances/table")
    def tolerance_table(model_id: str) -> Response:
        """The tolerances as a table for a spreadsheet (CSV)."""
        text = tolerance_tables.to_csv(services.load_model(store, model_id).spec)
        return Response(text.encode("utf-8"), media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{model_id}_tolerances.csv"'})

    @app.post(f"{API}/tolerances/table")
    def tolerance_table_read(model_id: str, body: TableIn) -> dict[str, Any]:
        """What reading a table back would change, and with ``apply`` the change itself."""
        if not body.apply:
            out = tolerance_tables.plan(services.load_model(store, model_id).spec, body.text)
            return out | {"tolerances": None, "applied": False}
        done: dict[str, Any] = {}

        def mutate(raw: dict[str, Any]) -> None:
            # planned again on the model as it is at this moment, under its lock
            done.update(tolerance_tables.plan(MechanicalModelSpec.model_validate(raw), body.text))
            if done["errors"]:
                e = done["errors"][0]
                raise ValueError(f"line {e['line']}{' (' + e['id'] + ')' if e['id'] else ''}: "
                                 f"{e['message']}")
            raw["tolerances"] = done["tolerances"]
        services.edit_spec(store, model_id, mutate)
        return done | {"tolerances": None, "applied": True}

    @app.post(f"{API}/tolerances/joints", status_code=201)
    def tolerance_create_joints(model_id: str, body: services.JointTolerances) -> dict[str, Any]:
        """The same tolerance on a drive parameter of several joints, with its effects."""
        services.add_joint_tolerances(store, model_id, body)
        return tolerance_list(model_id)

    @app.put(f"{API}/tolerances/{{tolerance_id}}")
    def tolerance_update(tolerance_id: str, model_id: str, tol: Tolerance) -> dict[str, Any]:
        if tol.id != tolerance_id:
            raise ValueError("tolerance id in the body does not match the URL")

        def mutate(raw: dict[str, Any]) -> None:
            for i, t in enumerate(raw.get("tolerances", [])):
                if t["id"] == tolerance_id:
                    raw["tolerances"][i] = tol.model_dump(mode="json", exclude_none=True)
                    return
            raise NotFound(f"tolerance {tolerance_id!r} not found")
        services.edit_spec(store, model_id, mutate)
        return tolerance_list(model_id)

    @app.delete(f"{API}/tolerances/{{tolerance_id}}")
    def tolerance_delete(tolerance_id: str, model_id: str) -> dict[str, Any]:
        def mutate(raw: dict[str, Any]) -> None:
            before = len(raw.get("tolerances", []))
            raw["tolerances"] = [t for t in raw.get("tolerances", []) if t["id"] != tolerance_id]
            if len(raw["tolerances"]) == before:
                raise NotFound(f"tolerance {tolerance_id!r} not found")
            # what the tolerance does to a solid or a drive belongs to it and goes with it
            for key in ("geometry_effects", "effects"):
                raw[key] = [e for e in raw.get(key, []) if e["tolerance"] != tolerance_id]
        services.edit_spec(store, model_id, mutate)
        return tolerance_list(model_id)

    # ------------------------------------------------------------------ assemblies

    @app.post(f"{API}/assemblies/generate-variants")
    def assemblies_generate(body: VariantRequest) -> dict[str, Any]:
        return services.generate_variants(services.load_model(store, body.model_id),
                                          body.method, body.samples, body.seed)

    @app.post(f"{API}/assemblies/validate")
    def assemblies_validate(body: VariantValues) -> dict[str, Any]:
        return services.variant_detail(services.load_model(store, body.model_id), body.values)

    @app.post(f"{API}/assemblies/as-made")
    def assemblies_as_made(body: AsMadeRequest) -> dict[str, Any]:
        """Level B: change the imported solids to one variant's dimensions and measure them."""
        return services.as_made(services.load_model(store, body.model_id), body.values,
                                body.magnify, body.step)

    @app.post(f"{API}/mechanics/configure")
    def mechanics_configure(body: MechanicsIn) -> dict[str, Any]:
        updates = body.model_dump(exclude={"model_id"}, exclude_none=True)

        def mutate(raw: dict[str, Any]) -> None:
            raw.update(updates)
        services.edit_spec(store, body.model_id, mutate)
        return services.model_detail(store, body.model_id)

    @app.post(f"{API}/tasks")
    def task_run(body: TaskRun) -> dict[str, Any]:
        """Run one task on one variant, synchronously (a single run takes well under 1 s)."""
        model = services.load_model(store, body.model_id)
        if body.drives is not None:
            model = model.with_drives(body.drives)
        variant = model.variant(body.values)
        res = model.engine.run(variant, body.task, keep_trace=True)
        out = res.to_dict() | {"variant": variant.to_dict(), "fidelity": model.spec.fidelity.value}
        if body.motion and res.valid:
            out["motion"] = model.engine.motion(variant, res.trace)
        return out

    @app.post(f"{API}/tasks/budget", status_code=202)
    def task_budget(body: TaskRun) -> dict[str, Any]:
        """Error budget by mechanism of one machine, as a job whose result is the budget."""
        model = services.load_model(store, body.model_id)
        if body.drives is not None:
            model = model.with_drives(body.drives)
        if not model.spec.drives:
            raise ValueError("no joint of this model is driven")
        return jobs.submit("budget", body.model_id, lambda progress, cancel:
                           mechanisms.error_budget(model, body.task, body.values, progress, cancel))

    @app.post(f"{API}/tasks/loads")
    def task_loads(body: TaskRun) -> dict[str, Any]:
        """What the task asks of every driven joint, and how well its drive covers that."""
        from motionproof.transmissions.sizing import requirements

        model = services.load_model(store, body.model_id)
        if body.drives is not None:
            model = model.with_drives(body.drives)
        return requirements(model, body.task)

    @app.post(f"{API}/tasks/heat")
    def task_heat(body: HeatRun) -> dict[str, Any]:
        """How warm the motors get when the task is repeated for hours."""
        from motionproof.transmissions.thermal import of_task

        model = services.load_model(store, body.model_id)
        if body.drives is not None:
            model = model.with_drives(body.drives)
        return of_task(model, body.task, body.values, body.pause, body.hold, body.ambient,
                       body.hours)

    @app.post(f"{API}/mechanics/suggest")
    def mechanics_suggest(body: DrivesIn) -> dict[str, Any]:
        """Invented drives, sized for the joints, to start with. Nothing is saved."""
        from motionproof.transmissions.sizing import suggest_drive

        model = services.load_model(store, body.model_id)
        return {joint: suggest_drive(model, joint) for joint in body.joints}

    # ------------------------------------------------------------------ experiments

    @app.post(f"{API}/experiments", status_code=201)
    def experiment_create(body: ExperimentIn) -> dict[str, Any]:
        row = store.model(body.model_id)
        model = services.load_model(store, body.model_id)
        eid, directory = store.new_experiment_dir(row["project_id"])
        Experiment.create(model, body.config, directory, eid)
        return store.register_experiment(eid, row["project_id"], body.model_id,
                                         body.config.name, directory)

    @app.get(f"{API}/experiments")
    def experiment_list(project_id: str | None = None) -> list[dict[str, Any]]:
        return store.experiments(project_id)

    @app.post(f"{API}/experiments/{{experiment_id}}/run", status_code=202)
    def experiment_run(experiment_id: str) -> dict[str, Any]:
        exp = experiment(experiment_id)
        running = jobs.latest(experiment_id, "experiment")
        if running and running["status"] in ("queued", "running"):
            return running

        def work(progress: Any, cancel: Any) -> dict[str, Any]:
            return services.run_experiment(store, experiment_id, exp, progress=progress,
                                           cancel=cancel)
        return jobs.submit("experiment", experiment_id, work)

    @app.get(f"{API}/experiments/{{experiment_id}}")
    def experiment_get(experiment_id: str) -> dict[str, Any]:
        row = store.experiment(experiment_id)
        exp = experiment(experiment_id)
        m = exp.manifest
        return row | {
            "manifest": {k: m[k] for k in ("id", "name", "created", "config", "versions")}
            | {"model": {k: v for k, v in m["model"].items() if k != "spec"},
               "design": {k: v for k, v in m["design"].items() if k != "values"}
               | {"scenarios": exp.total}},
            "analyses": [p.stem for p in exp.directory.glob("*.json")
                         if p.stem not in ("manifest",)],
        }

    @app.patch(f"{API}/experiments/{{experiment_id}}")
    def experiment_describe(experiment_id: str, body: Description) -> dict[str, Any]:
        store.describe("experiments", experiment_id, name=body.name, note=body.note)
        return store.experiment(experiment_id)

    @app.delete(f"{API}/experiments/{{experiment_id}}")
    def experiment_delete(experiment_id: str, confirm: str = Query(...)) -> dict[str, Any]:
        if confirm != experiment_id:
            raise HTTPException(400, "confirm must equal the experiment id")
        store.experiment(experiment_id)
        refuse_if_busy({experiment_id}, "on this experiment")
        store.delete_experiment(experiment_id)
        return {"deleted": experiment_id}

    @app.post(f"{API}/experiments/{{experiment_id}}/extend", status_code=201)
    def experiment_extend(experiment_id: str, body: ExtendIn) -> dict[str, Any]:
        """The same experiment with more assemblies: a new one that starts with these results."""
        refuse_if_busy({experiment_id}, "on this experiment")
        row = store.experiment(experiment_id)
        exp = experiment(experiment_id)
        name = body.name or longer_name(row["name"], exp.total, body.samples)
        eid, directory = store.new_experiment_dir(row["project_id"])
        exp.extend(body.samples, directory, eid, name)
        return store.register_experiment(eid, row["project_id"], row["model_id"], name, directory)

    @app.post(f"{API}/experiments/{{experiment_id}}/judge", status_code=201)
    def experiment_judge(experiment_id: str, body: JudgeIn) -> dict[str, Any]:
        """The same assemblies held against other requirements, as a new experiment. Nothing is
        simulated."""
        refuse_if_busy({experiment_id}, "on this experiment")
        row = store.experiment(experiment_id)
        name = body.name or f"{row['name']}, other requirements"
        eid, directory = store.new_experiment_dir(row["project_id"])
        exp = experiment(experiment_id).judged_by(body.constraints, directory, eid, name)
        out = store.register_experiment(eid, row["project_id"], row["model_id"], name, directory)
        results = exp.results()
        if results:
            services.record_summary(store, eid, exp, "completed" if len(results) == exp.total
                                    else "interrupted")
            out = store.experiment(eid)
        return out

    @app.post(f"{API}/experiments/{{experiment_id}}/tighter")
    def experiment_tighter(experiment_id: str, body: TighterIn) -> dict[str, Any]:
        """The pass rates with closer tolerances, from the assemblies that are simulated."""
        return tighten.tighter(experiment(experiment_id), body.scales)

    @app.get(f"{API}/experiments/{{experiment_id}}/tighter/rank")
    def experiment_tighter_rank(experiment_id: str,
                                factor: float = Query(0.8, ge=0.05, le=0.99)) -> dict[str, Any]:
        """What closing each zone alone would gain."""
        return tighten.rank(experiment(experiment_id), factor)

    @app.get(f"{API}/experiments/{{experiment_id}}/batch")
    def experiment_batch(experiment_id: str,
                         size: int = Query(20, ge=1, le=batch.MAX_BATCH),
                         good: int | None = Query(None, ge=1, le=batch.MAX_BATCH)
                         ) -> dict[str, Any]:
        """What the simulated assemblies say about a batch of machines that is to be built."""
        exp = experiment(experiment_id)
        return batch.of_experiment(exp.manifest, exp.results(), size, good)

    @app.get(f"{API}/experiments/{{experiment_id}}/promise")
    def experiment_promise(experiment_id: str, share: float = Query(0.95, ge=0.5, le=0.9999)
                           ) -> dict[str, Any]:
        """The value of every judged metric that this share of all machines will keep."""
        exp = experiment(experiment_id)
        return promise.of_experiment(exp.manifest, exp.results(), share)

    @app.get(f"{API}/experiments/{{experiment_id}}/progress")
    def experiment_progress(experiment_id: str) -> dict[str, Any]:
        row = store.experiment(experiment_id)
        exp = experiment(experiment_id)
        j = jobs.latest(experiment_id, "experiment")
        done = len(exp.results())
        return {"status": j["status"] if j else row["status"], "job": j, "done": done,
                "total": exp.total, "progress": (j or {}).get("progress") or {}}

    @app.post(f"{API}/experiments/{{experiment_id}}/cancel")
    def experiment_cancel(experiment_id: str) -> dict[str, Any]:
        j = jobs.latest(experiment_id)
        if j is None or j["status"] not in ("queued", "running"):
            raise HTTPException(409, "no running job for this experiment")
        return jobs.cancel(j["id"])

    @app.get(f"{API}/experiments/{{experiment_id}}/results")
    def experiment_results(experiment_id: str, offset: int = Query(0, ge=0),
                           limit: int = Query(200, ge=1, le=2000),
                           status: Literal["all", "failed", "passed", "invalid"] = "all",
                           category: str | None = None) -> dict[str, Any]:
        rows = experiment(experiment_id).results()
        if status == "failed":
            rows = [r for r in rows if r["valid"] and not r["passed"]]
        elif status == "passed":
            rows = [r for r in rows if r["passed"]]
        elif status == "invalid":
            rows = [r for r in rows if not r["valid"]]
        if category:
            rows = [r for r in rows if any(f["category"] == category for f in r["failures"])]
        return {"total": len(rows), "offset": offset, "results": rows[offset:offset + limit]}

    @app.get(f"{API}/experiments/{{experiment_id}}/population")
    def experiment_population(experiment_id: str, metric: list[str] | None = Query(None),
                              values: bool = False) -> dict[str, Any]:
        """Every scenario as one entry per column: verdicts, metrics and, if asked, dimensions."""
        return population.columns(experiment(experiment_id), metric, values)

    @app.post(f"{API}/experiments/{{experiment_id}}/gates")
    def experiment_gates(experiment_id: str, body: GatesIn) -> dict[str, Any]:
        """Pass rate behind inspection gates, from the scenarios that are already simulated."""
        return population.behind_gates(experiment(experiment_id), body.gates, body.matches)

    @app.get(f"{API}/experiments/{{experiment_id}}/gates/suggest")
    def experiment_gates_suggest(experiment_id: str,
                                 accept: float = Query(0.8, gt=0, lt=1)) -> dict[str, Any]:
        return population.suggest(experiment(experiment_id), accept)

    @app.get(f"{API}/experiments/{{experiment_id}}/matches/suggest")
    def experiment_matches_suggest(experiment_id: str,
                                   classes: int = Query(3, ge=2, le=10)) -> dict[str, Any]:
        """The pairs of dimensions whose matching in classes helps most."""
        return population.suggest_matches(experiment(experiment_id), classes)

    @app.get(f"{API}/experiments/{{experiment_id}}/versus/{{before}}")
    def experiment_versus(experiment_id: str, before: str) -> dict[str, Any]:
        """This experiment against an earlier one, judged by the requirements of this one."""
        return versus.compare(experiment(before), experiment(experiment_id))

    @app.get(f"{API}/experiments/{{experiment_id}}/analysis")
    def experiment_analysis(experiment_id: str, metric: str | None = None) -> dict[str, Any]:
        exp = experiment(experiment_id)
        results = exp.results()
        if not results:
            raise HTTPException(409, "the experiment has no results yet")
        summary = summarise(exp.manifest, results)
        x, metrics, valid = exp.metric_matrix()
        hists = {k: histogram(v.tolist()) for k, v in metrics.items()}
        out: dict[str, Any] = {"summary": summary, "histograms": hists,
                               "metrics": sorted(metrics), "variables": exp.names}
        if metric:
            out["sensitivity"] = sens.analyse(exp.names, x, metrics, metric)
            order = [r["parameter"] for r in out["sensitivity"]["rank_correlation"]["rows"][:6]]
            order += [r["parameter"] for r in out["sensitivity"]["symmetric"]["rows"][:6]
                      if r["parameter"] not in order]
            out["scatter"] = {
                p: {"x": x[:, exp.names.index(p)].tolist(), "y": metrics[metric].tolist(),
                    "passed": [bool(r["passed"]) for r in valid]} for p in order}
        return out

    @app.post(f"{API}/experiments/{{experiment_id}}/replay")
    def experiment_replay(experiment_id: str, body: ReplayIn) -> dict[str, Any]:
        exp = experiment(experiment_id)
        model = exp.model()
        out = exp.replay(body.scenario, model, body.motion)
        return out | {"deviations": services.deviations(model, out["stored"]["values"])}

    @app.post(f"{API}/experiments/{{experiment_id}}/optimise", status_code=202)
    def experiment_optimise(experiment_id: str, body: OptimiseIn) -> dict[str, Any]:
        exp = experiment(experiment_id)
        model = exp.model()
        cfg = exp.config
        need_metric = body.kind in ("worst_case", "sobol", "one_at_a_time")
        pcfg: proc.ProcurementConfig | None = None
        if need_metric and not body.metric:
            raise ValueError(f"{body.kind} needs a metric")
        if body.kind == "allocation" and body.allocation is None:
            raise ValueError("allocation needs an allocation configuration")
        if body.kind in ("comparison", "closer") and not body.variants:
            raise ValueError("comparison needs at least one variant")
        if body.kind == "gates" and not body.gates and not body.matches:
            raise ValueError("a verification needs at least one gate or one pair of matched "
                             "dimensions")
        if body.kind == "procurement":
            if body.procurement is None:
                raise ValueError("procurement needs an options configuration")
            pcfg = body.procurement.model_copy(deep=True)
            batch_dir = exp.directory / "procurement_batches"
            for key, text in (body.batches or {}).items():
                slot, _, name = key.partition("/")
                opt = next((o for o in pcfg.slots.get(slot, []) if o.name == name), None)
                if opt is None:
                    raise ValueError(f"batch {key!r}: no option {name!r} in slot {slot!r}")
                batch_dir.mkdir(exist_ok=True)
                fname = f"{hashlib.sha256(key.encode()).hexdigest()[:12]}.csv"
                (batch_dir / fname).write_text(text, encoding="utf-8")
                opt.measurements = fname
            for opts in pcfg.slots.values():   # validate every combination before queueing
                for o in opts:
                    if o.measurements and not (batch_dir / o.measurements).is_file():
                        raise ValueError(f"{o.name}: batch files are uploaded as CSV text")
            for combo in proc.combinations(pcfg):
                proc.combo_spec(model.spec, combo, batch_dir)

        def scalar(metric: str) -> Any:
            def f(row: dict[str, float]) -> float:
                res = evaluate_scenario(model, cfg, row)
                return float(res["metrics"].get(metric, np.nan)) if res["valid"] else np.nan
            return f

        def work(progress: Any, cancel: Any) -> dict[str, Any]:
            space = VariableSpace.from_model(model.spec, cfg.operating)
            if body.kind == "worst_case":
                out = worst_case.search(model, cfg, body.metric or "", body.direction,
                                        body.algorithm, body.budget, body.seed, progress, cancel)
            elif body.kind == "minimise":
                if body.scenario:
                    stored = next((r for r in exp.results() if r["id"] == body.scenario), None)
                    if stored is None:
                        raise ExperimentError(f"scenario {body.scenario!r} not found")
                    failing = exp.row(stored["index"])
                else:
                    if not (exp.directory / "worst_case.json").is_file():
                        raise ExperimentError("name a scenario that fails, or run the worst-case "
                                              "search first")
                    wc = json.loads((exp.directory / "worst_case.json").read_text("utf-8"))
                    failing = wc["configuration"]
                out = worst_case.minimise_failure(model, cfg, failing)
            elif body.kind == "allocation":
                assert body.allocation is not None
                out = alloc.allocate(model, cfg, body.allocation, progress, cancel)
            elif body.kind == "sobol":
                out = sens.sobol(space, scalar(body.metric or ""), body.base_samples,
                                 body.seed, body.variables) | {"metric": body.metric}
            elif body.kind == "one_at_a_time":
                out = {"metric": body.metric, "method": "one-at-a-time, nominal to each bound",
                       "rows": sens.one_at_a_time(space, scalar(body.metric or ""))}
            elif body.kind == "procurement":
                assert pcfg is not None
                total = sum(1 for c in proc.combinations(pcfg) if pcfg.budget is None
                            or sum(o.cost for o in c.values()) <= pcfg.budget)
                done = [0]

                def step(last: str) -> None:
                    done[0] += 1
                    progress({"done": done[0], "total": total, "last": last})
                progress({"done": 0, "total": total})
                out = proc.run(pcfg, model, cfg, exp.directory / "procurement_batches",
                               workers=default_workers(), progress=step, cancel=cancel)
            elif body.kind == "budget":
                out = mechanisms.over_population(exp, body.samples, progress, cancel)
            elif body.kind == "gates":
                out = population.verify(exp, body.gates or [], body.samples, body.seed,
                                        body.matches, progress=progress, cancel=cancel)
            else:
                # a check of closer zones must not meet the assemblies it was judged on
                seed = body.seed + (cfg.sampling.seed + 104_729 if body.kind == "closer" else 0)
                out = alloc.compare_specs(model, cfg, body.variants or {}, body.samples, seed,
                                          progress, cancel)
                if out.get("status") == "cancelled":
                    return {"kind": body.kind, "status": "cancelled"}
            write_atomic(exp.directory / f"{body.kind}.json", json.dumps(out, default=float))
            return {"kind": body.kind, "status": out.get("status", "completed")}
        return jobs.submit(body.kind, experiment_id, work)

    @app.get(f"{API}/experiments/{{experiment_id}}/analyses/{{name}}")
    def experiment_analysis_file(experiment_id: str, name: str) -> Any:
        if name not in ("worst_case", "minimise", "allocation", "sobol", "one_at_a_time",
                        "comparison", "procurement", "gates", "budget", "closer"):
            raise NotFound(f"unknown analysis {name!r}")
        path = experiment(experiment_id).directory / f"{name}.json"
        job_state = jobs.latest(experiment_id, name)
        if not path.is_file():
            return {"available": False, "job": job_state}
        return {"available": True, "job": job_state,
                "result": json.loads(path.read_text(encoding="utf-8"))}

    # ------------------------------------------------------------------ calibration

    @app.post(f"{API}/measurements/import", status_code=201)
    async def measurement_import(project_id: str = Form(...),
                                 file: UploadFile = File(...)) -> dict[str, Any]:
        store.project(project_id)
        name = safe_name(file.filename or "measurement.csv")
        if not name.lower().endswith(".csv"):
            raise ValueError("measurements must be CSV files")
        root = store.home / "projects" / project_id / "measurements"
        root.mkdir(parents=True, exist_ok=True)
        target = root / name
        with target.open("wb") as f:
            shutil.copyfileobj(file.file, f)
        if target.stat().st_size > 50 * 1024 * 1024:
            target.unlink()
            raise HTTPException(413, "measurement files are limited to 50 MB")
        return {"file": name, **preview_csv(target)}

    @app.get(f"{API}/measurements")
    def measurement_list(project_id: str) -> list[dict[str, Any]]:
        root = store.home / "projects" / project_id / "measurements"
        return [{"file": p.name, **preview_csv(p, 3)} for p in sorted(root.glob("*.csv"))
                ] if root.is_dir() else []

    @app.post(f"{API}/calibration", status_code=202)
    def calibration_run(body: CalibrationIn) -> dict[str, Any]:
        row = store.model(body.model_id)
        model = services.load_model(store, body.model_id)
        cal = read_csv(measurement_path(row["project_id"], body.calibration_file), body.config)
        hold = (read_csv(measurement_path(row["project_id"], body.holdout_file), body.config)
                if body.holdout_file else None)
        out_path = Path(row["directory"]) / "calibration.json"

        def work(_progress: Any, _cancel: Any) -> dict[str, Any]:
            result = calibrate(model, body.config, cal, hold)
            result["model_fingerprint"] = model.fingerprint
            write_atomic(out_path, json.dumps(result))
            return {"status": "completed"}
        return jobs.submit("calibration", body.model_id, work)

    @app.get(f"{API}/calibration/{{model_id}}")
    def calibration_get(model_id: str) -> dict[str, Any]:
        path = Path(store.model(model_id)["directory"]) / "calibration.json"
        j = jobs.latest(model_id, "calibration")
        if not path.is_file():
            return {"available": False, "job": j}
        return {"available": True, "job": j,
                "result": json.loads(path.read_text(encoding="utf-8"))}

    # ------------------------------------------------------------------ reports

    @app.get(f"{API}/reports/{{experiment_id}}")
    def report_get(experiment_id: str,
                   format: Literal["json", "markdown", "csv", "pdf"] = "json") -> Any:
        exp = experiment(experiment_id)
        if not exp.results():
            raise HTTPException(409, "the experiment has no results to report")
        if format == "csv":
            return PlainTextResponse(reporting.to_csv(exp), media_type="text/csv", headers={
                "Content-Disposition": f'attachment; filename="{experiment_id}_scenarios.csv"'})
        rep = reporting.build(exp)
        if format == "json":
            return rep
        if format == "markdown":
            return PlainTextResponse(reporting.to_markdown(rep), media_type="text/markdown")
        out = exp.directory / "report"
        out.mkdir(exist_ok=True)
        pdf = reporting.to_pdf(rep, exp, out / "report.pdf")
        return FileResponse(pdf, media_type="application/pdf",
                            filename=f"{experiment_id}_report.pdf")

    @app.get(f"{API}/reports/{{experiment_id}}/sheets")
    def report_sheets(experiment_id: str) -> dict[str, Any]:
        exp = experiment(experiment_id)
        if not exp.results():
            raise HTTPException(409, "the experiment has no results to report")
        key, count = reporting.sheets(reporting.build(exp), exp)
        return {"key": key, "sheets": count}

    @app.get(f"{API}/reports/{{experiment_id}}/sheets/{{key}}/{{number}}")
    def report_sheet(experiment_id: str, key: Annotated[str, PathParam(pattern="^[0-9a-f]{16}$")],
                     number: Annotated[int, PathParam(ge=1, le=500)]) -> FileResponse:
        path = experiment(experiment_id).directory / "report" / "sheets" / key / f"{number}.png"
        if not path.is_file():
            raise HTTPException(404, "no such sheet; ask for the sheets of this report again")
        return FileResponse(path, media_type="image/png", headers={
            "Cache-Control": "private, max-age=31536000, immutable"})

    @app.post(f"{API}/ai/explain")
    def ai(body: AiIn, request: Request) -> dict[str, Any]:
        exp = experiment(body.experiment_id)
        if not exp.results():
            raise HTTPException(409, "the experiment has no results to explain")
        report = reporting.build(exp)
        state = ai_status()
        if state.get("cloud") and state["available"]:
            # each account has a daily budget of cloud questions
            request.app.state.auth.ai_use(request.state.user["id"], int(state["daily_limit"]))
        return ai_explain(report, body.question)

    from motionproof.api.advanced_routes import register as register_advanced

    register_advanced(app, store, jobs)

    from motionproof.api.external_routes import register as register_external

    register_external(app, jobs)

    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")

        @app.middleware("http")
        async def fresh_index(request: Any, call_next: Any) -> Any:
            # index.html names the current build's hashed files; never let a browser reuse an old
            # copy, or it asks for files a rebuild has removed. Hashed assets stay cacheable.
            response = await call_next(request)
            if request.url.path in ("/", "/index.html"):
                response.headers["Cache-Control"] = "no-cache"
            return response
    # last, so the headers and the same-origin check cover every response, 401s included
    install_security(app, security_cfg, API)
    return app
