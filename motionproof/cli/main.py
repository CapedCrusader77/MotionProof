"""``motionproof`` command line interface. Works without the web application.

Exit codes: 0 success, 1 engineering result is negative (failures found, not reproduced,
model blocked), 2 usage or input error.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
import yaml
from pydantic import ValidationError
from rich.console import Console
from rich.table import Table

import motionproof
from motionproof import services
from motionproof.core.display import metric_text, metric_unit
from motionproof.core.units import length_factor
from motionproof.persistence.store import NotFound, Store

app = typer.Typer(help="MotionProof: tolerance-to-dynamics verification for mechanical "
                       "assemblies.", no_args_is_help=True, add_completion=False)
project_app = typer.Typer(help="Projects of the workspace.", no_args_is_help=True)
model_app = typer.Typer(help="Mechanical model files.", no_args_is_help=True)
tolerance_app = typer.Typer(help="Tolerance specifications.", no_args_is_help=True)
assembly_app = typer.Typer(help="Virtual as-manufactured assemblies.", no_args_is_help=True)
experiment_app = typer.Typer(help="Virtual manufacturing experiments.", no_args_is_help=True)
calibration_app = typer.Typer(help="Calibration against measurements.", no_args_is_help=True)
reference_app = typer.Typer(help="Synthetic reference design.", no_args_is_help=True)
for name, sub in (("project", project_app), ("model", model_app),
                  ("tolerance", tolerance_app), ("assembly", assembly_app),
                  ("experiment", experiment_app),
                  ("calibration", calibration_app), ("reference", reference_app)):
    app.add_typer(sub, name=name)

console = Console()
err = Console(stderr=True)
HomeOpt = Annotated[Path | None, typer.Option("--home", help="Workspace directory "
                                              "(default: ./workspace or $MOTIONPROOF_HOME).")]


def fail(message: str, code: int = 2) -> NoReturn:
    err.print(f"[red]error:[/red] {message}")
    raise typer.Exit(code)


def guard(fn: Any) -> Any:
    """Turn expected errors into clean messages and exit code 2."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except typer.Exit:
            raise
        except NotFound as exc:
            fail(str(exc.args[0]))
        except ValidationError as exc:
            lines = [f"  {'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
            fail("invalid configuration:" + "".join(f"\n{x}" for x in lines))
        except (ValueError, KeyError, FileNotFoundError, RuntimeError) as exc:
            fail(str(exc.args[0]) if exc.args else str(exc))
    return wrapper


def _model(path: Path) -> Any:
    from motionproof.model import MechanicalModel

    return MechanicalModel.load(path)


def _experiment(home: Path | None, exp: str) -> Any:
    from motionproof.experiments.runner import Experiment

    p = Path(exp)
    if (p / "manifest.json").is_file():
        return Experiment.open(p)
    return Experiment.open(Store(home).experiment(exp)["directory"])


def _default_project(store: Store) -> str:
    projects = store.projects()
    return str(projects[-1]["id"] if projects else store.create_project("default")["id"])


@app.callback(invoke_without_command=True)
def main(version: Annotated[bool, typer.Option("--version", help="Show the version.")] = False
         ) -> None:
    if version:
        console.print(f"motionproof {motionproof.__version__}")
        raise typer.Exit


@project_app.command("list")
@guard
def project_list(home: HomeOpt = None) -> None:
    """The projects of the workspace."""
    store = Store(home)
    table = Table("id", "name", "models", "experiments", "description")
    for p in store.projects():
        table.add_row(p["id"], p["name"], str(len(store.models(p["id"]))),
                      str(len(store.experiments(p["id"]))), p["description"] or "")
    console.print(table)


@project_app.command("export")
@guard
def project_export(project: str, output: Annotated[Path | None, typer.Argument(
        help="file to write; by default named after the project")] = None,
        home: HomeOpt = None) -> None:
    """Pack a project with its models, experiments and analyses into one file."""
    from motionproof.persistence import archive

    store = Store(home)
    target = output or Path(archive.file_name(store.project(project)))
    if target.exists():
        fail(f"{target} exists already")
    said = archive.write(store, project, target)
    console.print(f"{target}: {said['models']} models, {said['experiments']} experiments, "
                  f"{said['bytes'] / 1e6:.1f} MB")


@project_app.command("import")
@guard
def project_import(file: Path, home: HomeOpt = None) -> None:
    """Read a project file as a new project."""
    from motionproof.persistence import archive

    row = archive.read(Store(home), file)
    console.print(f"[bold]{row['id']}[/bold] {row['name']}")


@app.command()
@guard
def doctor() -> None:
    """Check the environment: dependencies, MuJoCo, CAD kernel, workspace."""
    import importlib

    table = Table("check", "result")
    ok = True
    for mod in ("numpy", "scipy", "mujoco", "trimesh", "cadquery", "OCP", "fastapi",
                "matplotlib", "yaml", "pydantic"):
        try:
            m = importlib.import_module(mod)
            table.add_row(mod, f"[green]{getattr(m, '__version__', 'ok')}[/green]")
        except Exception as exc:
            ok = False
            table.add_row(mod, f"[red]missing ({exc})[/red]")
    try:
        from motionproof.simulation.tasks import StaticHold

        with tempfile.TemporaryDirectory() as tmp:
            from motionproof.reference.nema17_arm import write_reference_project

            m = _model(write_reference_project(tmp))
            r = m.simulate(StaticHold(pose={"shoulder": 0.0}), keep_trace=False)
            table.add_row("reference simulation",
                          "[green]ok[/green]" if r.valid else "[red]invalid[/red]")
            ok &= r.valid
    except Exception as exc:
        ok = False
        table.add_row("reference simulation", f"[red]{exc}[/red]")
    from motionproof.ai.assistant import status

    ai = status()
    table.add_row("optional AI (Ollama)", "available" if ai["available"]
                  else f"not available: {ai['reason']} (not required)")
    console.print(table)
    raise typer.Exit(0 if ok else 1)


@app.command()
@guard
def inspect(file: Path, as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Inspect a CAD or model file (STEP, STL, OBJ, URDF, MJCF) without importing it."""
    from motionproof.cad.importers import inspect_file

    with tempfile.TemporaryDirectory() as tmp:
        info = inspect_file(file, tmp)
    if as_json:
        console.print_json(json.dumps(info))
        return
    console.print(f"[bold]{info['file']}[/bold]  format {info['format']}  "
                  f"units {info['units'].get('geometry')}  sha256 {info['sha256'][:16]}")
    table = Table("component", "valid", "volume mm³", "mass kg", "bbox")
    for c in info["components"]:
        vol = "-" if c["volume_mm3"] is None else f"{c['volume_mm3']:.2f}"
        mass = "-" if c["mass_kg"] is None else f"{c['mass_kg']:.4f}"
        bbox = "-" if not c["bbox"] else " x ".join(
            f"{b - a:.2f}" for a, b in zip(*c["bbox"], strict=True))
        table.add_row(c["name"], str(c["valid"]), vol, mass, bbox)
    console.print(table)
    for w in info["warnings"]:
        console.print(f"[yellow]warning:[/yellow] {w}")


def _seed_demo_in_background(home: Path | None) -> None:
    """First start on a computer: add a Demo project (the CAD kernel takes a few seconds, so the
    server does not wait for it)."""
    import logging
    import threading

    from motionproof.persistence.store import Store
    from motionproof.services import seed_demo

    def work() -> None:
        try:
            seed_demo(Store(home))
        except Exception:                      # the app works without it
            logging.getLogger("motionproof").exception("could not create the demo project")

    threading.Thread(target=work, name="seed-demo", daemon=True).start()


@app.command()
@guard
def serve(host: str = "127.0.0.1", port: int = 8000, home: HomeOpt = None,
          production: Annotated[bool, typer.Option(
              "--production", help="Settings for a server other people can reach: Secure "
              "cookies, closed registration, HSTS, no API docs page, no serial devices. Put it "
              "behind an https reverse proxy (docs/hosting.md).")] = False,
          trusted_proxies: Annotated[str, typer.Option(
              help="Addresses whose X-Forwarded-* headers are believed (the reverse proxy)."
              )] = "127.0.0.1",
          require_sign_in: Annotated[bool, typer.Option(
              "--require-sign-in", help="Ask for an account even on this computer. Without it, "
              "a server on 127.0.0.1 opens straight into the first account's workspace."
              )] = False
          ) -> None:
    """Start the API (and the built web application, when frontend/dist exists)."""
    import os

    import uvicorn

    if production:
        os.environ["MOTIONPROOF_PRODUCTION"] = "1"
    elif host in ("127.0.0.1", "localhost", "::1") and not require_sign_in:
        os.environ.setdefault("MOTIONPROOF_LOCAL", "1")
    from motionproof.api.app import create_app
    from motionproof.api.security import SecurityConfig

    cfg = SecurityConfig.from_env()
    if host not in ("127.0.0.1", "localhost", "::1"):
        console.print(f"[bold yellow]Listening on {host}, which other machines can reach.[/]\n"
                      "Passwords and session cookies must not cross a network in clear text: "
                      "put an https reverse proxy in front and prefer --host 127.0.0.1 "
                      "(see docs/hosting.md).")
        if cfg.local:
            console.print("[bold yellow]No sign-in (MOTIONPROOF_LOCAL): only expose this on your "
                          "own computer, for Docker with -p 127.0.0.1:8000:8000.[/]")
        elif cfg.registration == "open":
            console.print("[bold yellow]Registration is open: anyone who can reach this server "
                          "can create an account. Use --production or "
                          "MOTIONPROOF_REGISTRATION=closed.[/]")
    server = create_app(home)  # before the demo starts: it marks what a crash left running
    if cfg.local:
        _seed_demo_in_background(home)
    uvicorn.run(server, host=host, port=port, log_level="info",
                server_header=False, proxy_headers=production,
                forwarded_allow_ips=trusted_proxies if production else None)


account_app = typer.Typer(help="Accounts of the web application (work on the server's files, "
                               "stop the server first when changing passwords).",
                          no_args_is_help=True)
app.add_typer(account_app, name="account")


StdinOpt = Annotated[bool, typer.Option(
    "--password-stdin", help="Read the password from standard input instead of asking "
    "(for scripts; keeps it out of the command line).")]


def _password(prompt: str, from_stdin: bool) -> str:
    if from_stdin:
        import sys

        return sys.stdin.readline().rstrip("\r\n")
    return str(typer.prompt(prompt, hide_input=True, confirmation_prompt=True))


def _auth_store(home: Path | None) -> Any:
    from motionproof.api.auth import AuthStore
    from motionproof.persistence.store import default_home

    root = Path(home).resolve() if home else default_home()
    root.mkdir(parents=True, exist_ok=True)
    return AuthStore(root)


@account_app.command("create")
@guard
def account_create(email: str, name: Annotated[str, typer.Option(help="Display name")] = "",
                   home: HomeOpt = None, password_stdin: StdinOpt = False) -> None:
    """Create an account. The first account of a server is its administrator; on a --production
    server (registration closed) this is how that first account is made."""
    password = _password("Password (at least 8 characters)", password_stdin)
    user = _auth_store(home).register(email, password, name)
    console.print(f"created [bold]{user['email']}[/bold]"
                  f"{' (administrator)' if user['admin'] else ''}")


@account_app.command("reset-password")
@guard
def account_reset_password(email: str, home: HomeOpt = None,
                           password_stdin: StdinOpt = False) -> None:
    """Set a new password for an account (its sessions are signed out everywhere)."""
    store = _auth_store(home)
    user = next((u for u in store.users() if u["email"] == email.strip().lower()), None)
    if user is None:
        fail(f"no account with the email {email}")
        return
    password = _password("New password (at least 8 characters)", password_stdin)
    store.set_password(user["id"], password)
    console.print(f"password set for [bold]{user['email']}[/bold]")


@account_app.command("list")
@guard
def account_list(home: HomeOpt = None) -> None:
    """List the accounts."""
    t = Table("id", "email", "name", "role")
    for u in _auth_store(home).users():
        t.add_row(str(u["id"]), u["email"], u["name"], "administrator" if u["admin"] else "member")
    console.print(t)


@reference_app.command("create")
@guard
def reference_create(directory: Path) -> None:
    """Write the synthetic NEMA 17 planetary-joint reference model to DIRECTORY."""
    from motionproof.reference.nema17_arm import write_reference_project

    path = write_reference_project(directory)
    console.print(f"reference model written to {path}")
    console.print("[yellow]synthetic design: every value is an illustrative assumption[/yellow]")


@reference_app.command("hinge")
@guard
def reference_hinge(output: Path) -> None:
    """Write a small synthetic STEP assembly (three parts, one hinge) to try the import with."""
    from motionproof.reference.hinge import write_hinge_step

    console.print(f"synthetic STEP assembly written to {write_hinge_step(output)}")


@reference_app.command("slide")
@guard
def reference_slide(output: Path) -> None:
    """Write a small synthetic STEP assembly of a linear axis (a ram in two bushings)."""
    from motionproof.reference.slide import write_slide_step

    console.print(f"synthetic STEP assembly written to {write_slide_step(output)}")


@reference_app.command("arm")
@guard
def reference_arm(output: Path) -> None:
    """Write the URDF file of a synthetic six-axis arm to try the import of robots with."""
    from motionproof.reference import EXAMPLE_ARM

    output.write_bytes(EXAMPLE_ARM.read_bytes())
    console.print(f"synthetic robot arm written to {output}")


@model_app.command("validate")
@guard
def model_validate(model_file: Path,
                   as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Validate a model file and print its readiness report."""
    rep = services.readiness(_model(model_file))
    if as_json:
        console.print_json(json.dumps(rep))
    else:
        table = Table("area", "status", "detail")
        colours = {"ok": "green", "warning": "yellow", "error": "red", "info": "cyan"}
        for c in rep["checks"]:
            table.add_row(c["area"], f"[{colours[c['status']]}]{c['status']}[/]", c["message"])
        console.print(table)
        console.print(f"readiness: [bold]{rep['status']}[/bold]  fidelity: {rep['fidelity']}")
    raise typer.Exit(1 if rep["status"] == "blocked" else 0)


@model_app.command("simulate")
@guard
def model_simulate(
        model_file: Path,
        task_file: Annotated[Path, typer.Argument(help="JSON or YAML file with one task")],
        as_json: Annotated[bool, typer.Option("--json", help="metrics and FRF as JSON")] = False,
        drives: Annotated[Path | None, typer.Option(
            "--drives", help="YAML or JSON patch merged into the drives for this run only "
                             "(a what-if; the model file is not changed)")] = None,
) -> None:
    """Run one task on the nominal design and print its metrics.

    The task file holds one task as in an experiment, for example
    ``{"type": "frequency_response", "pose": {"shoulder": 0}, "joint": "shoulder"}``.
    ``--drives`` takes a patch such as ``{shoulder: {controller: {kind: stepper}}}``.
    Exit code 1 when the simulation is invalid.
    """
    from pydantic import TypeAdapter

    from motionproof.optimisation.procurement import merge_patch
    from motionproof.simulation.tasks import Task

    raw = yaml.safe_load(task_file.read_text(encoding="utf-8"))
    task = TypeAdapter(Task).validate_python(raw.get("task", raw))
    model = _model(model_file)
    if drives is not None:
        patch = yaml.safe_load(drives.read_text(encoding="utf-8")) or {}
        current = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)["drives"]
        unknown = sorted(set(patch) - set(current))
        if unknown:
            raise typer.BadParameter(f"--drives names joints without a drive: {unknown}")
        for joint, change in patch.items():
            merge_patch(current[joint], change)
        model = model.with_drives(current)
    res = model.simulate(task, keep_trace=True)
    frf = {k: res.trace[k] for k in ("frf_frequency", "frf_gain", "frf_phase",
                                     "frf_distortion") if k in res.trace}
    if as_json:
        console.print_json(json.dumps({"valid": res.valid, "message": res.message,
                                       "metrics": res.metrics, **frf}))
    else:
        if not res.valid:
            console.print(f"[red]invalid simulation:[/red] {res.message}")
        elif res.message:
            console.print(f"[yellow]note:[/yellow] {res.message}")
        table = Table("metric", "value", "unit")
        for k, v in sorted(res.metrics.items()):
            factor, unit = metric_unit(k)
            table.add_row(k, f"{v * factor + 0.0:.6g}", unit)  # + 0.0: no "-0"
        console.print(table)
        if frf:
            bode = Table("frequency Hz", "gain", "gain dB", "phase deg", "distortion")
            for f, g, ph, dist in zip(frf["frf_frequency"], frf["frf_gain"], frf["frf_phase"],
                                      frf["frf_distortion"], strict=True):
                db = 20 * math.log10(g) if g > 0 else float("-inf")
                bode.add_row(f"{f:g}", f"{g:.4g}", f"{db:+.2f}", f"{math.degrees(ph):+.1f}",
                             f"{100 * dist:.1f}%")
            console.print(bode)
    raise typer.Exit(0 if res.valid else 1)


@model_app.command("heat")
@guard
def model_heat(
        model_file: Path,
        task_file: Annotated[Path, typer.Argument(help="JSON or YAML file with one task")],
        pause: Annotated[float, typer.Option(min=0, help="seconds between two runs")] = 0.0,
        hold: Annotated[bool, typer.Option(
            "--hold", help="the motors hold the load during the pause")] = False,
        ambient: Annotated[float, typer.Option(help="degC around the motors")] = 25.0,
        hours: Annotated[float, typer.Option(help="time of use")] = 8.0) -> None:
    """How warm the motors get when a task is repeated for hours.

    Needs the torque constant, winding resistance, thermal resistance and thermal time constant of
    the motor. Exit code 1 when a winding passes its highest temperature.
    """
    from pydantic import TypeAdapter

    from motionproof.simulation.tasks import Task
    from motionproof.transmissions.thermal import of_task

    raw = yaml.safe_load(task_file.read_text(encoding="utf-8"))
    task = TypeAdapter(Task).validate_python(raw.get("task", raw))
    out = of_task(_model(model_file), task, None, pause, hold, ambient, hours)
    hot = False
    for name, j in out["joints"].items():
        if "missing" in j:
            console.print(f"{name}: [dim]{j['missing']}[/dim]")
            continue
        now = "" if j["runs_away"] or not j["curve"]["winding"] else (
            f"after {hours:g} h {j['curve']['winding'][-1]:.0f} degC, ")
        console.print(f"[bold]{name}[/bold]: {j['loss']:.3g} W of copper loss while it moves; "
                      f"{now}" + (
                          "[red]the winding gets hotter and hotter[/red]" if j["runs_away"] else
                          f"in the end {j['settled_peak']:.0f} degC"))
        hot = hot or j["runs_away"]
        if j["within_limit"] is False:
            hot = True
            need = j["pause_needed"]
            console.print(f"  [red]passes {j['limit']:g} degC after "
                          f"{j['time_to_limit'] / 60:.1f} min[/red]; " + (
                              "no pause is long enough" if need is None else
                              f"a pause of {need:.1f} s keeps it below"))
    raise typer.Exit(1 if hot else 0)


@model_app.command("history")
@guard
def model_history(model: str, restore: Annotated[int | None, typer.Option(
        help="make this version the current one again")] = None, home: HomeOpt = None) -> None:
    """The edits of a model of the workspace, the latest first. MODEL is its id."""
    from motionproof.persistence.history import versions

    store = Store(home)
    if restore is not None:
        services.restore_spec(store, model, restore)
        console.print(f"{model} is as it was in version {restore}; the one it replaces is kept")
        return
    table = Table("version", "replaced", "by changing")
    for v in versions(Path(store.model(model)["directory"])):
        names = list(dict.fromkeys(f"{c['kind']} {c['name']}".strip() for c in v["changes"]))
        table.add_row(str(v["number"]), v["at"], ", ".join(names[:6])
                      + (f" and {len(names) - 6} more" if len(names) > 6 else "") or "nothing")
    console.print(table)


def _size(joints: dict[str, list[dict[str, object]]]) -> str:
    """How much of a mechanism the joints have: "6.8 mrad", "1500 N*m/rad, 0.05 N*m"."""
    small = {"rad": (1e3, "mrad"), "m": (1e6, "um")}
    parts = []
    for joint, measures in joints.items():
        said = []
        for m in measures:
            k, unit = small.get(str(m["unit"]), (1.0, str(m["unit"])))
            said.append(f"{m['name']} {float(str(m['value'])) * k:.4g} {unit}".rstrip())
        parts.append((f"{joint}: " if len(joints) > 1 else "") + ", ".join(said))
    return "; ".join(parts)


@model_app.command("budget")
@guard
def model_budget(
        model_file: Path,
        task_file: Annotated[Path, typer.Argument(help="JSON or YAML file with one task")],
        metric: Annotated[str | None, typer.Option(help="result to split up; default: the one "
                                                        "the task is about")] = None,
        as_json: Annotated[bool, typer.Option("--json", help="every metric as JSON")] = False,
) -> None:
    """Error budget by mechanism: what the error of a task is made of.

    Runs the task on the nominal design as it is, without each mechanism in turn (backlash,
    windup, friction, position of the axis, transmission error, zero offset), and with each alone.
    Windup is cut to a tenth instead, by a gearbox ten times as stiff.
    """
    from pydantic import TypeAdapter

    from motionproof.core.display import metric_value
    from motionproof.sensitivity.mechanisms import error_budget
    from motionproof.simulation.tasks import Task

    raw = yaml.safe_load(task_file.read_text(encoding="utf-8"))
    task = TypeAdapter(Task).validate_python(raw.get("task", raw))
    with console.status("error budget") as status:
        out = error_budget(_model(model_file), task, progress=lambda p: status.update(
            f"{p['done']} of {p['total']} runs"))
    if as_json:
        console.print_json(json.dumps(out))
        raise typer.Exit(0 if out["status"] == "completed" else 1)
    if out["status"] != "completed":
        console.print(f"[red]no budget:[/red] {'; '.join(out['notes'])}")
        raise typer.Exit(1)
    usual = {"reversal": "direction_error_ee", "repeat_cycles": "repeatability",
             "workspace_sweep": "ee_error_max"}
    name = metric or usual.get(task.type, "ee_error_final")
    if name not in out["metrics"]:
        raise typer.BadParameter(f"the task has no result {name!r}; it has: "
                                 f"{', '.join(sorted(out['metrics']))}")

    def shown(metrics: dict[str, float] | None,
              spread: dict[str, list[float]] | None = None) -> str:
        if metrics is None or name not in metrics:
            return "-"
        text = metric_value(name, metrics[name])
        lo, hi = (spread or {}).get(name, (0.0, 0.0))
        if hi - lo <= 0.05 * abs(metrics[name]):
            return text
        least, most = metric_value(name, lo), metric_value(name, hi)
        same = least.split()[-1] == most.split()[-1]
        return f"{text} ({least.split()[0] if same else least} to {most})"

    console.print(f"{name}: {shown(out['metrics'], out['range']['metrics'])}; with an ideal drive "
                  f"train {shown(out['ideal'], out['range']['ideal'])}")
    if out["runs"] > 1:
        console.print(f"[dim]the middle of {out['runs']} runs, the move up to a tenth slower and "
                      "faster; in brackets their range[/dim]")
    table = Table("mechanism", "how much there is", "without it", "it alone", "what helps")
    order = sorted(out["mechanisms"], key=lambda m: (m["without"] or {}).get(name, math.inf))
    for m in order:
        table.add_row(m["title"], _size(m["joints"]), shown(m["without"], m["range"]["without"]),
                      shown(m["alone"], m["range"]["alone"]), m["cure"])
    console.print(table)
    if out["joints"]:
        joints = Table("joint", "with this joint ideal", "only this joint not ideal")
        for j in sorted(out["joints"], key=lambda j: (j["without"] or {}).get(name, math.inf)):
            joints.add_row(j["joint"], shown(j["without"], j["range"]["without"]),
                           shown(j["alone"], j["range"]["alone"]))
        console.print(joints)
    for n in out["notes"]:
        console.print(f"[yellow]{n}[/yellow]")
    console.print(f"[dim]{out['note']}[/dim]")


@model_app.command("loads")
@guard
def model_loads(
        model_file: Path,
        task_file: Annotated[Path, typer.Argument(help="JSON or YAML file with one task")],
        joint: Annotated[list[str] | None, typer.Option(
            help="A joint the task moves; repeat for more (default: the driven joints).")] = None,
        as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """What a task asks of every joint, and how well its drive covers that.

    Torque (or force), speed and inertia by inverse dynamics, without a simulation. With a drive:
    its share of the motor's torque, continuous torque and speed, and the gear ratios that would do.
    """
    from pydantic import TypeAdapter

    from motionproof.simulation.tasks import Task
    from motionproof.transmissions.sizing import requirements

    raw = yaml.safe_load(task_file.read_text(encoding="utf-8"))
    task = TypeAdapter(Task).validate_python(raw.get("task", raw))
    found = requirements(_model(model_file), task, joint or None)
    if as_json:
        console.print_json(json.dumps(found))
        return
    table = Table("joint", "peak load", "RMS", "at rest", "peak speed", "inertia")
    share = Table("joint", "peak torque", "continuous", "speed", "ratio", "ratios that do")
    for r in found["joints"]:
        load, speed, mass = ("N", "m/s", "kg") if r["slides"] else ("N*m", "rad/s", "kg*m2")
        table.add_row(r["joint"], f"{r['load_peak']:.4g} {load}", f"{r['load_rms']:.4g}",
                      f"{r['load_hold']:.4g}", f"{r['speed_peak']:.4g} {speed}",
                      f"{r['inertia_max']:.3g} {mass}")
        if d := r.get("drive"):
            ends = ["any" if v is None else f"{v:.3g}" for v in d["ratio_range"] or ()]
            fits = " to ".join(ends) or "none"
            shares = [
                "too fast" if v is None else f"[{'red' if v > 1 else 'green'}]{100 * v:.0f}%[/]"
                for v in (d["torque_share"], d["continuous_share"], d["speed_share"])]
            share.add_row(r["joint"], *shares, f"{d['ratio']:g}", fits)
    console.print(table)
    if share.row_count:
        console.print("share of what the motor can do:")
        console.print(share)


@model_app.command("drives")
@guard
def model_drives(
        model_file: Path,
        joints: Annotated[list[str] | None, typer.Argument(
            help="Joints to drive (default: all that are neither driven nor held).")] = None,
        save: Annotated[bool, typer.Option(help="Add the drives to the model.")] = False) -> None:
    """Suggest a drive for joints that have none: invented values, marked as assumed.

    They are sized from the limits in the model file, or from the weight and inertia the joint
    carries, and serve for a first run until data sheets are at hand.
    """
    from motionproof.transmissions.sizing import suggest_drive, undriven

    model = _model(model_file)
    names = joints or undriven(model)
    if not names:
        fail("every joint is driven or held")
    known = [j for j in names if j in model.spec.drives]
    if save and known:
        fail(f"{', '.join(known)}: already driven. Remove the drive from the model first, or leave "
             "out --save to see the suggestion only")
    found = {j: suggest_drive(model, j) for j in names}
    console.print(yaml.safe_dump({"drives": found}, sort_keys=False), markup=False)
    if save:
        raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
        raw["drives"] = {**raw.get("drives", {}), **found}
        raw["held_joints"] = {k: v for k, v in raw.get("held_joints", {}).items() if k not in found}
        if not raw.get("end_effector"):
            last = [c for c in model.inventory.get("components", []) if c["body"] != "world"][-1]
            raw["end_effector"] = {"body": last["body"], "offset": [0.0, 0.0, 0.0]}
        saved = type(model).from_dict(raw, model.directory).save()
        console.print(f"{len(found)} drives added to {saved}")


@model_app.command("import")
@guard
def model_import(file: Path, directory: Path,
                 name: Annotated[str | None, typer.Option(help="Model name.")] = None,
                 mesh_units: Annotated[str | None, typer.Option(
                     help="Length unit of an STL or OBJ file (mm, cm, m, in).")] = None) -> None:
    """Import a CAD or model file into a new model directory."""
    if (directory / "model.yaml").exists():
        fail(f"{directory} already holds a model")
    model, inv = services.import_to_directory(file, directory, name, mesh_units)
    console.print(f"{len(inv['components'])} components imported to {directory / 'model.yaml'}")
    for w in inv["warnings"]:
        console.print(f"[yellow]warning:[/yellow] {w}", markup=True)
    if model.mj_model is not None and not model.spec.drives:
        console.print(f"next: motionproof model drives {directory} --save gives every joint a "
                      "drive to start with; motionproof model loads tells what a task asks of it")
    if inv["format"] == "step" and model.mj_model is None:
        console.print(f"next: motionproof model pairs {directory} lists the shafts that sit in "
                      "bores; motionproof model mechanism builds the moving model")


@model_app.command("pairs")
@guard
def model_pairs(model_file: Path,
                as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """List the shafts that sit in a bore of another part of a STEP import: candidate joints."""
    from motionproof.cad.mechanism import find_pairs

    pairs = find_pairs(_model(model_file).inventory)
    if as_json:
        console.print_json(json.dumps(pairs))
        return
    table = Table("pair", "bore", "ø mm", "shaft", "ø mm", "clearance µm", "engaged mm",
                  "axis through", "direction")
    for p in pairs:
        table.add_row(p["id"], p["bore"]["name"], f"{p['bore']['diameter']:.4f}",
                      p["shaft"]["name"], f"{p['shaft']['diameter']:.4f}",
                      f"{p['clearance_mm'] * 1e3:.1f}", f"{p['engaged_mm']:.2f}",
                      ", ".join(f"{v:.2f}" for v in p["centre"]),
                      ", ".join(f"{v:.3g}" for v in p["direction"]))
    console.print(table)
    if not pairs:
        console.print("no shaft sits in a bore of another part")


@model_app.command("mechanism")
@guard
def model_mechanism(model_file: Path, mechanism_file: Annotated[Path, typer.Argument(
        help="YAML or JSON: bodies (moving parts and the cylinders that carry each joint), "
             "materials (densities) and the point to report.")]) -> None:
    """Build the dynamics model of a STEP import (docs/step-to-motion.md)."""
    from motionproof.cad.mechanism import MechanismRequest
    from motionproof.model import MechanicalModel

    model = _model(model_file)
    request = MechanismRequest.model_validate(yaml.safe_load(
        mechanism_file.read_text(encoding="utf-8")))

    def save(raw: dict[str, Any]) -> MechanicalModel:
        new = MechanicalModel.from_dict(raw, model.directory)
        new.save()
        return new

    built = services.apply_mechanism(model, request, save)
    table = Table("joint", "moves", "axis through mm", "direction", "mass kg")
    for j in built.inventory["dynamics"]["joints"]:
        mass = sum(c["mass_kg"] or 0.0 for c in built.inventory["components"]
                   if c["body"] == j["body"])
        table.add_row(j["name"], j["body"], ", ".join(f"{1e3 * v:.3f}" for v in j["pos"]),
                      ", ".join(f"{v:.3g}" for v in j["axis"]), f"{mass:.4f}")
    console.print(table)
    for a in built.spec.assumptions:
        console.print(f"[yellow]note:[/yellow] {a}")
    console.print(f"saved to {built.directory / 'model.yaml'}; add a drive to simulate it")


@tolerance_app.command("inspect")
@guard
def tolerance_inspect(model_file: Path) -> None:
    """List tolerances, fit classes, capability indices and validation findings."""
    rev = services.tolerance_review(_model(model_file))
    spec = _model(model_file).spec
    table = Table("id", "nominal", "limits", "unit", "distribution", "mean", "std",
                  "out of spec", "confidence")
    for t, r in zip(spec.tolerances, rev["review"], strict=True):
        table.add_row(t.id, f"{t.nominal:g}", f"{t.lower:+g}/{t.upper:+g}", t.unit,
                      t.distribution.type, f"{r['mean']:.5g}", f"{r['std']:.3g}",
                      f"{100 * r['fraction_out_of_spec']:.2f}%", t.confidence.value)
    console.print(table)
    for f in rev["fits"]:
        console.print(f"fit {f['fit']}: {f['class']} fit, clearance "
                      f"{f['min_clearance']:+.4f} to {f['max_clearance']:+.4f} {f['unit']}")
    for r in rev["review"]:
        if r["capability"]:
            c = r["capability"]
            console.print(f"capability {c['tolerance']}: Cp {c['cp']:.2f}, Cpk {c['cpk']:.2f} "
                          f"({c['basis']} process data)")
    for f in rev["findings"]:
        colour = {"error": "red", "warning": "yellow"}.get(f["severity"], "cyan")
        console.print(f"[{colour}]{f['severity']}[/] {f['tolerance'] or '-'}: {f['message']}")


@tolerance_app.command("iso")
@guard
def tolerance_iso(size: Annotated[list[str], typer.Argument(
        help="nominal sizes with their classes, for example '8 g6' '22 H7'")]) -> None:
    """The limits of ISO 286 tolerance classes; of a hole and a shaft of one size also the fit."""
    from motionproof.tolerances.iso286 import parse

    found = [parse(text) for text in size]
    table = Table("size", "upper mm", "lower mm", "from mm", "to mm")
    for f in found:
        table.add_row(f"{f.nominal:g} {f.name}", f"{f.upper:+.4g}", f"{f.lower:+.4g}",
                      f"{f.nominal + f.lower:.7g}", f"{f.nominal + f.upper:.7g}")
    console.print(table)
    holes, shafts = [f for f in found if f.hole], [f for f in found if not f.hole]
    if len(holes) == len(shafts) == 1 and holes[0].nominal == shafts[0].nominal:
        low, high = (1000 * (holes[0].lower - shafts[0].upper),
                     1000 * (holes[0].upper - shafts[0].lower))
        kind = "clearance" if low >= 0 else "interference" if high <= 0 else "transition"
        console.print(f"{holes[0].name}/{shafts[0].name}: {kind} fit, clearance {low:+.1f} to "
                      f"{high:+.1f} um")


@tolerance_app.command("export")
@guard
def tolerance_export(model_file: Path, output: Annotated[Path | None, typer.Option(
        "--output", "-o", help="file to write; default: the terminal")] = None) -> None:
    """The tolerances as a table (CSV) that a spreadsheet opens."""
    from motionproof.tolerances.table import to_csv

    text = to_csv(_model(model_file).spec)
    if output is None:
        typer.echo(text.removeprefix("\ufeff"), nl=False)
    else:
        output.write_bytes(text.encode("utf-8"))
        console.print(f"written to {output}")


@tolerance_app.command("import")
@guard
def tolerance_import(model_file: Path, table_file: Path, dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="only say what would change")] = False) -> None:
    """Read a table of tolerances back: changed rows change, new rows are added, none is deleted.

    When the limits of a row are new and its distribution was not edited, the distribution follows
    the limits. With any problem in the table nothing is written."""
    from motionproof.model import MechanicalModel
    from motionproof.tolerances.table import plan

    model = _model(model_file)
    out = plan(model.spec, table_file.read_text(encoding="utf-8-sig"))
    if out["errors"]:
        for e in out["errors"]:
            console.print(f"[red]line {e['line']}[/red] {e['id']}: {e['message']}")
        fail("nothing was written")
    table = Table("tolerance", "", "before", "after")
    for r in out["rows"]:
        if r["status"] == "new":
            table.add_row(r["id"], "new", "", "")
        for c in r["changes"]:
            table.add_row(r["id"], c["field"], *("" if c[k] is None else f"{c[k]:.6g}"
                                                 if isinstance(c[k], float) else str(c[k])
                                                 for k in ("before", "after")))
        for n in r["notes"]:
            table.add_row(r["id"], n, "", "")
    touched = [r for r in out["rows"] if r["status"] != "same"]
    if not touched:
        console.print("nothing to change")
        return
    console.print(table)
    count = "1 tolerance" if len(touched) == 1 else f"{len(touched)} tolerances"
    if dry_run:
        console.print(f"{count} would change")
        return
    raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    MechanicalModel.from_dict(raw | {"tolerances": out["tolerances"]}, model.directory).save()
    console.print(f"{count} written to {model_file}")


@assembly_app.command("generate-variants")
@guard
def assembly_generate(model_file: Path, samples: int = 10, seed: int = 0,
                      method: str = "monte_carlo",
                      output: Annotated[Path | None, typer.Option("--output", "-o")] = None
                      ) -> None:
    """Generate virtual as-manufactured variants and their derived assembly quantities."""
    data = services.generate_variants(_model(model_file), method, samples, seed)  # type: ignore[arg-type]
    if output:
        output.write_text(json.dumps(data, indent=1), encoding="utf-8")
        console.print(f"{len(data['variants'])} variants written to {output}")
    table = Table("variant", "backlash mrad", "radial play µm", "fits", "violations",
                  "out of spec")
    for v in data["variants"][:25]:
        j = next(iter(v["joints"].values()), None)
        fits = ", ".join(f"{f['clearance'] * 1000:+.1f}" for f in v["fits"])
        table.add_row(v["id"], "-" if j is None else f"{j['backlash'] * 1e3:.3f}",
                      "-" if j is None else f"{j['radial_play'] * 1e6:.1f}", fits,
                      str(len(v["violations"])), str(len(v["out_of_spec"])))
    console.print(table)


def _assignments(pairs: list[str]) -> dict[str, float]:
    out = {}
    for p in pairs:
        key, sep, value = p.partition("=")
        try:
            if not sep:
                raise ValueError
            out[key.strip()] = float(value)
        except ValueError:
            fail(f"--set takes TOLERANCE=VALUE, not {p!r}")
    return out


@assembly_app.command("regenerate")
@guard
def assembly_regenerate(
        model_file: Path,
        output: Annotated[Path, typer.Option("--output", "-o", help="Directory for the changed "
                                             "parts (STEP and STL) and report.json.")],
        values: Annotated[list[str] | None, typer.Option(
            "--set", help="Actual value of a tolerance, ID=VALUE; repeat for more.")] = None,
        sample: Annotated[int | None, typer.Option(
            min=1, help="Take this variant of generate-variants instead of single values.")] = None,
        seed: int = 0,
        magnify: Annotated[float, typer.Option(
            min=1e-6, help="Draw deviations this many times larger (display only).")] = 1.0
) -> None:
    """Change the solids of a STEP import to one variant's dimensions and measure the result.

    Exit code 1 when a feature could not be changed.
    """
    from motionproof.cad import as_made as level_b

    model = _model(model_file)
    actual: dict[str, float] = {}
    if sample is not None:
        actual = services.generate_variants(model, "monte_carlo", sample, seed)["variants"][
            sample - 1]["values"]
    actual |= _assignments(values or [])
    unknown = sorted(set(actual) - {t.id for t in model.spec.tolerances})
    if unknown:
        fail(f"the model has no tolerance {unknown[0]!r}")
    made = level_b.regenerate(model, actual, magnify)
    files = level_b.export_parts(made, output)
    (output / "report.json").write_text(json.dumps(made.report, indent=1), encoding="utf-8")

    def cell(row: dict[str, Any], key: str, scale: float, digits: int) -> str:
        m = row["measured"]
        if m is None:
            return "[red]not changed[/red]"
        v = m[key]
        return ", ".join(f"{scale * x:.{digits}f}" for x in v) if isinstance(v, list) \
            else f"{scale * v:.{digits}f}"

    table = Table("feature", "part", "drawn ø mm", "made ø mm", "axis moved µm (x, y)",
                  "axis tilted mrad (x, y)")
    for r in made.report["features"]:
        table.add_row(r["feature"], r["component"], f"{r['nominal_diameter_mm']:.4f}",
                      cell(r, "diameter_mm", 1.0, 4), cell(r, "offset_mm", 1e3, 1),
                      cell(r, "tilt_rad", 1e3, 3))
    console.print(table)
    for f in made.report["fits"]:
        gap = f.get("gap_mm")
        console.print(f"fit {f['fit']}: clearance {f['clearance_mm'] * 1e3:+.1f} µm"
                      + ("" if gap is None else f", smallest gap {gap * 1e3:+.1f} µm"
                         + (" [red](touches)[/red]" if gap < 0 else "")))
    for r in made.report["features"]:
        if r["reason"]:
            console.print(f"[yellow]{r['feature']} is still nominal:[/yellow] {r['reason']}")
    console.print(f"{len(made.solids)} changed parts, {len(files)} files in {output}")
    raise typer.Exit(1 if made.report["not_applied"] else 0)


@experiment_app.command("run")
@guard
def experiment_run(experiment_file: Path, home: HomeOpt = None,
                   workers: Annotated[int | None, typer.Option(
                       help="worker processes (default: MOTIONPROOF_WORKERS, else half the "
                            "cores, at most 4; small runs always use one)")] = None) -> None:
    """Run an experiment defined in YAML (keys: model, plus the experiment configuration)."""
    from motionproof.experiments.runner import Experiment, ExperimentConfig

    raw = yaml.safe_load(experiment_file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "model" not in raw:
        fail("the experiment file needs a 'model' key with the path of a model.yaml")
    model_path = (experiment_file.parent / raw.pop("model")).resolve()
    config = ExperimentConfig.model_validate(raw)
    model = _model(model_path)
    store = Store(home)
    pid = _default_project(store)
    mid = next((m["id"] for m in store.models(pid)
                if Path(m["directory"]) == model.directory), None)
    if mid is None:
        mid = store._next_id("MDL")
        store.register_model(mid, pid, model.spec.name, model.spec.source.kind,
                             model.spec.synthetic, model.directory)
    eid, directory = store.new_experiment_dir(pid)
    exp = Experiment.create(model, config, directory, eid)
    store.register_experiment(eid, pid, mid, config.name, directory)
    console.print(f"experiment [bold]{eid}[/bold]: {exp.total} scenarios "
                  f"({config.sampling.method}, seed {config.sampling.seed})")
    _run_and_record(store, eid, exp, workers)


def _run_and_record(store: Any, eid: str, exp: Any, workers: int | None) -> None:
    """Run (or finish) an experiment with a progress line, then store and print its result."""
    try:
        with console.status("running") as status:
            out = exp.run(workers=workers, progress=lambda p: status.update(
                f"{p['done']}/{p['total']}  passed {p['passed']}  failed {p['failed']}  "
                f"invalid {p['invalid']}"))
    except KeyboardInterrupt:
        store.update_experiment(eid, "interrupted")
        console.print(f"stopped after {len(exp.results())} of {exp.total} scenarios; continue with "
                      f"[bold]motionproof experiment resume {eid}[/bold]")
        raise typer.Exit(130) from None
    from motionproof.statistics.robustness import summarise

    summary = summarise(exp.manifest, exp.results())
    _record(store, eid, out["status"], summary)
    _print_summary(summary)
    console.print(f"stored in {exp.directory}  ({out['elapsed']:.1f} s)")
    raise typer.Exit(1 if summary["scenarios"]["failed"] else 0)


def _record(store: Store, eid: str, status: str, summary: dict[str, Any]) -> None:
    store.update_experiment(eid, status, {k: summary[k] for k in (
        "scenarios", "all_constraints", "failure_categories")})


@experiment_app.command("resume")
@guard
def experiment_resume(experiment: str, home: HomeOpt = None,
                      workers: Annotated[int | None, typer.Option(
                          min=1, help="Worker processes (default: half the CPU cores, at most 4)"
                          )] = None) -> None:
    """Continue an experiment that was stopped, from its last stored scenario."""
    from motionproof.experiments.runner import Experiment
    from motionproof.statistics.robustness import summarise

    store = Store(home)
    exp = Experiment.open(store.experiment(experiment)["directory"])
    done = len(exp.results())
    if done >= exp.total:
        console.print(f"{experiment} is complete: {done} scenarios")
        summary = summarise(exp.manifest, exp.results())
        _record(store, experiment, "completed", summary)  # the stop may have come before this
        _print_summary(summary)
        raise typer.Exit(1 if summary["scenarios"]["failed"] else 0)
    console.print(f"{experiment}: {done} of {exp.total} scenarios stored, "
                  f"{exp.total - done} to run")
    _run_and_record(store, experiment, exp, workers)


def _print_summary(summary: dict[str, Any]) -> None:
    sc = summary["scenarios"]
    console.print(f"completed {sc['completed']}/{sc['total']}: {sc['passed']} passed, "
                  f"{sc['failed']} failed, {sc['invalid']} invalid")
    table = Table("constraint", "requirement", "pass fraction", "interval", "min margin")
    for name, c in {**summary["constraints"], "ALL": summary["all_constraints"]}.items():
        iv = c.get("interval")
        frac = c.get("pass_fraction")
        table.add_row(
            name, f"{c['metric']} {c['op']} {metric_text(c['metric'], c['limit'])}"
            if "metric" in c else "all",
            "-" if frac is None else f"{100 * frac:.1f}%",
            f"{100 * iv[0]:.1f}-{100 * iv[1]:.1f}% ({c['interval_method']})" if iv
            else c.get("note", "-"),
            "-" if c.get("min_margin") is None else f"{c['min_margin']:+.3f}")
    console.print(table)
    for cat, n in summary["failure_categories"].items():
        console.print(f"failure category {cat}: {n} scenarios")


@experiment_app.command("list")
@guard
def experiment_list(home: HomeOpt = None) -> None:
    """The experiments of the workspace, newest first."""
    store = Store(home)
    projects = {p["id"]: p["name"] for p in store.projects()}
    table = Table("id", "name", "project", "assemblies", "pass", "status", "note")
    for e in store.experiments():
        s = e["summary"]
        share = s["all_constraints"]["pass_fraction"] if s else None
        table.add_row(e["id"], e["name"], projects.get(e["project_id"], ""),
                      str(s["scenarios"]["completed"]) if s else "-",
                      "-" if share is None else f"{100 * share:.1f}%", e["status"], e["note"])
    console.print(table)


@experiment_app.command("describe")
@guard
def experiment_describe(experiment: str,
                        name: Annotated[str | None, typer.Option(help="a new name")] = None,
                        note: Annotated[str | None, typer.Option(
                            help="what this experiment was for, or what it showed")] = None,
                        home: HomeOpt = None) -> None:
    """Rename an experiment or write a note on it. The stored manifest is not touched."""
    store = Store(home)
    if name is None and note is None:
        fail("give --name or --note")
    store.describe("experiments", experiment, name=name, note=note)
    row = store.experiment(experiment)
    console.print(f"[bold]{row['id']}[/bold] {row['name']}" + (f"\n{row['note']}" if row["note"]
                                                             else ""))


@experiment_app.command("delete")
@guard
def experiment_delete(experiment: str, yes: Annotated[bool, typer.Option(
        "--yes", help="do not ask")] = False, home: HomeOpt = None) -> None:
    """Delete an experiment with its results and analyses. This cannot be undone."""
    store = Store(home)
    row = store.experiment(experiment)
    if not yes and not typer.confirm(f"Delete {experiment}, {row['name']!r}, with all its results?"
                                     ):
        raise typer.Exit(1)
    store.delete_experiment(experiment)
    console.print(f"deleted {experiment}")


@experiment_app.command("extend")
@guard
def experiment_extend(experiment: str, samples: Annotated[int | None, typer.Argument(
        help="assemblies of the longer experiment, those already simulated included")] = None,
        within: Annotated[float | None, typer.Option(
            help="instead of SAMPLES: as many as the pass rate needs to be known to within this "
                 "many points to both sides")] = None,
        name: Annotated[str | None, typer.Option(help="name of the new experiment")] = None,
        workers: Annotated[int | None, typer.Option(min=1, help="worker processes")] = None,
        home: HomeOpt = None) -> None:
    """More assemblies for an experiment, as a new one that keeps those already simulated."""
    from motionproof.experiments.runner import longer_name
    from motionproof.statistics.batch import assemblies_for

    if (samples is None) == (within is None):
        fail("give either SAMPLES or --within")
    store = Store(home)
    row = store.experiment(experiment)
    exp = _experiment(home, experiment)
    if within is not None:
        valid = [r for r in exp.results() if r["valid"]]
        need = assemblies_for(sum(r["passed"] for r in valid), len(valid), within / 100)
        if need is None:
            fail("that would take more than a million assemblies")
        if need <= len(valid):
            console.print(f"{experiment} already is that precise: {len(valid)} assemblies, "
                          f"{need} would do")
            return
        # those that cannot be simulated do not count
        samples = math.ceil(need * len(exp.results()) / len(valid))
    assert samples is not None
    eid, directory = store.new_experiment_dir(row["project_id"])
    title = name or longer_name(row["name"], exp.total, samples)
    longer = exp.extend(samples, directory, eid, title)
    store.register_experiment(eid, row["project_id"], row["model_id"], title, directory)
    kept = len(longer.results())
    console.print(f"experiment [bold]{eid}[/bold]: {longer.total} scenarios, {kept} taken over "
                  f"from {experiment}, {longer.total - kept} to run")
    _run_and_record(store, eid, longer, workers)


@experiment_app.command("judge")
@guard
def experiment_judge(
        experiment: str,
        limit: Annotated[list[str] | None, typer.Option(
            help="NAME=VALUE: another limit for a requirement there is, in SI units")] = None,
        require: Annotated[list[str] | None, typer.Option(
            help="'METRIC<=VALUE' or 'METRIC>=VALUE': one more requirement")] = None,
        drop: Annotated[list[str] | None, typer.Option(help="NAME of one to leave out")] = None,
        name: Annotated[str | None, typer.Option(help="name of the new experiment")] = None,
        home: HomeOpt = None) -> None:
    """Hold the assemblies of an experiment against other requirements, without simulating."""
    from motionproof.experiments.runner import Constraint
    from motionproof.statistics.robustness import summarise

    store = Store(home)
    row = store.experiment(experiment)
    exp = _experiment(home, experiment)
    wanted = {c.name: c for c in exp.config.constraints}
    for text in limit or []:
        key, _, value = text.partition("=")
        if key not in wanted:
            fail(f"there is no requirement {key!r}; there are {sorted(wanted)}")
        wanted[key] = wanted[key].model_copy(update={"limit": float(value)})
    for key in drop or []:
        if wanted.pop(key, None) is None:
            fail(f"there is no requirement {key!r}; there are {sorted(wanted)}")
    for text in require or []:
        op = "<=" if "<=" in text else ">="
        metric, found, value = (p.strip() for p in text.partition(op))
        if not found:
            fail(f"--require {text!r}: use METRIC<=VALUE or METRIC>=VALUE")
        key, n = metric, 2
        while key in wanted:  # one more requirement, never another in its place
            key, n = f"{metric} {n}", n + 1
        wanted[key] = Constraint.model_validate(
            {"name": key, "metric": metric, "op": op, "limit": float(value)})
    eid, directory = store.new_experiment_dir(row["project_id"])
    title = name or f"{row['name']}, other requirements"
    new = exp.judged_by(list(wanted.values()), directory, eid, title)
    store.register_experiment(eid, row["project_id"], row["model_id"], title, directory)
    results = new.results()
    if results:
        services.record_summary(store, eid, new, "completed" if len(results) == new.total
                                else "interrupted")
    console.print(f"experiment [bold]{eid}[/bold]: the {len(results)} assemblies of {experiment}")
    _print_summary(summarise(new.manifest, results))


@experiment_app.command("tighter")
@guard
def experiment_tighter(
        experiment: str,
        scale: Annotated[list[str] | None, typer.Option(
            help="TOLERANCE=SHARE: close this zone to that share of its width, for example "
                 "output_friction=0.5; repeat for several")] = None,
        factor: Annotated[float, typer.Option(
            min=0.05, max=0.99, help="without --scale: close each zone alone to this share")] = 0.8,
        home: HomeOpt = None) -> None:
    """What closer tolerances would do, from the assemblies already simulated."""
    from motionproof.statistics import tighten

    exp = _experiment(home, experiment)
    if not scale:
        r = tighten.rank(exp, factor)
        console.print(f"{100 * r['without']:.1f} % pass; one zone closed to {factor:.0%}:")
        table = Table("tolerance", "points", "95% interval")
        for t in r["tolerances"][:15]:
            table.add_row(t["tolerance"], f"{100 * t['gain']:+.1f}",
                          f"{100 * t['interval'][0]:+.1f} .. {100 * t['interval'][1]:+.1f}")
        console.print(table)
        return
    scales = {}
    for text in scale:
        key, _, value = text.partition("=")
        scales[key] = float(value)
    out = tighten.tighter(exp, scales)
    if out["pass_fraction"] is None:
        fail("no simulated assembly lies in zones this close; simulate them", 1)
    lo, hi = out["interval"]
    console.print(f"{100 * out['pass_fraction']:.1f} % would pass ({100 * lo:.1f} .. "
                  f"{100 * hi:.1f}) instead of {100 * out['without']['pass_fraction']:.1f} %; as "
                  f"sure as {out['effective']:.0f} assemblies make it")
    for n in out["notes"]:
        console.print(f"[yellow]{n}[/yellow]")


@experiment_app.command("batch")
@guard
def experiment_batch(experiment: str, size: Annotated[int, typer.Argument(
        help="machines that are to be built")] = 20,
        good: Annotated[int | None, typer.Option(
            help="also say how many to build for this many good ones")] = None,
        home: HomeOpt = None) -> None:
    """How many machines of a batch will miss a requirement, as far as the simulation knows."""
    from motionproof.statistics.batch import of_experiment

    exp = _experiment(home, experiment)
    r = of_experiment(exp.manifest, exp.results(), size, good)
    lo, hi = r["failures"]
    console.print(f"of {size} machines {lo} to {hi} will miss a requirement "
                  f"({r['confidence']:.0%}; {r['expected_failures']:.1f} expected)")
    console.print(f"all {size} are good with a probability of {100 * r['all_good']:.1f}%")
    if good is not None:
        console.print(f"for {good} good ones build " + (
            f"{r['to_build']} ({r['confidence']:.0%} sure)" if r["to_build"] else
            "more than 10000"))
    console.print(f"from {r['passed']} of {r['of']} simulated assemblies that pass; "
                  f"{r['method']}")


@experiment_app.command("promise")
@guard
def experiment_promise(experiment: str, share: Annotated[float, typer.Option(
        help="percent of all machines the promise must hold for")] = 95.0,
        home: HomeOpt = None) -> None:
    """What could go on a data sheet: the value that a share of all machines will keep."""
    from motionproof.statistics.promise import of_experiment

    exp = _experiment(home, experiment)
    r = of_experiment(exp.manifest, exp.results(), share / 100)
    table = Table("metric", "could be promised", "required", "")
    for p in r["promises"]:
        table.add_row(p["metric"], "nothing" if p["promise"] is None else
                      f"{p['op']} {metric_text(p['metric'], p['promise'])}",
                      f"{p['op']} {metric_text(p['metric'], p['limit'])}",
                      "[green]keeps it[/green]" if p["holds"] else "[red]does not[/red]")
    console.print(table)
    if r["assemblies"] < r["needed"]:
        console.print(f"[yellow]this takes {r['needed']} assemblies; there are "
                      f"{r['assemblies']}[/yellow]")
    console.print(f"[dim]holds for {share:g} % of all machines, 95 % sure; {r['method']}[/dim]")


@experiment_app.command("inspect")
@guard
def experiment_inspect(experiment: str, home: HomeOpt = None) -> None:
    """Show an experiment's configuration and robustness summary."""
    from motionproof.statistics.robustness import summarise

    exp = _experiment(home, experiment)
    m = exp.manifest
    console.print(f"[bold]{m['id']}[/bold] {m['name']}  created {m['created']}")
    console.print(f"model {m['model']['name']}  fingerprint {m['model']['fingerprint']}  "
                  f"fidelity {m['model']['fidelity']}")
    console.print(f"sampling {m['config']['sampling']}  scenarios {exp.total}")
    if exp.results():
        _print_summary(summarise(m, exp.results()))


@experiment_app.command("replay")
@guard
def experiment_replay(experiment: str,
                      scenario: Annotated[str | None, typer.Argument()] = None,
                      home: HomeOpt = None) -> None:
    """Replay one scenario (or, without SCENARIO, every stored scenario) and compare."""
    exp = _experiment(home, experiment)
    ids = [scenario] if scenario else [r["id"] for r in exp.results()]
    model = exp.model()
    bad = []
    for sid in ids:
        if not exp.replay(sid, model)["reproduced"]:
            bad.append(sid)
    if bad:
        console.print(f"[red]NOT reproduced:[/red] {bad[:20]}")
        raise typer.Exit(1)
    console.print(f"[green]reproduced[/green] {len(ids)} scenario(s) exactly")


@experiment_app.command("analyse")
@guard
def experiment_analyse(experiment: str, metric: str, home: HomeOpt = None) -> None:
    """Sensitivity of METRIC to the manufacturing and operating variables."""
    from motionproof.sensitivity.analysis import analyse

    exp = _experiment(home, experiment)
    x, metrics, _ = exp.metric_matrix()
    a = analyse(exp.names, x, metrics, metric)
    console.print(f"{a['rank_correlation']['method']} - {a['rank_correlation']['caveat']}")
    table = Table("parameter", "rho", "95% interval", "direction")
    for r in a["rank_correlation"]["rows"][:15]:
        table.add_row(r["parameter"], f"{r['rho']:+.2f}",
                      f"{r['interval'][0]:+.2f} .. {r['interval'][1]:+.2f}", r["direction"])
    console.print(table)
    if a["symmetric"]["rows"]:
        console.print("[yellow]understated above[/yellow], because they matter by the size of "
                      "their deviation, whichever its sign: " + ", ".join(
                          f"{r['parameter']} (rho {r['rho_size']:+.2f} with the distance from "
                          "its median)" for r in a["symmetric"]["rows"][:8]))
    r2 = a["regression"].get("r_squared")
    if r2 is not None:
        console.print(f"linear regression R² = {r2:.2f}")


@experiment_app.command("budget")
@guard
def experiment_budget(experiment: str, samples: Annotated[int, typer.Option(
        min=5, help="assemblies to simulate again without each mechanism")] = 60,
        home: HomeOpt = None) -> None:
    """How many assemblies of a finished experiment would pass without each mechanism."""
    from motionproof.sensitivity.mechanisms import over_population

    exp = _experiment(home, experiment)
    with console.status("error budget") as status:
        out = over_population(exp, samples, lambda p: status.update(
            f"{p['done']} of {p['total']} runs"))
    (exp.directory / "budget.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    console.print(f"{out['passed']} of {out['scenarios']} assemblies pass as they are")
    table = Table("without", "pass", "95% interval", "now pass", "now fail", "sign test p",
                  "what helps")
    for m in sorted(out["mechanisms"], key=lambda m: -(m["pass_fraction"] or 0.0)):
        table.add_row(m["title"], f"{100 * (m['pass_fraction'] or 0.0):.1f} %",
                      "-" if m["interval"] is None else
                      f"{100 * m['interval'][0]:.1f} .. {100 * m['interval'][1]:.1f}",
                      str(m["fixed"]), str(m["broken"]), f"{m['p_value']:.2g}", m["cure"])
    console.print(table)
    console.print(f"[dim]{out['note']}[/dim]")


@experiment_app.command("gates")
@guard
def experiment_gates(
        experiment: str,
        gate: Annotated[list[str] | None, typer.Option(
            help="band of parts that are accepted, as TOLERANCE:LOW:HIGH in the unit of the "
                 "tolerance; leave a side empty for no limit there; add :U for a gauge with the "
                 "expanded uncertainty U (k = 2); repeat for several")] = None,
        match: Annotated[list[str] | None, typer.Option(
            help="sort the parts by two dimensions into classes and mate class by class, as "
                 "A,B:CLASSES; A,-B:CLASSES mates large with small; repeat for several")] = None,
        pairs: Annotated[int, typer.Option(
            min=0, max=10, help="suggest pairs of dimensions to match in this many classes")] = 0,
        accept: Annotated[float, typer.Option(
            min=0.05, max=0.99, help="share of the parts a suggested gate must let through")] = 0.8,
        check: Annotated[int, typer.Option(
            min=0, help="fresh assemblies to simulate behind the gates")] = 0,
        seed: int = 0, home: HomeOpt = None) -> None:
    """Pass rate when parts are sorted by a dimension, from the assemblies already simulated.

    Without ``--gate`` it suggests the dimensions where sorting helps most. ``--check 200``
    simulates 200 new assemblies built only from accepted parts.
    """
    from motionproof.statistics.population import (
        Gate,
        Match,
        behind_gates,
        suggest,
        suggest_matches,
        verify,
    )

    exp = _experiment(home, experiment)

    def band(low: float | None, high: float | None) -> str:
        return f"{'' if low is None else f'{low:.6g}'} .. {'' if high is None else f'{high:.6g}'}"

    def percent(interval: list[float]) -> str:
        return f"{100 * interval[0]:.1f} .. {100 * interval[1]:.1f}"

    if pairs:
        got = suggest_matches(exp, max(2, pairs))
        console.print(f"unsorted parts: {100 * got['without']:.1f} % pass")
        table = Table("match", "with", "order", "then pass", "95% interval")
        for m in got["matches"]:
            table.add_row(*m["tolerances"], "opposed" if m["opposed"] else "alike",
                          f"{100 * m['pass_fraction']:.1f} %", percent(m["interval"]))
        console.print(table)
        console.print(f"[dim]best of {got['tried']} pairs; {got['method']}[/dim]")
        return
    if not gate and not match:
        found = suggest(exp, accept)
        console.print(f"without a gate {100 * found['without']:.1f} % pass")
        table = Table("sort by", "accept", "unit", "parts used", "then pass", "95% interval")
        for g in found["gates"]:
            table.add_row(g["tolerance"], band(g["low"], g["high"]), g["unit"],
                          f"{100 * g['accepted']:.0f} %", f"{100 * g['pass_fraction']:.1f} %",
                          percent(g["interval"]))
        console.print(table)
        console.print("[dim]each band was chosen on one half of the assemblies and judged on the "
                      "other[/dim]")
        return
    gates, matches = [], []
    for text in gate or []:
        name, low, high, error, *more = [*text.split(":"), "", "", ""]
        try:
            if any(more):
                raise ValueError("too many parts")
            gates.append(Gate(tolerance=name, low=float(low) if low else None,
                              high=float(high) if high else None,
                              uncertainty=float(error) if error else 0.0))
        except ValueError as exc:
            raise typer.BadParameter(f"--gate {text!r}: use TOLERANCE:LOW:HIGH ({exc})") from exc
    for text in match or []:
        both, _, count = text.partition(":")
        first, _, second = both.partition(",")
        try:
            matches.append(Match(tolerances=(first, second.removeprefix("-")),
                                 opposed=second.startswith("-"), classes=int(count or 3)))
        except ValueError as exc:
            raise typer.BadParameter(f"--match {text!r}: use A,B:CLASSES ({exc})") from exc
    out = behind_gates(exp, gates, matches)
    for g in out["gates"]:
        console.print(f"{g['tolerance']} {band(g['low'], g['high'])} lets "
                      f"{100 * g['accepted']:.0f} % of the parts through")
        if g["uncertainty"]:
            console.print(f"  the gauge accepts {100 * g['wrongly_accepted']:.1f} % of all parts "
                          f"although they lie outside, and refuses "
                          f"{100 * g['wrongly_refused']:.1f} % that lie inside")
    for m in out["matches"]:
        console.print(f"{m['tolerances'][0]} mated with {m['tolerances'][1]} in {m['classes']} "
                      f"classes, {'large with small' if m['opposed'] else 'large with large'}")
    if out["pass_fraction"] is None:
        console.print("[yellow]no simulated assembly lies inside these bands[/yellow]")
    else:
        console.print(f"pass rate {100 * out['pass_fraction']:.1f} % ({percent(out['interval'])}) "
                      f"from {out['scenarios']} assemblies inside; without gates "
                      f"{100 * out['without']['pass_fraction']:.1f} %")
    for n in out["notes"]:
        console.print(f"[yellow]{n}[/yellow]")
    if check:
        with console.status("fresh assemblies") as status:
            new = verify(exp, gates, check, seed, matches, progress=lambda p: status.update(
                f"{p['done']} of {p['total']} assemblies"))
        (exp.directory / "gates.json").write_text(json.dumps(new, indent=1), encoding="utf-8")
        console.print(f"checked with {new['scenarios']} fresh assemblies: "
                      f"{100 * new['pass_fraction']:.1f} % ({percent(new['interval'])})")


@experiment_app.command("compare")
@guard
def experiment_compare(experiment: str, scenario_a: str, scenario_b: str,
                       home: HomeOpt = None) -> None:
    """Compare the inputs and metrics of two stored scenarios."""
    from motionproof.tolerances.sampling import VariableSpace

    exp = _experiment(home, experiment)
    res = {r["id"]: r for r in exp.results()}
    for s in (scenario_a, scenario_b):
        if s not in res:
            fail(f"scenario {s!r} not found")
    a, b = res[scenario_a], res[scenario_b]
    units = {v.name.removeprefix("op."): v.unit
             for v in VariableSpace.from_model(exp.model().spec, exp.config.operating).variables}
    table = Table("quantity", scenario_a, scenario_b, "difference", "unit")
    for section in ("values", "operating", "metrics"):
        for k in sorted(set(a[section]) | set(b[section])):
            va, vb = a[section].get(k), b[section].get(k)
            if va is None or vb is None or va == vb:
                continue
            factor, unit = metric_unit(k) if section == "metrics" else (
                1.0, units.get(k, ""))
            table.add_row(f"{section[:-1]}:{k}", f"{va * factor:.6g}", f"{vb * factor:.6g}",
                          f"{(vb - va) * factor:+.3g}", unit)
    console.print(table)
    console.print(f"{scenario_a}: {'passed' if a['passed'] else 'FAILED'}   "
                  f"{scenario_b}: {'passed' if b['passed'] else 'FAILED'}")


@experiment_app.command("versus")
@guard
def experiment_versus(before: str, after: str, home: HomeOpt = None) -> None:
    """Two experiments side by side: did the change help, and what was changed?

    Both are judged by the requirements of the second. With the same seed and the same dimensions
    the assemblies are the same, and those that changed sides are counted."""
    from motionproof.core.display import metric_label, metric_value, plain_name, sentence
    from motionproof.statistics.versus import compare

    out = compare(_experiment(home, before), _experiment(home, after))

    def share(p: float | None) -> str:
        return "-" if p is None else f"{100 * p:.1f} %"

    def points(part: dict[str, Any]) -> str:
        if part["difference"] is None:
            return "-"
        text = f"{100 * part['difference']:+.1f}"
        if part["interval"]:
            text += f" ({100 * part['interval'][0]:+.1f} to {100 * part['interval'][1]:+.1f})"
        return text

    table = Table("requirement", before, after, "points, 95 % interval",
                  *(["now pass", "now fail"] if out["paired"] else []))
    parts = [("all of them", out["all"])] + [
        (f"{plain_name(c['name'])}: {metric_label(c['metric'])} {c['op']} "
         f"{metric_value(c['metric'], c['limit'])}", c) for c in out["requirements"]]
    for name, part in parts:
        table.add_row(name, share(part["before"]["pass_fraction"]),
                      share(part["after"]["pass_fraction"]), points(part),
                      *([str(part["now_pass"]), str(part["now_fail"])] if out["paired"] else []))
    console.print(table)
    if out["paired"]:
        console.print(f"{out['pairs']} assemblies are the same in both; the change may be chance "
                      f"with p = {out['all']['p_value']:.2g}")
    for n in out["notes"]:
        console.print(f"[yellow]{n}[/yellow]")
    def size(t: dict[str, Any] | None) -> str:
        if t is None:
            return "none"
        spread = ", ".join(f"{k} {v:g}" if isinstance(v, float | int) else str(v)
                           for k, v in t["distribution"].items() if not isinstance(v, list))
        return f"{t['nominal']:g} {t['lower']:+g} {t['upper']:+g} {t['unit']} ({spread})"

    if out["changes"]:
        what = Table("what was changed", before, after)
        for c in out["changes"]:
            if c["kind"] == "tolerance":
                what.add_row(sentence(plain_name(c["name"])), size(c["before"]), size(c["after"]))
                continue
            name = " ".join(x for x in (c["kind"], plain_name(c["name"]),
                                        c["field"].replace(".", " ").replace("_", " ")) if x)
            what.add_row(sentence(name), str(c["before"]), str(c["after"]))
        console.print(what)
    else:
        console.print("nothing was changed but the draws")


@experiment_app.command("export")
@guard
def experiment_export(experiment: str, scenario: str, output: Path,
                      home: HomeOpt = None) -> None:
    """Export one scenario (inputs, results, trace) as a self-contained JSON file."""
    exp = _experiment(home, experiment)
    rep = exp.replay(scenario)
    payload = {"experiment": exp.manifest["id"], "model": {
        k: v for k, v in exp.manifest["model"].items() if k != "directory"},
        "config": exp.manifest["config"], "versions": exp.manifest["versions"],
        "scenario": rep["replayed"] | {"id": scenario}, "reproduced": rep["reproduced"]}
    output.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    console.print(f"scenario {scenario} written to {output}")


@app.command()
@guard
def optimise(experiment: str, metric: str, direction: str = "maximise",
             algorithm: str = "differential_evolution", budget: int = 300, seed: int = 0,
             minimise: Annotated[bool, typer.Option(help="Also minimise the failure.")] = False,
             home: HomeOpt = None) -> None:
    """Worst-case search: find the configuration with the worst METRIC."""
    from motionproof.optimisation import worst_case

    exp = _experiment(home, experiment)
    model = exp.model()
    with console.status("searching") as status:
        res = worst_case.search(model, exp.config, metric, direction, algorithm,  # type: ignore[arg-type]
                                budget, seed, progress=lambda p: status.update(
                                    f"{p['done']} evaluations, best {p['best']}"))
    worst_case.save(res, exp.directory / "worst_case.json")
    console.print(f"{res['algorithm']}: {res['evaluations']} evaluations")
    console.print(f"{metric}: nominal {metric_text(metric, res['nominal_value'])} -> worst found "
                  f"{metric_text(metric, res['confirmed_value'])} (confirmed by fresh simulation: "
                  f"{res['confirmation_matches']})")
    console.print(f"violates a constraint: [bold]{res['is_failure']}[/bold]")
    console.print(res["note"])
    if minimise and res["is_failure"]:
        mini = worst_case.minimise_failure(model, exp.config, res["configuration"])
        worst_case.save(mini, exp.directory / "minimise.json")
        console.print(f"minimised: {len(mini['essential_parameters'])} parameters are enough "
                      f"to keep the failure: {sorted(mini['essential_parameters'])}")
    raise typer.Exit(1 if res["is_failure"] else 0)


@app.command()
@guard
def procure(options_file: Path,
            batch: Annotated[list[str] | None, typer.Option(
                help="'SLOT/OPTION=batch.csv': use this measured batch for that option "
                     "(path relative to the options file). Repeatable.")] = None,
            samples: Annotated[int | None, typer.Option(help="Scenarios per option "
                                                        "(default: the file's).")] = None,
            budget: Annotated[float | None, typer.Option(help="Maximum cost per assembly "
                                                         "(default: the file's).")] = None,
            out: Annotated[Path | None, typer.Option(help="Write the full record (JSON).")] = None,
            workers: Annotated[int | None, typer.Option(help="Worker processes.")] = None,
            ) -> None:
    """Parts choice: the cheapest combination of catalogue options that meets a motion target
    in simulation, or a plain statement that none does."""
    import json
    import tempfile

    from rich.table import Table

    from motionproof.experiments.runner import ExperimentConfig, default_workers
    from motionproof.optimisation import procurement
    from motionproof.reference.nema17_arm import write_reference_project
    from motionproof.services import DEMO_EXPERIMENT

    raw = yaml.safe_load(options_file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        fail("the options file must be a mapping")
    base = options_file.parent.resolve()
    model_path = raw.pop("model", None)
    exp_raw = raw.pop("experiment", None) or DEMO_EXPERIMENT
    cfg = procurement.ProcurementConfig.model_validate(raw)
    if samples is not None:
        cfg = cfg.model_copy(update={"samples": samples})
    if budget is not None:
        cfg = cfg.model_copy(update={"budget": budget})
    for b in batch or []:
        key, _, path = b.partition("=")
        slot, _, name = key.partition("/")
        opt = next((o for o in cfg.slots.get(slot, []) if o.name == name), None)
        if opt is None or not path:
            fail(f"--batch {b!r}: expected SLOT/OPTION=file with an option of the file")
        else:
            opt.measurements = path
    experiment = ExperimentConfig.model_validate(
        exp_raw | {"name": cfg.name, "sampling": {"method": "monte_carlo",
                                                  "samples": cfg.samples, "seed": cfg.seed}})
    with tempfile.TemporaryDirectory() as tmp:
        model = _model((base / model_path).resolve() if model_path
                       else write_reference_project(tmp))
        n = sum(1 for _ in procurement.combinations(cfg))
        done = [0]

        def step(s: str) -> None:
            done[0] += 1
            st.update(f"{done[0]} of {n} combinations simulated (last: {s})")
        with console.status(f"simulating {n} combinations x {cfg.samples} scenarios") as st:
            rec = procurement.run(cfg, model, experiment, base,
                                  workers=workers or default_workers(), progress=step)
    t = cfg.target
    label = " (SYNTHETIC)" if cfg.costs_are_synthetic else ""
    console.print(f"[bold]{cfg.name}[/bold]\ntarget: {t.constraint} passes in at least "
                  f"{t.min_pass:.0%} of assemblies, judged on the lower end of a "
                  f"{t.confidence:.0%} interval; {cfg.samples} seeded scenarios per option "
                  f"(seed {cfg.seed}); budget {cfg.budget if cfg.budget is not None else 'none'}"
                  f" {cfg.currency}{label}")
    table = Table()
    for c in [*cfg.slots, f"cost{label}", "pass rate", "interval", "verdict"]:
        table.add_column(c)
    colour = {"QUALIFIES": "green", "FAILS": "red", "UNDECIDED": "yellow",
              "OVER BUDGET": "dim"}
    for r in sorted(rec["options"], key=lambda r: r["cost"]):
        v = r["verdict"]
        table.add_row(*r["parts"].values(), f"{r['cost']:g}",
                      f"{r['pass_rate']:.1%}" if "pass_rate" in r else "-",
                      f"{r['interval'][0]:.1%} to {r['interval'][1]:.1%}" if "interval" in r
                      else "-", f"[{colour[v]}]{v}[/]")
    console.print(table)
    for slot, e in rec["slot_effects"].items():
        if not e["compared_over"]:
            console.print(f"{slot}: options not comparable (no shared partner parts in "
                          "budget)")
            continue
        parts = ", ".join(f"{k} {v:.1%}" for k, v in e["mean_pass_rate"].items())
        console.print(f"{slot}: mean pass rate by option, same partner parts "
                      f"({e['compared_over']}): {parts}")
    console.print(f"[bold]{rec['decision']}[/bold]")
    console.print("Simulation results, not hardware tests.")
    if out:
        out.write_text(json.dumps(rec, indent=1), encoding="utf-8")
        console.print(f"record: {out}")
    raise typer.Exit(0 if rec["recommended"] else 1)


@calibration_app.command("fit")
@guard
def calibration_fit(measurements: Path, config_file: Annotated[Path, typer.Option(
        "--config", "-c", help="YAML with: model, plus the calibration configuration.")],
        holdout: Annotated[Path | None, typer.Option(help="Separate holdout CSV.")] = None,
        output: Annotated[Path | None, typer.Option("--output", "-o")] = None) -> None:
    """Fit model parameters to a measurement CSV and assess them on holdout data."""
    from motionproof.calibration.fit import CalibrationConfig, calibrate, read_csv

    raw = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    model = _model((config_file.parent / raw.pop("model")).resolve())
    cfg = CalibrationConfig.model_validate(raw)
    res = calibrate(model, cfg, read_csv(measurements, cfg),
                    read_csv(holdout, cfg) if holdout else None)
    table = Table("parameter", "estimate", "std error", "bounds")
    for p in res["parameters"]:
        se = "-" if p["std_error"] is None else f"{p['std_error']:.3g}"
        table.add_row(f"{p['joint']}.{p['name']}", f"{p['estimate']:.6g}", se,
                      f"{p['lower']:g} .. {p['upper']:g}")
    console.print(table)
    for sig, e in res["calibration"]["errors"].items():
        h = res["holdout"]["errors"][sig]
        console.print(f"{sig}: calibration RMSE {e['rmse']:.4g}, holdout RMSE {h['rmse']:.4g} "
                      f"({res['holdout']['split']})")
    for w in res["warnings"]:
        console.print(f"[yellow]warning:[/yellow] {w}")
    if output:
        output.write_text(json.dumps(res, indent=1), encoding="utf-8")
    raise typer.Exit(0 if res["assessment"] == "holdout_consistent" else 1)


@app.command()
@guard
def report(experiment: str, output: Annotated[Path | None, typer.Option(
        "--output", "-o", help="Directory for report files.")] = None,
        home: HomeOpt = None) -> None:
    """Write the engineering report (JSON, Markdown, CSV, PDF) for an experiment."""
    from motionproof.reporting.report import write_all

    files = write_all(_experiment(home, experiment), output)
    for kind, path in files.items():
        console.print(f"{kind}: {path}")




@assembly_app.command("compare-poses")
@guard
def assembly_compare_poses(reference: Path, moved: Path,
                           output: Annotated[Path | None, typer.Option("--output", "-o")] = None
                           ) -> None:
    """Derive joints from two STEP exports of the same assembly in different poses."""
    from motionproof.cad.configurations import compare_configurations

    res = compare_configurations(reference, moved)
    if output:
        output.write_text(json.dumps(res, indent=1), encoding="utf-8")
    console.print(f"{res['solids']} solids: {len(res['fixed'])} fixed, "
                  f"{sum(len(j['components']) for j in res['joints'])} moved, "
                  f"{len(res['unmatched'])} unmatched")
    for j in res["joints"]:
        if j["type"] == "prismatic":
            console.print(f"[bold]prismatic[/bold] along {[round(v, 5) for v in j['axis']]}, "
                          f"travel {j['travel_mm']:.4f} mm")
        else:
            console.print(f"[bold]{j['type']}[/bold] axis {[round(v, 5) for v in j['axis']]} "
                          f"through {[round(v, 4) for v in j['point_mm']]} mm, "
                          f"angle {j['angle_deg']:.4f} deg")
        console.print(f"  moving parts: {', '.join(j['components'])}")
        console.print(f"  fit residual: {j['max_residual_mm']:.2e} mm")
    if res["unmatched"]:
        console.print(f"[yellow]unmatched:[/yellow] {', '.join(res['unmatched'])}")
    console.print(res["note"])


# =========================================================================== advanced commands

scan_app = typer.Typer(help="As-built inspection from point clouds.", no_args_is_help=True)
mfg_app = typer.Typer(help="Process-aware manufacturing variation.", no_args_is_help=True)
workspace_app = typer.Typer(help="Workspace reliability maps.", no_args_is_help=True)
degradation_app = typer.Typer(help="Lifetime degradation projections.", no_args_is_help=True)
hardware_app = typer.Typer(help="Hardware-in-the-loop tests.", no_args_is_help=True)
challenge_app = typer.Typer(help="The MotionProof Engineering Challenge.", no_args_is_help=True)
benchmark_app = typer.Typer(help="Reproducible benchmark suite.", no_args_is_help=True)
for _name, _sub in (("scan", scan_app), ("manufacturing", mfg_app),
                    ("workspace", workspace_app), ("degradation", degradation_app),
                    ("hardware", hardware_app), ("challenge", challenge_app),
                    ("benchmark", benchmark_app)):
    app.add_typer(_sub, name=_name)


def _yaml_with_model(path: Path) -> tuple[Any, dict[str, Any]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "model" not in raw:
        fail(f"{path.name} needs a 'model' key with the path of a model.yaml")
    return _model((path.parent / raw.pop("model")).resolve()), raw


def _dump(data: Any, output: Path | None) -> None:
    if output:
        output.write_text(json.dumps(data, indent=1, default=float), encoding="utf-8")
        console.print(f"written {output}")


@scan_app.command("inspect")
@guard
def scan_inspect(scan: Path, units: Annotated[str | None, typer.Option(
        help="Length unit of the scan (mm, cm, m, in). Never assumed.")] = None) -> None:
    """Read a point cloud and report size, units, noise and cleaning results."""
    from motionproof.scans import pointcloud as P

    c = P.read_point_cloud(scan, units=units)
    s = c.summary()
    console.print(f"{s['points']} points, units {s['units'] or '[yellow]NOT STATED[/yellow]'}, "
                  f"extents {[round(v, 4) for v in s['extents']]}")
    clean = P.remove_outliers(P.remove_duplicates(c))
    for h in clean.history:
        console.print(f"  {h}")
    console.print(f"local noise estimate {P.noise_estimate(clean):.4g} (scan units)")


@scan_app.command("compare")
@guard
def scan_compare(scan: Path, nominal: Path,
                 units: Annotated[str, typer.Option(help="Unit of the scan.")],
                 nominal_units: Annotated[str | None, typer.Option(
                     help="Unit of an STL/OBJ nominal (STEP is mm).")] = None,
                 lock: Annotated[str, typer.Option(help="Comma-separated locked DOF, e.g. "
                                                        "rz,tz")] = "",
                 accept_rms: Annotated[float | None, typer.Option()] = None,
                 limit: Annotated[float | None, typer.Option(help="Deviation limit, mm")] = None,
                 cylinder: Annotated[str | None, typer.Option(
                     help="Measure a cylinder: px,py,pz,dx,dy,dz,radius[,start,length] (mm)")]
                 = None,
                 output: Annotated[Path | None, typer.Option("--output", "-o")] = None) -> None:
    """Align a scan to nominal geometry and report deviations (and a cylinder diameter)."""
    import numpy as np

    from motionproof.scans import inspection as I
    from motionproof.scans import pointcloud as P
    from motionproof.scans import registration as R

    c = P.remove_outliers(P.remove_duplicates(P.read_point_cloud(scan, units=units)))
    pts = c.in_mm()
    nom = R.Nominal.from_file(nominal, nominal_units)
    locked = tuple(x for x in lock.split(",") if x)
    reg = R.icp(pts, nom, init=R.coarse_align(pts, nom), lock=locked,
                noise=P.noise_estimate(c) * length_factor(units) * 1000, accept_rms=accept_rms)
    console.print(f"registration: {reg.method}, RMS {reg.rms:.4g} mm, max {reg.max_residual:.4g}"
                  f" mm, {reg.inliers}/{reg.points} points, converged {reg.converged}")
    for d in reg.diagnostics:
        console.print(f"[yellow]  {d}[/yellow]")
    console.print("valid for inspection: " + ("[green]yes[/green]" if reg.valid_for_inspection
                                              else "[red]NO - do not use dimensions[/red]"))
    aligned = reg.apply(pts)
    dev = I.deviation(aligned, nom, limit)
    console.print(f"deviation mm: mean {dev['mean']:+.4g}, std {dev['std']:.4g}, RMS "
                  f"{dev['rms']:.4g}, min {dev['min']:+.4g}, max {dev['max']:+.4g}; coverage "
                  f"{dev['coverage']['fraction_of_nominal_surface']:.1%} of the nominal surface")
    out: dict[str, Any] = {"registration": reg.to_dict(), "deviation": {
        k: v for k, v in dev.items() if k not in ("heatmap", "missing")}}
    if cylinder:
        v = [float(x) for x in cylinder.split(",")]
        if len(v) not in (7, 9):
            fail("--cylinder needs 7 or 9 numbers")
        mask = I.select_near_cylinder(aligned, np.array(v[:3]), np.array(v[3:6]), v[6], 0.3,
                                      *(v[7:9] if len(v) == 9 else (None, None)))
        fit = I.fit_cylinder(aligned[mask], np.array(v[3:6]))
        console.print(f"cylinder: diameter {fit.diameter:.5f} mm (std error "
                      f"{fit.diameter_std_error:.2g}), {fit.points} points, "
                      f"{fit.arc_coverage_deg:.0f} deg covered")
        for w in fit.warnings:
            console.print(f"[yellow]  {w}[/yellow]")
        out["cylinder"] = fit.to_dict()
    _dump(out, output)
    raise typer.Exit(0 if reg.valid_for_inspection else 1)


@mfg_app.command("batch")
@guard
def manufacturing_batch(process_file: Path, output: Annotated[Path | None, typer.Option(
        "--output", "-o")] = None) -> None:
    """Generate a virtual production batch (YAML: process, plan)."""
    from motionproof.process.model import (
        BatchPlan,
        ProcessModel,
        batch_summary,
        generate_batch,
        variance_components,
    )

    raw = yaml.safe_load(process_file.read_text(encoding="utf-8"))
    pm, plan = ProcessModel.model_validate(raw["process"]), BatchPlan.model_validate(raw["plan"])
    b = generate_batch(pm, plan)
    table = Table("feature", "process", "mean", "std", "Cp", "Cpk", "out of spec")
    summ = batch_summary(pm, b)
    for k, s in summ.items():
        table.add_row(k, s["process"], f"{s['mean']:.5f}", f"{s['std']:.3g}",
                      "-" if s["cp"] is None else f"{s['cp']:.2f}",
                      "-" if s["cpk"] is None else f"{s['cpk']:.2f}",
                      f"{100 * s['out_of_spec_fraction']:.2f}%")
    console.print(f"{b['parts']} parts (virtual batch from the stated model, not production "
                  "data)")
    console.print(table)
    for f in pm.features:
        try:
            vc = variance_components(b["actual"][f.feature], b["batch"], b["setup"])
            console.print(f"{f.feature}: batch {vc['batch_std']:.3g}, setup "
                          f"{vc['setup_std']:.3g}, part {vc['part_std']:.3g}")
            for note in vc["notes"]:
                console.print(f"[yellow]  {note}[/yellow]")
        except ValueError as exc:
            console.print(f"{f.feature}: {exc}")
    _dump(summ, output)


@experiment_app.command("adaptive")
@guard
def experiment_adaptive(config_file: Path, initial: int = 30, budget: int = 150,
                        population: int = 5000, seed: int = 0,
                        output: Annotated[Path | None, typer.Option("--output", "-o")] = None
                        ) -> None:
    """Adaptive experiment: Gaussian-process active learning near the failure boundary."""
    import numpy as np

    from motionproof.adaptive.sampler import run_adaptive
    from motionproof.experiments.runner import ExperimentConfig, evaluate_scenario
    from motionproof.tolerances.sampling import VariableSpace

    model, raw = _yaml_with_model(config_file)
    cfg = ExperimentConfig.model_validate(raw)
    space = VariableSpace.from_model(model.spec, cfg.operating)

    def g(x: np.ndarray) -> float:
        res = evaluate_scenario(model, cfg, dict(zip(space.names, x.tolist(), strict=True)))
        if not res["valid"]:
            return -1.0
        m = min((c["margin"] for c in res["constraints"].values()), default=-1.0)
        return min(m, -1e-3) if any(f["severity"] == "assembly_violation"
                                    for f in res["failures"]) else m

    with console.status("adaptive sampling") as status:
        res = run_adaptive(g, lambda n, s: space.design("monte_carlo", n, s).values,
                           space.bounds(), initial, budget, population, seed,
                           progress=lambda p: status.update(
                               f"{p['done']} simulations, predicted failure fraction "
                               f"{p['predicted_failure_fraction']:.4f}"))
    s, sur = res["simulations"], res["surrogate"]
    console.print(f"true simulations {s['total']} ({s['initial']} initial, {s['adaptive']} "
                  f"adaptive), simulated failures {s['failures_simulated']}")
    console.print(f"surrogate PREDICTION over {sur['population']} population points: failure "
                  f"fraction {sur['predicted_failure_fraction']:.4g}, uncertain points "
                  f"{sur['uncertain_points']}, LOO Q2 {sur['leave_one_out_q2']:.2f}")
    console.print(f"stopped: {res['stopping_reason']}")
    for w in res["warnings"]:
        console.print(f"[yellow]{w}[/yellow]")
    _dump(res, output)


@workspace_app.command("analyse")
@guard
def workspace_analyse(config_file: Path, output: Annotated[Path | None, typer.Option(
        "--output", "-o")] = None) -> None:
    """Workspace map (YAML: model, grid, samples, seed, position_tolerance, payload_mass)."""
    from motionproof.tolerances.sampling import VariableSpace
    from motionproof.workspace.maps import reliability_map

    model, raw = _yaml_with_model(config_file)
    space = VariableSpace.from_model(model.spec)
    rows = [dict(zip(space.names, r.tolist(), strict=True)) for r in
            space.design("monte_carlo", int(raw.get("samples", 30)),
                         int(raw.get("seed", 0))).values]
    res = reliability_map(model, raw["grid"], rows, raw.get("position_tolerance"),
                          float(raw.get("payload_mass", 0.0)))
    table = Table("pose", "reachable", "RMS error mm", "max mm", "within tol", "near singular")
    for c in res["cells"]:
        table.add_row(", ".join(f"{k}={v:g}" for k, v in c["pose"].items()),
                      str(c["reachable"]),
                      f"{c['error_rms'] * 1e3:.3f}" if c["reachable"] else "-",
                      f"{c['error_max'] * 1e3:.3f}" if c["reachable"] else "-",
                      f"{c['within_tolerance']:.1%}" if "within_tolerance" in c else "-",
                      str(c.get("near_singular", "-")))
    console.print(f"{res['level']}, {res['variants']} variants; {res['collision']}")
    console.print(table)
    _dump(res, output)


@degradation_app.command("run")
@guard
def degradation_run(config_file: Path, output: Annotated[Path | None, typer.Option(
        "--output", "-o")] = None) -> None:
    """Lifetime projection (YAML: model, mechanisms, cycles, constraints, pose or task)."""
    from pydantic import TypeAdapter

    from motionproof.degradation.model import Mechanism, lifetime_experiment
    from motionproof.experiments.runner import Constraint
    from motionproof.simulation.tasks import Task

    model, raw = _yaml_with_model(config_file)
    res = lifetime_experiment(
        model, [Mechanism.model_validate(m) for m in raw["mechanisms"]], raw["cycles"],
        [Constraint.model_validate(c) for c in raw["constraints"]],
        task=TypeAdapter(Task).validate_python(raw["task"]) if raw.get("task") else None,
        pose=raw.get("pose"), payload_mass=float(raw.get("payload_mass", 0.0)))
    console.print(f"[bold]{res['label']}[/bold] ({res['level']})")
    for name, c in res["threshold_crossings"].items():
        console.print(f"{name}: " + (f"crossed at {c['cycles']:.0f} cycles ({c['note']})"
                                     if c["cycles"] is not None else c["note"]))
    _dump(res, output)


@hardware_app.command("devices")
@guard
def hardware_devices() -> None:
    """List available devices (the simulated device is always present)."""
    from motionproof.hardware.device import list_devices

    for d in list_devices():
        console.print(f"{d['id']:12} {d['kind']:10} "
                      f"{'available' if d['available'] else 'unavailable'}  {d['description']}")


@hardware_app.command("test")
@guard
def hardware_test(config_file: Path,
                  confirm: Annotated[bool, typer.Option(
                      "--confirm", help="Required: confirms the rig may move.")] = False,
                  device: Annotated[str, typer.Option(help="'simulated' or a serial port")]
                  = "simulated",
                  csv_out: Annotated[Path | None, typer.Option("--csv")] = None) -> None:
    """Run a test (YAML: model, test, limits, optional simulated_truth)."""
    from motionproof.hardware.device import (
        HardwareTest,
        SafetyLimits,
        SerialDevice,
        SimulatedDevice,
        compare_with_simulation,
        require_turning,
        run_test,
    )

    model, raw = _yaml_with_model(config_file)
    test, limits = HardwareTest.model_validate(raw["test"]), SafetyLimits.model_validate(
        raw["limits"])
    require_turning(model, test.joint)
    dev: Any = SimulatedDevice(model, raw.get("simulated_truth")) if device == "simulated" \
        else SerialDevice(device)
    s = run_test(dev, test, limits, confirm_actuation=confirm)
    console.print(f"[bold]{s.source}[/bold]: {s.status}"
                  + (f" - {s.abort_reason}" if s.abort_reason else ""))
    console.print(f"{len(s.samples)} samples, {s.lost_packets} lost, {s.malformed} malformed")
    if len(s.samples) >= 10:
        cmp_ = compare_with_simulation(s, model)
        for k, v in cmp_["signals"].items():
            console.print(f"{k}: RMSE {v['rmse']:.4g} rad, max {v['max_abs']:.4g} rad")
        if "measured_lost_motion" in cmp_:
            console.print(f"lost motion measured {cmp_['measured_lost_motion']:.4g} rad, "
                          f"predicted {cmp_['predicted_lost_motion']:.4g} rad")
    if csv_out:
        s.write_csv(csv_out)
    raise typer.Exit(0 if s.status == "completed" else 1)


@challenge_app.command("run")
@guard
def challenge_run(config_file: Path, output: Annotated[Path | None, typer.Option(
        "--output", "-o")] = None) -> None:
    """Find the cheapest tolerance specification meeting the requirements (YAML)."""
    from motionproof.challenge.engine import Challenge, ChallengeConfig, comparison

    model, raw = _yaml_with_model(config_file)
    cfg = ChallengeConfig.model_validate(raw)
    with console.status("searching") as status:
        res = Challenge(model, cfg).run(progress=lambda p: status.update(
            f"{p['done']} candidates, best feasible cost {p['best_cost']}"))
    console.print(res["objective"])
    console.print(f"{res['search']['candidates']} candidates, "
                  f"{res['search']['scenario_evaluations']} scenario evaluations "
                  f"({res['search']['fidelity']} search)")
    table = Table("candidate", "cost", "pass", "lower bound", "feasible")
    for c in sorted(res["candidates"], key=lambda c: c["cost"])[:15]:
        table.add_row(c["id"], f"{c['cost']:.4g}", f"{c['pass_fraction']:.1%}",
                      f"{c['lower_bound']:.3f}", "yes" if c["feasible"] else "no")
    console.print(table)
    console.print(f"cost axis: {res['cost_label']}")
    if res["chosen"]:
        cmp_ = comparison(res, model)
        v = cmp_["verified"]
        console.print(f"[green]chosen {res['chosen']}[/green], verified at Level 2 on fresh "
                      f"scenarios: pass {v['proposed']['pass_fraction']:.1%} (lower bound "
                      f"{v['proposed']['lower_bound']:.3f}) vs original "
                      f"{v['original']['pass_fraction']:.1%}")
        for t in cmp_["tolerances"]:
            console.print(f"  {t['tolerance']}: {[round(x, 6) for x in t['original_limits']]} -> "
                          f"{[round(x, 6) for x in t['proposed_limits']]} {t['unit']} "
                          f"(scale {t['scale']:.3f}, shift {t['shift']:+.4g})")
    for n in res["notes"]:
        console.print(f"[yellow]{n}[/yellow]")
    _dump(res, output)
    raise typer.Exit(0 if res["chosen"] else 1)


@benchmark_app.command("list")
def benchmark_list() -> None:
    """List the benchmarks."""
    from motionproof.benchmarks.suite import BENCHMARKS

    for k, (name, _) in BENCHMARKS.items():
        console.print(f"{k}  {name}")


@benchmark_app.command("run")
@guard
def benchmark_run(names: Annotated[list[str] | None, typer.Argument()] = None,
                  write: Annotated[Path | None, typer.Option(
                      help="Write the Markdown results file (e.g. BENCHMARK_RESULTS.md)")]
                  = None) -> None:
    """Run all benchmarks, or the named ones."""
    from motionproof.benchmarks.suite import run, write_markdown

    results = run(names or None)
    for r in results:
        colour = {"PASS": "green", "FAIL": "red", "ERROR": "red"}.get(r["status"], "yellow")
        n = len(r["checks"])
        console.print(f"[{colour}]{r['status']:8}[/] {r['id']} {r['title']} "
                      f"({sum(c['passed'] for c in r['checks'])}/{n}, {r['seconds']} s)")
        for c in r["checks"]:
            if not c["passed"]:
                console.print(f"         FAIL {c['quantity']}: expected {c['expected']}, "
                              f"actual {c['actual']}")
    if write:
        write_markdown(results, write)
        console.print(f"written {write}")
    raise typer.Exit(0 if all(r["status"] in ("PASS", "NOT RUN") for r in results) else 1)


@hardware_app.command("analyse")
@guard
def hardware_analyse(session_csv: Path, test_file: Annotated[Path, typer.Option(
        "--test", help="YAML with the 'test' block that was run")],
        motor_counts_per_rev: Annotated[float | None, typer.Option(
            help="Raw input counts per motor revolution (200 x microsteps)")] = None,
        nominal_ratio: Annotated[float | None, typer.Option()] = None,
        flank: Annotated[str, typer.Option(
            help="arrival (no net load) or load (one-sided load holds one flank)")] = "arrival",
        output: Annotated[Path | None, typer.Option("--output", "-o")] = None) -> None:
    """Model-independent analysis of a recorded session: lost motion, error, ratio."""
    if flank not in ("arrival", "load"):
        fail("--flank must be 'arrival' or 'load'")
    from motionproof.hardware.analysis import analyse, load_session_csv
    from motionproof.hardware.device import HardwareTest

    raw = yaml.safe_load(test_file.read_text(encoding="utf-8"))
    test = HardwareTest.model_validate(raw.get("test", raw))
    res = analyse(test, load_session_csv(session_csv), motor_counts_per_rev, nominal_ratio,
                  flank)  # type: ignore[arg-type]
    console.print(f"{res['samples']} samples at {res['sample_rate_hz']:.0f} Hz, output "
                  f"resolution {res.get('output_resolution_rad', float('nan')) * 1e3:.3f} mrad")
    table = Table("point", "command rad", "output rad", "error mrad", "std mrad")
    for p in res["settle_points"]:
        if "output" in p:
            table.add_row(p["label"], f"{p['command']:.5f}", f"{p['output']:.5f}",
                          f"{p['error'] * 1e3:+.3f}", f"{p['output_std'] * 1e3:.3f}")
    console.print(table)
    if "lost_motion" in res:
        console.print(f"lost motion {res['lost_motion'] * 1e3:.3f} mrad "
                      f"({res['lost_motion_note']})")
    for k, v in res.get("repeatability", {}).items():
        console.print(f"repeatability at {k}: range {v['range'] * 1e3:.3f} mrad over {v['n']}")
    if "measured_ratio" in res:
        console.print(f"measured ratio {res['measured_ratio']:.4f}"
                      + (f" ({100 * res['ratio_error']:+.2f} % vs nominal)"
                         if "ratio_error" in res else ""))
    if "ratio_note" in res:
        console.print(res["ratio_note"])
    _dump(res, output)


@hardware_app.command("predict")
@guard
def hardware_predict(config_file: Path, output: Annotated[Path, typer.Option(
        "--output", "-o", help="Prediction file; commit it before measuring")],
        samples: int = 64, seed: int = 0,
        margin: Annotated[float, typer.Option(
            help="rad added to each side of the interval, at least the encoder resolution"
            )] = 0.0) -> None:
    """Record the predicted lost motion of a rig test BEFORE measuring it."""
    from motionproof.hardware.device import HardwareTest
    from motionproof.hardware.prediction import PredictionError, predict

    if output.exists():
        fail(f"{output} exists; a prediction is written once and never replaced")
    model, raw = _yaml_with_model(config_file)
    try:
        res = predict(model, HardwareTest.model_validate(raw["test"]), samples, seed, margin)
    except PredictionError as exc:
        fail(str(exc))
    output.write_text(json.dumps(res, indent=1), encoding="utf-8")
    lo, hi = res["interval"]
    console.print(f"predicted lost motion {res['nominal'] * 1e3:.3f} mrad nominal, "
                  f"{lo * 1e3:.3f} to {hi * 1e3:.3f} mrad ({res['interval_rule']}); "
                  f"margin {margin * 1e3:.3f} mrad")
    console.print(f"written to {output}. Commit it to version control now, before measuring.")


@hardware_app.command("check")
@guard
def hardware_check(prediction_file: Path, analyses: list[Path],
                   output: Annotated[Path | None, typer.Option("--output", "-o")] = None
                   ) -> None:
    """Apply a recorded prediction to analyses from `hardware analyse -o`."""
    from motionproof.hardware.prediction import PredictionError, check

    try:
        res = check(json.loads(prediction_file.read_text(encoding="utf-8")),
                    [json.loads(p.read_text(encoding="utf-8")) for p in analyses])
    except PredictionError as exc:
        fail(str(exc))
    lo, hi = res["accepted_range"]
    for path, r in zip(analyses, res["runs"], strict=True):
        console.print(f"{path.name}: measured {r['measured'] * 1e3:.3f} mrad, "
                      f"{'inside' if r['inside'] else 'OUTSIDE'} {lo * 1e3:.3f} to "
                      f"{hi * 1e3:.3f} mrad")
    console.print(f"[bold]{res['status']}[/bold] (prediction of {res['prediction_created']}). "
                  + res["statement"])
    _dump(res, output)
    if res["status"] != "PASS":
        raise typer.Exit(1)


measure_app = typer.Typer(help="Measured component dimensions.", no_args_is_help=True)
app.add_typer(measure_app, name="measurements")


@measure_app.command("template")
@guard
def measurements_template(model_file: Path, parts: int = 5,
                          output: Annotated[Path, typer.Option("--output", "-o")] = Path(
                              "measurements.csv")) -> None:
    """Write an empty measurement sheet for the model's dimensional tolerances."""
    import csv as _csv

    spec = _model(model_file).spec
    tols = [t for t in spec.tolerances if t.category in ("dimensional", "geometric")
            and t.unit in ("mm", "m", "in", "um", "cm")]
    with output.open("w", newline="", encoding="utf-8") as f:
        f.write("# Fill 'value', 'unit', 'instrument' and 'resolution' for every part you "
                "measure. Leave rows you do not measure empty.\n")
        w = _csv.writer(f)
        w.writerow(["part_id", "tolerance", "value", "unit", "instrument", "resolution",
                    "date", "operator", "notes"])
        for p in range(1, parts + 1):
            for t in tols:
                w.writerow([f"P{p:02d}", t.id, "", t.unit, "", "", "", "",
                            f"{t.component}: {t.parameter}, limits {t.lower_limit:g} to "
                            f"{t.upper_limit:g}"])
    console.print(f"{len(tols)} tolerances x {parts} parts written to {output}")


@measure_app.command("summary")
@guard
def measurements_summary(model_file: Path, data: Path) -> None:
    """Statistics, capability and resolution checks of measured dimensions."""
    from motionproof.manufacturing import measurements as M

    spec = _model(model_file).spec
    s = M.summary(M.load(data, spec), spec)
    table = Table("tolerance", "parts", "mean", "std", "min", "max", "out of spec", "Cp", "Cpk")
    for k, v in s["tolerances"].items():
        table.add_row(k, str(v["n_parts"]), f"{v['mean']:.5f}",
                      "-" if "std" not in v else f"{v['std']:.4g}", f"{v['min']:.5f}",
                      f"{v['max']:.5f}", str(v["out_of_spec"]),
                      f"{v['cp']:.2f}" if "cp" in v else "-",
                      f"{v['cpk']:.2f}" if "cpk" in v else "-")
    console.print(f"{s['parts']} measured parts")
    console.print(table)
    for k, v in s["tolerances"].items():
        for w in v["warnings"]:
            console.print(f"[yellow]{k}: {w}[/yellow]")


@measure_app.command("apply")
@guard
def measurements_apply(model_file: Path, data: Path,
                       output: Annotated[Path, typer.Option("--output", "-o")],
                       mode: str = "normal") -> None:
    """Write a NEW model file whose measured tolerances use distributions from the data."""
    from motionproof.manufacturing import measurements as M

    if mode not in ("normal", "empirical"):
        fail("--mode must be normal or empirical")
    model = _model(model_file)
    if output.resolve().parent != model.directory.resolve():
        fail("write the new model file next to the original so its geometry paths resolve")
    if output.resolve() == (model.directory / "model.yaml").resolve() or \
            output.resolve() == model_file.resolve():
        fail("refusing to overwrite the original model; choose another file name")
    spec = M.apply(model.spec, M.load(data, model.spec), data.name, mode)  # type: ignore[arg-type]
    output.write_text(f"# Derived from {model_file.name} with measurements from {data.name}\n"
                      + yaml.safe_dump(spec.model_dump(mode="json", by_alias=True,
                                                       exclude_none=True), sort_keys=False),
                      encoding="utf-8")
    console.print(f"written {output}")


@measure_app.command("evaluate")
@guard
def measurements_evaluate(data: Path, experiment_file: Annotated[Path, typer.Option(
        "--experiment", help="experiment YAML (model, task, constraints)")]) -> None:
    """Simulate every physically measured part with the experiment's task and constraints."""
    from motionproof.experiments.runner import ExperimentConfig, evaluate_scenario
    from motionproof.manufacturing import measurements as M

    model, raw = _yaml_with_model(experiment_file)
    cfg = ExperimentConfig.model_validate(raw)
    parts = M.part_rows(M.load(data, model.spec), model.spec)
    payload = cfg.task.payload_mass
    table = Table("part", "measured", "result", *[c.name for c in cfg.constraints])
    failed = 0
    for pid, p in parts.items():
        res = evaluate_scenario(model, cfg, p["values"] | {"op.payload_mass": payload})
        failed += not res["passed"]
        table.add_row(pid, str(len(p["measured"])), "pass" if res["passed"] else "FAIL",
                      *[f"{res['constraints'][c.name]['value']:.5g}"
                        if c.name in res["constraints"] else "-" for c in cfg.constraints])
    console.print(table)
    unmeasured = sorted({u for p in parts.values() for u in p["unmeasured"]})
    if unmeasured:
        console.print(f"[yellow]{len(unmeasured)} tolerances were not measured and are held at "
                      f"their design value: {', '.join(unmeasured[:8])}"
                      f"{' ...' if len(unmeasured) > 8 else ''}[/yellow]")
    raise typer.Exit(1 if failed else 0)


# ---- external experimental validation -----------------------------------------------------

external_app = typer.Typer(help="External experimental validation on public datasets.",
                           no_args_is_help=True)
app.add_typer(external_app, name="external")
DataOpt = Annotated[Path, typer.Option("--data", help="Directory for imported external data "
                                       "and validation runs.")]
DEFAULT_DATA = Path(os.environ.get("MOTIONPROOF_EXTERNAL_DATA", "external_data"))


@external_app.command("list")
@guard
def external_list(data: DataOpt = DEFAULT_DATA) -> None:
    """List the supported external datasets and their import status."""
    from motionproof.external_validation.adapters import ADAPTERS
    from motionproof.external_validation.experiments.protocols import PROTOCOLS

    t = Table("Dataset", "System", "Licence", "Imported files", "Validations")
    for key, a in ADAPTERS.items():
        t.add_row(key, a.info.system, a.info.licence[:40], str(len(a.available(data))),
                  ", ".join(f"{p.benchmark} {pid}" for pid, p in PROTOCOLS.items()
                            if p.dataset == key))
    console.print(t)


@external_app.command("inspect")
@guard
def external_inspect(dataset: str, data: DataOpt = DEFAULT_DATA,
                     limit: int = typer.Option(3, help="Trials to inspect.")) -> None:
    """Show provenance and the measured signals of an imported dataset."""
    from motionproof.external_validation.adapters import ADAPTERS

    if dataset not in ADAPTERS:
        fail(f"unknown dataset {dataset!r}; choose from {sorted(ADAPTERS)}")
    a = ADAPTERS[dataset]
    i = a.info
    console.print(f"[bold]{i.title}[/bold]\n{i.url}\nversion {i.version}; licence {i.licence}\n"
                  f"citation: {i.citation}\nmeasured: {', '.join(i.measured)}\n"
                  f"not measured: {', '.join(i.not_measured)}")
    files = [f for f in a.available(data) if not f.endswith(".xlsx")]
    if not files:
        console.print("[yellow]not imported[/yellow]: run 'motionproof external import "
                      f"{dataset}'")
        return
    for rel in files[:limit]:
        s = a.load(data, rel).summary()
        t = Table(title=f"{s['trial']} {s['conditions']}")
        for c in ("Signal", "Unit", "Source field", "Conversion", "Samples", "Min", "Max"):
            t.add_column(c)
        for k, v in s["signals"].items():
            t.add_row(k, v["unit"], v["source_field"], v["conversion"], str(v["samples"]),
                      f"{v['min']:.4g}", f"{v['max']:.4g}")
        console.print(t)


@external_app.command("import")
@guard
def external_import(dataset: str, data: DataOpt = DEFAULT_DATA,
                    group: list[str] | None = typer.Option(None, help="Protocol subset(s).")
                    ) -> None:
    """Download and verify a dataset's protocol files (explicit network access)."""
    from motionproof.external_validation.adapters import ADAPTERS

    if dataset not in ADAPTERS:
        fail(f"unknown dataset {dataset!r}; choose from {sorted(ADAPTERS)}")
    console.print(f"downloading from {ADAPTERS[dataset].info.url}")
    r = ADAPTERS[dataset].import_(data, group or None,
                                  lambda i, n, f: console.print(f"  [{i}/{n}] {f}"))
    console.print(f"{len(r['files'])} files, manifest {r['manifest']}")


@external_app.command("validate")
@guard
def external_validate(protocol: str, data: DataOpt = DEFAULT_DATA) -> None:
    """Run a pre-registered validation protocol ('all' runs every one) and record it."""
    from motionproof.external_validation.experiments.runs import VALIDATIONS, run
    from motionproof.external_validation.reports.record import save

    for pid in (list(VALIDATIONS) if protocol == "all" else [protocol]):
        if pid not in VALIDATIONS:
            fail(f"unknown protocol {pid!r}; choose from {sorted(VALIDATIONS)} or 'all'")
        rec = save(data, run(pid, data))
        r = rec["result"]
        colour = {"PASS": "green", "FAIL": "red"}.get(r["status"], "yellow")
        line = f"{rec['id']}  {r['benchmark']} {pid}: [{colour}]{r['status']}[/{colour}]"
        if "rmse_ratio_model_to_baseline" in r:
            line += f"  RMSE ratio model/baseline {r['rmse_ratio_model_to_baseline']:.3f}"
        console.print(line + (f"  ({r['reason']})" if r.get("reason") else ""))
        if r.get("headline"):
            console.print(f"  {r['headline']}")
        for c in r.get("criteria", []):
            console.print(f"  {'met    ' if c['pass'] else 'NOT MET'} {c['criterion']}: "
                          f"{c['value']:.3f} (limit {c['limit']:g})", markup=False)


@external_app.command("report")
@guard
def external_report(run_id: str, data: DataOpt = DEFAULT_DATA) -> None:
    """Print the report of a recorded validation run."""
    from motionproof.external_validation.reports.record import runs_dir

    p = runs_dir(data) / run_id / "report.md"
    if not p.exists():
        fail(f"no run {run_id} in {runs_dir(data)}")
    console.print(p.read_text(encoding="utf-8"))
    console.print(f"[dim]{p}[/dim]")


@external_app.command("benchmark")
@guard
def external_benchmark(data: DataOpt = DEFAULT_DATA,
                       out: Path = typer.Option(Path("EXTERNAL_VALIDATION_RESULTS.md"),
                                                help="Results file.")) -> None:
    """Run every current external benchmark (X1 onwards) and write the results file."""
    from motionproof.external_validation.benchmark import run_all, write_results

    recs = run_all(data)
    for rec in recs:
        r = rec["result"]
        console.print(f"{r['benchmark']} {r['protocol']}: {r['status']} ({rec['id']})")
    console.print(f"written {write_results(recs, out, data)}")


@external_app.command("runs")
@guard
def external_runs(data: DataOpt = DEFAULT_DATA) -> None:
    """List recorded validation runs."""
    from motionproof.external_validation.reports.record import list_runs

    t = Table("Run", "Benchmark", "Protocol", "Status", "Created (UTC)")
    for r in list_runs(data):
        t.add_row(r["id"], r["benchmark"], r["protocol"], r["status"], r["created_utc"])
    console.print(t)


if __name__ == "__main__":
    app()
