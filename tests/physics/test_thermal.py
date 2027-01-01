"""The winding temperature over time against closed formulas and an independent integration."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from motionproof.core.schema import Motor
from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import PointToPoint, StaticHold
from motionproof.transmissions.thermal import COPPER, ThermalError, heating
from tests.conftest import SINGLE_XML, single_joint_dict

R, KT = 2.0, 0.1       # ohm, N*m/A
RTH, TAU = 5.0, 600.0  # K/W, s


def motor(**more: Any) -> Motor:
    return Motor.model_validate({
        "continuous_torque": 1.0, "peak_torque": 2.0, "max_speed": 300.0, "rotor_inertia": 1e-5,
        "torque_constant": KT, "winding_resistance": R, "thermal_resistance": RTH,
        "thermal_time_constant": TAU, "source": "test", "confidence": "assumed"} | more)


def constant(amps: float, seconds: float = 10.0) -> dict[str, list[float]]:
    return {"times": np.linspace(0, seconds, 11).tolist(), "current": [amps] * 11}


def test_a_constant_current_by_formula() -> None:
    """At 25 degC around, the rise settles at P Rth / (1 - a P Rth) and gets there with the time
    constant tau / (1 - a P Rth): hot copper heats more and takes longer to settle."""
    amps = 2.0
    p = R * amps**2                       # 8 W when cold
    shrink = 1 - COPPER * p * RTH         # 0.843
    end = p * RTH / shrink                # 47.5 K instead of 40
    out = heating(motor(), **constant(amps), hours=1.0)
    assert out["loss"] == pytest.approx(p) and out["cycle"] == pytest.approx(10.0)
    assert out["settled_peak"] == pytest.approx(25 + end, rel=1e-9)
    # each point is the end of the cycle that begins at t: with a constant current its hottest
    for t, warm in zip(out["curve"]["t"], out["curve"]["winding"], strict=True):
        assert warm == pytest.approx(25 + end * (1 - math.exp(-(t + 10) * shrink / TAU)), rel=1e-9)
    assert not out["two_bodies"] and out["within_limit"] is None


def test_copper_that_heats_itself_faster_than_it_cools() -> None:
    amps = math.sqrt(1.01 / (COPPER * RTH * R))
    out = heating(motor(max_winding_temperature=155), **constant(amps))
    assert out["runs_away"] and out["settled_peak"] is None and not out["within_limit"]
    assert out["time_to_limit"] < 3600 and out["pause_needed"] > 0
    assert not heating(motor(), **constant(0.98 * amps))["runs_away"]


def test_pauses_by_formula() -> None:
    """On for 60 s and off for 90 s, for ever: the hottest moment is the end of a run."""
    amps, on, off = 4.0, 60.0, 90.0
    gain = 1 - COPPER * R * amps**2 * RTH
    end = R * amps**2 * RTH / gain
    e_on, e_off = math.exp(-on * gain / TAU), math.exp(-off / TAU)
    peak = 25 + end * (1 - e_on) / (1 - e_on * e_off)
    limit = {"max_winding_temperature": 100.0}
    out = heating(motor(**limit), **constant(amps, on), pause=off)
    assert out["settled_peak"] == pytest.approx(peak, rel=1e-9) and peak > 100
    # the pause that is needed gives exactly the limit
    enough = heating(motor(**limit), **constant(amps, on), pause=out["pause_needed"])
    assert enough["within_limit"] and enough["settled_peak"] == pytest.approx(100, abs=0.1)
    e = math.exp(-out["pause_needed"] / TAU)
    assert 25 + end * (1 - e_on) / (1 - e_on * e) == pytest.approx(100, abs=0.1)
    # without a pause the limit is passed at -tau' ln(1 - 75 / end), to within one tenth of a run
    now = heating(motor(**limit), **constant(amps, on))
    assert now["time_to_limit"] == pytest.approx(
        -TAU / gain * math.log(1 - 75 / end), abs=on / 10)


def test_holding_a_load_in_the_pause_goes_on_heating() -> None:
    held = heating(motor(), **constant(2.0), pause=30.0, pause_current=2.0)
    assert held["settled_peak"] == pytest.approx(
        heating(motor(), **constant(2.0))["settled_peak"], rel=1e-9)
    # when the load that is held is too much by itself, no pause helps
    hot = heating(motor(max_winding_temperature=60), **constant(2.0), pause=30.0,
                  pause_current=2.0)
    assert not hot["within_limit"] and hot["pause_needed"] is None


def test_winding_and_housing_against_an_integration() -> None:
    """A winding of 1.5 K/W and 12 s in a motor of 5 K/W and 900 s, with a current that changes,
    integrated step by step with another method."""
    r1, tw, tm, around = 1.5, 12.0, 900.0, 40.0
    m = motor(winding_housing_resistance=r1, winding_time_constant=tw, thermal_time_constant=tm)
    times = np.linspace(0, 20, 41)
    amps = np.where(times <= 5, 6.0, 1.0)
    out = heating(m, times.tolist(), amps.tolist(), pause=10.0, ambient=around, hours=0.25)
    c_w, c_h, r2 = tw / r1, tm / (RTH - r1), RTH - r1

    def rhs(t: float, x: np.ndarray) -> list[float]:
        s = t % 30
        i = 6.0 if s < 5 else 1.0 if s < 20 else 0.0
        q = (x[0] - x[1]) / r1
        return [(R * i * i * (1 + COPPER * (x[0] - 25)) - q) / c_w,
                (q - (x[1] - around) / r2) / c_h]

    sol = solve_ivp(rhs, (0, 930), [around, around], max_step=0.05, rtol=1e-8,
                    t_eval=np.arange(0, 930, 0.5))
    for t, winding, housing in zip(*out["curve"].values(), strict=True):
        inside = (sol.t >= t) & (sol.t <= t + 30)
        assert housing == pytest.approx(sol.y[1][inside][0], abs=0.02)
        assert winding == pytest.approx(sol.y[0][inside].max(), abs=0.1)
    # one body would miss the peak of the winding by far
    one = heating(motor(thermal_time_constant=tm), times.tolist(), amps.tolist(), pause=10.0,
                  ambient=around)
    assert out["settled_peak"] > one["settled_peak"] + 15


def test_what_is_missing_is_said() -> None:
    with pytest.raises(ThermalError, match="torque constant"):
        heating(motor(torque_constant=None), **constant(1.0))
    with pytest.raises(ThermalError, match="time constant"):
        heating(motor(thermal_time_constant=None), **constant(1.0))
    with pytest.raises(ThermalError, match="smaller"):
        heating(motor(winding_housing_resistance=6.0, winding_time_constant=5.0), **constant(1.0))
    with pytest.raises(ThermalError, match="below that of the surroundings"):
        heating(motor(max_winding_temperature=20), **constant(1.0))
    with pytest.raises(ThermalError, match="pause"):
        heating(motor(), **constant(1.0), pause=-1)


def _machine(tmp_path: Path, **controller: Any) -> MechanicalModel:
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    raw = single_joint_dict()
    raw["drives"]["j"]["motor"] = motor().model_dump()
    raw["drives"]["j"]["controller"] |= controller
    return MechanicalModel.from_dict(raw, tmp_path)


def test_the_trace_carries_the_heat_of_the_run(tmp_path: Path) -> None:
    """The RMS currents between the points of the trace hold all the copper loss of the run."""
    res = _machine(tmp_path).simulate(PointToPoint(start={"j": 0.0}, target={"j": 1.0},
                                                   duration=0.5, settle=0.5), keep_trace=True)
    dt = np.diff(res.trace["t"])
    loss = float((dt * R * np.square(res.trace["current_rms"][1:])).sum() / dt.sum())
    assert loss == pytest.approx(res.metrics["copper_loss_mean"], rel=0.01)


def test_a_stepper_is_as_warm_at_rest_as_at_work(tmp_path: Path) -> None:
    """Its driver keeps the phase current at the value that gives the holding torque T: I = T / kt
    and R I^2, whether it carries the arm or stands with the arm hanging down."""
    m = _machine(tmp_path, kind="stepper")
    amps = 2.0 / KT
    for pose in (0.0, -math.pi / 2):
        out = m.simulate(StaticHold(pose={"j": pose}, duration=0.3)).metrics
        assert out["current_peak"] == pytest.approx(amps, rel=1e-9)
        assert out["copper_loss_mean"] == pytest.approx(R * amps**2, rel=1e-9)


def test_models_without_the_new_data_keep_their_fingerprint(tmp_path: Path) -> None:
    """Stored experiments compare it; it was recorded before the thermal data existed."""
    # the file is part of the fingerprint: the same bytes on every system, not Windows line ends
    (tmp_path / "single.xml").write_bytes(SINGLE_XML.encode())
    plain = MechanicalModel.from_dict(single_joint_dict(), tmp_path)
    assert plain.fingerprint == "3cf458d546337490"


def test_a_task_that_is_repeated_through_the_api_and_the_command_line(tmp_path: Path) -> None:
    import json

    import yaml
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from motionproof.api.app import create_app
    from motionproof.cli.main import app as cli
    from tests.conftest import signed_in

    client, api = signed_in(TestClient(create_app(tmp_path / "ws"))), "/api/v1"
    pid = client.post(f"{api}/projects", json={"name": "p"}).json()["id"]
    mid = client.post(f"{api}/models/reference", json={"project_id": pid}).json()["id"]
    task = {"type": "point_to_point", "start": {"shoulder": 0.0},
            "target": {"shoulder": 1.0}, "duration": 0.5}
    ask = {"model_id": mid, "task": task, "pause": 2.0}
    refused = client.post(f"{api}/tasks/heat", json=ask)
    assert refused.status_code == 422 and "torque constant" in refused.json()["error"]
    drives = client.get(f"{api}/models/{mid}").json()["spec"]["drives"]
    drives["shoulder"]["motor"] |= {"torque_constant": 0.3, "winding_resistance": 1.6,
                                    "thermal_resistance": 6.0, "thermal_time_constant": 1200,
                                    "max_winding_temperature": 130}
    warm, held = (client.post(f"{api}/tasks/heat", json=ask | {"drives": drives, "hold": h}
                              ).json()["joints"]["shoulder"] for h in (False, True))
    assert 25 < warm["settled_peak"] < held["settled_peak"] and warm["within_limit"]
    raw = single_joint_dict()
    raw["drives"]["j"]["motor"] = motor(max_winding_temperature=26).model_dump(mode="json")
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    (tmp_path / "model.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    (tmp_path / "task.json").write_text(json.dumps({"type": "static_hold", "pose": {"j": 0.0}}))
    said = CliRunner().invoke(cli, ["model", "heat", str(tmp_path / "model.yaml"),
                                    str(tmp_path / "task.json"), "--hold", "--pause", "1"])
    assert said.exit_code == 1 and "passes 26 degC" in said.output, said.output
    assert "no pause is long enough" in said.output
    # a motor that runs away has no temperature "after 8 h"
    raw["drives"]["j"]["motor"] = motor(winding_resistance=500.0).model_dump(mode="json")
    (tmp_path / "model.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    said = CliRunner().invoke(cli, ["model", "heat", str(tmp_path / "model.yaml"),
                                    str(tmp_path / "task.json")])
    assert said.exit_code == 1 and "hotter and hotter" in said.output.replace("\n", " ")
    assert "after 8 h" not in said.output
