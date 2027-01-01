"""A finished experiment through the REST API: its population, gates, error budget, playback."""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from motionproof.api.app import create_app
from tests.conftest import signed_in

API = "/api/v1"
TASK = {"type": "reversal", "target": {"shoulder": 1.5708}, "joint": "shoulder",
        "payload_mass": 0.2}


def wait(client: TestClient, job: dict[str, Any]) -> dict[str, Any]:
    for _ in range(1200):
        now = client.get(f"{API}/jobs/{job['id']}").json()
        if now["status"] not in ("queued", "running"):
            assert now["status"] == "completed", now
            return now
        time.sleep(0.05)
    raise AssertionError("the job did not end")


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str, str]:
    client = signed_in(TestClient(create_app(tmp_path_factory.mktemp("workspace"))))
    pid = client.post(f"{API}/projects", json={"name": "p"}).json()["id"]
    mid = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    exp = client.post(f"{API}/experiments", json={"model_id": mid, "config": {
        "name": "reversal", "task": TASK, "sampling": {"method": "monte_carlo", "samples": 60,
                                                       "seed": 5},
        "constraints": [{"name": "direction", "metric": "direction_error_ee", "op": "<=",
                         "limit": 0.0018}]}}).json()
    wait(client, client.post(f"{API}/experiments/{exp['id']}/run").json())
    return client, mid, exp["id"]


def test_the_population_comes_as_columns(run) -> None:  # type: ignore[no-untyped-def]
    client, _, eid = run
    pop = client.get(f"{API}/experiments/{eid}/population?values=true").json()
    assert len(pop["ids"]) == len(pop["passed"]) == 60 and pop["independent"]
    assert set(pop["metrics"]) == {"direction_error_ee"}  # those of the requirements
    assert len(pop["values"]["output_friction"]) == 60
    passed = client.get(f"{API}/experiments/{eid}/analysis").json()["summary"]
    assert sum(pop["passed"]) == passed["all_constraints"]["passed"]
    more = client.get(f"{API}/experiments/{eid}/population?metric=lost_motion").json()
    assert set(more["metrics"]) == {"lost_motion"} and "values" not in more


def test_one_experiment_against_another(run, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Half the backlash in both meshes of stage 2: the same assemblies, and most changes help."""
    client, mid, eid = run
    pid = client.get(f"{API}/experiments/{eid}").json()["project_id"]
    model = client.get(f"{API}/models/{mid}").json()["spec"]
    for t in model["tolerances"]:
        if t["id"].startswith("s2_backlash"):
            t["nominal"], t["distribution"] = 0.02, t["distribution"] | {
                "mean": 0.02, "low": 0.005, "high": 0.035}
    better = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    assert client.put(f"{API}/models/{better}/spec", json=model).status_code == 200
    config = client.get(f"{API}/experiments/{eid}").json()["manifest"]["config"]
    new = client.post(f"{API}/experiments", json={"model_id": better, "config": config | {
        "name": "half the backlash"}}).json()["id"]
    wait(client, client.post(f"{API}/experiments/{new}/run").json())
    out = client.get(f"{API}/experiments/{new}/versus/{eid}").json()
    assert out["paired"] and out["pairs"] == 60 and out["before"]["id"] == eid
    assert out["all"]["now_pass"] > out["all"]["now_fail"] and out["all"]["interval"][0] > 0
    assert {c["name"] for c in out["changes"]} == {"s2_backlash_sp", "s2_backlash_pr"}
    same = client.get(f"{API}/experiments/{eid}/versus/{eid}").json()
    assert same["all"]["difference"] == 0 and same["changes"] == []
    assert client.get(f"{API}/experiments/{eid}/versus/EXP_999").status_code == 404


def test_tolerances_go_out_as_a_table_and_come_back(run) -> None:  # type: ignore[no-untyped-def]
    client, _, eid = run
    pid = client.get(f"{API}/experiments/{eid}").json()["project_id"]
    mid = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    url = f"{API}/tolerances/table?model_id={mid}"
    out = client.get(url)
    assert out.headers["content-type"].startswith("text/csv") and mid in out.headers["content-disposition"]
    assert out.content.startswith(b"\xef\xbb\xbfid,")
    same = client.post(url, json={"text": out.text}).json()
    assert {r["status"] for r in same["rows"]} == {"same"} and not same["applied"]
    text = "id;upper;lower\ns2_backlash_sp;0,01;-0,01\n"
    seen = client.post(url, json={"text": text}).json()
    assert [r["status"] for r in seen["rows"]] == ["changed"] and len(seen["untouched"]) == 26

    def upper() -> float:
        rows = client.get(f"{API}/tolerances?model_id={mid}").json()["tolerances"]
        return next(t["upper"] for t in rows if t["id"] == "s2_backlash_sp")
    assert upper() == 0.015  # looking changes nothing
    assert client.post(url, json={"text": text, "apply": True}).json()["applied"] and upper() == 0.01
    bad = client.post(url, json={"text": text + "s2_backlash_pr;x;\n", "apply": True})
    assert bad.status_code in (400, 422) and "line 3 (s2_backlash_pr)" in bad.text and upper() == 0.01


def test_the_report_carries_the_budget_and_the_gates(run) -> None:  # type: ignore[no-untyped-def]
    client, _, eid = run
    gate = {"tolerance": "output_friction", "low": None, "high": 0.06}
    wait(client, client.post(f"{API}/experiments/{eid}/optimise", json={
        "kind": "gates", "gates": [gate], "samples": 12}).json())
    wait(client, client.post(f"{API}/experiments/{eid}/optimise", json={
        "kind": "budget", "samples": 10}).json())
    rep = client.get(f"{API}/reports/{eid}").json()["analyses"]
    assert rep["gates"]["gates"] == [gate | {"uncertainty": 0.0}] and rep["budget"]["mechanisms"]
    md = client.get(f"{API}/reports/{eid}?format=markdown").text
    assert "## Inspection gates" in md and "| output_friction | no limit | 0.06 | exact |" in md
    assert "## Error budget by mechanism" in md and "| Backlash |" in md
    assert client.get(f"{API}/reports/{eid}?format=pdf").content[:4] == b"%PDF"


def test_the_sheets_of_the_report_can_be_looked_at(run) -> None:  # type: ignore[no-untyped-def]
    client, _, eid = run
    first = client.get(f"{API}/reports/{eid}/sheets").json()
    assert first["sheets"] >= 4 and client.get(f"{API}/reports/{eid}/sheets").json() == first
    sheet = f"{API}/reports/{eid}/sheets/{first['key']}"
    for n in (1, first["sheets"]):
        got = client.get(f"{sheet}/{n}")
        assert got.status_code == 200 and got.content[:8] == b"\x89PNG\r\n\x1a\n"
        assert "immutable" in got.headers["cache-control"]
    assert client.get(f"{sheet}/{first['sheets'] + 1}").status_code == 404
    assert client.get(f"{API}/reports/{eid}/sheets/{'0' * 16}/1").status_code == 404
    assert client.get(f"{API}/reports/{eid}/sheets/..%2F..%2Fmanifest/1").status_code in (404, 422)
    assert client.get(f"{API}/reports/EXP_999/sheets").status_code == 404


def test_gates_are_judged_suggested_and_checked(run) -> None:  # type: ignore[no-untyped-def]
    client, _, eid = run
    gate = {"tolerance": "output_friction", "low": None, "high": 0.06}
    out = client.post(f"{API}/experiments/{eid}/gates", json={"gates": [gate]}).json()
    pop = client.get(f"{API}/experiments/{eid}/population?values=true").json()
    inside = [p for p, f in zip(pop["passed"], pop["values"]["output_friction"], strict=True)
              if f <= 0.06]
    assert (out["scenarios"], out["passed"]) == (len(inside), sum(inside))
    assert 0 < out["gates"][0]["accepted"] < 1
    ideas = client.get(f"{API}/experiments/{eid}/gates/suggest?accept=0.7").json()
    # every band holds the share that was asked for, whatever the sample
    assert ideas["gates"] and all(g["accepted"] >= 0.7 - 1e-6 for g in ideas["gates"])
    assert client.get(f"{API}/experiments/{eid}/gates/suggest?accept=1.5").status_code == 422
    job = client.post(f"{API}/experiments/{eid}/optimise",
                      json={"kind": "gates", "gates": [gate], "samples": 10}).json()
    wait(client, job)
    fresh = client.get(f"{API}/experiments/{eid}/analyses/gates").json()["result"]
    assert fresh["scenarios"] == 10 and fresh["gates"] == [gate | {"uncertainty": 0.0}]
    refused = client.post(f"{API}/experiments/{eid}/optimise", json={"kind": "gates"})
    assert 400 <= refused.status_code < 500 and "gate" in refused.text


def test_matched_parts_are_judged_checked_and_reported(run) -> None:  # type: ignore[no-untyped-def]
    client, _, eid = run
    pair = {"tolerances": ["output_shaft_diameter", "bearing_bore_diameter"], "classes": 2,
            "opposed": True}
    out = client.post(f"{API}/experiments/{eid}/gates", json={"matches": [pair]}).json()
    pop = client.get(f"{API}/experiments/{eid}/population?values=true").json()
    a, b = (pop["values"][t] for t in pair["tolerances"])
    ea, eb = (out["matches"][0]["edges"][t][0] for t in pair["tolerances"])
    mated = [p for p, x, y in zip(pop["passed"], a, b, strict=True) if (x > ea) != (y > eb)]
    assert (out["scenarios"], out["passed"]) == (len(mated), sum(mated)) and len(mated) > 15
    few = client.get(f"{API}/experiments/{eid}/matches/suggest?classes=3")
    assert few.status_code == 422 and "too few" in few.json()["error"]
    none = client.post(f"{API}/experiments/{eid}/optimise", json={"kind": "gates"})
    assert none.status_code == 422
    wait(client, client.post(f"{API}/experiments/{eid}/optimise", json={
        "kind": "gates", "samples": 12, "matches": [pair],
        "gates": [{"tolerance": "output_friction", "high": 0.06, "uncertainty": 0.01}]}).json())
    md = client.get(f"{API}/reports/{eid}?format=markdown").text
    assert "| output_friction | no limit | 0.06 | 0.01 |" in md
    assert "bearing_bore_diameter into 2 classes and mated large with small" in md
    assert client.get(f"{API}/reports/{eid}?format=pdf").content[:4] == b"%PDF"


def test_error_budget_of_a_machine_and_of_the_population(run) -> None:  # type: ignore[no-untyped-def]
    client, mid, eid = run
    job = client.post(f"{API}/tasks/budget", json={"model_id": mid, "task": TASK})
    assert job.status_code == 202
    budget = wait(client, job.json())["result"]
    left = {m["key"]: m["without"]["direction_error_ee"] for m in budget["mechanisms"]}
    # the direction error of the reference joint is made of backlash
    assert left["backlash"] < 0.1 * budget["metrics"]["direction_error_ee"]
    assert min(left, key=left.get) == "backlash"  # type: ignore[arg-type]
    wait(client, client.post(f"{API}/experiments/{eid}/optimise",
                             json={"kind": "budget", "samples": 12}).json())
    every = client.get(f"{API}/experiments/{eid}/analyses/budget").json()["result"]
    got = {m["key"]: m for m in every["mechanisms"]}
    assert every["scenarios"] == 12 and got["backlash"]["passed"] == 12
    assert got["backlash"]["fixed"] == 12 - every["passed"]


def test_a_stored_assembly_is_played_back(run) -> None:  # type: ignore[no-untyped-def]
    client, _, eid = run
    out = client.post(f"{API}/experiments/{eid}/replay",
                      json={"scenario": "S000001", "motion": True}).json()
    assert out["reproduced"] and out["deviations"]
    motion = out["replayed"]["motion"]
    n = len(motion["t"])
    assert n > 20 and len(motion["actual"]["tool"]) == len(motion["nominal"]["tool"]) == n
    assert set(motion["actual"]["bodies"]) == set(motion["nominal"]["bodies"])
    assert all(len(b["pos"]) == len(b["quat"]) == n for b in motion["actual"]["bodies"].values())
    plain = client.post(f"{API}/experiments/{eid}/replay", json={"scenario": "S000001"}).json()
    assert "motion" not in plain["replayed"]


def test_meshes_are_kept_by_the_browser_under_their_stamp(run) -> None:  # type: ignore[no-untyped-def]
    client, mid, _ = run
    part = next(c for c in client.get(f"{API}/models/{mid}").json()["components"] if c["mesh"])
    url = f"{API}/models/{mid}/meshes/{part['id']}"
    assert "immutable" in client.get(f"{url}?v=abc").headers["cache-control"]
    assert "immutable" not in client.get(url).headers.get("cache-control", "")
    assert client.get(f"{API}/models/{mid}/meshes/nothing").status_code == 404
