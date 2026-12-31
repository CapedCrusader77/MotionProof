"""Edits of a model can be looked up and undone."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from motionproof import services
from motionproof.api.app import create_app
from motionproof.cli.main import app as cli
from motionproof.model import ModelError
from motionproof.persistence import history
from motionproof.persistence.store import Store
from tests.conftest import signed_in

API = "/api/v1"


@pytest.fixture()
def mine(tmp_path: Path) -> tuple[Store, str]:
    store = Store(tmp_path / "ws")
    pid = store.create_project("p")["id"]
    return store, services.create_reference_model(store, pid)["id"]


def narrower(name: str, factor: float) -> Any:
    def mutate(raw: dict[str, Any]) -> None:
        t = next(t for t in raw["tolerances"] if t["id"] == name)
        t["upper"] *= factor
    return mutate


def test_an_edit_is_listed_and_undone(mine: tuple[Store, str]) -> None:
    store, mid = mine
    first = services.load_model(store, mid)
    folder = first.directory
    assert history.versions(folder) == []
    services.edit_spec(store, mid, narrower("output_friction", 0.5))
    services.edit_spec(store, mid, lambda raw: raw["drives"]["shoulder"]["gearbox"].update(
        stiffness=2000.0))
    services.edit_spec(store, mid, lambda raw: None)  # nothing changed: nothing to list
    two, one = history.versions(folder)
    assert (two["number"], one["number"]) == (2, 1)
    assert [(c["kind"], c["name"], c["field"], c["before"], c["after"]) for c in two["changes"]
            ] == [("drive", "shoulder", "gearbox.stiffness", 1500.0, 2000.0)]
    (t,) = one["changes"]
    assert t["kind"] == "tolerance" and t["after"]["upper"] == pytest.approx(
        t["before"]["upper"] / 2)
    # back before both; the way there is an edit of its own
    back = services.restore_spec(store, mid, 1)
    assert back.fingerprint == first.fingerprint
    assert [v["number"] for v in history.versions(folder)] == [3, 2, 1]
    assert services.restore_spec(store, mid, 3).spec.drives["shoulder"].gearbox.stiffness == 2000.0
    with pytest.raises(KeyError, match="no version 9"):
        services.restore_spec(store, mid, 9)


def test_only_what_an_edit_did_is_named(mine: tuple[Store, str]) -> None:
    """The source of a value and a correlation do not act on a run but are part of the model."""
    store, mid = mine
    services.edit_spec(store, mid, lambda raw: raw["tolerances"][0].update(source="drawing 7"))
    services.edit_spec(store, mid, lambda raw: raw["correlations"][0].update(coefficient=0.1))
    b, a = history.versions(services.load_model(store, mid).directory)
    assert [(c["kind"], c["field"], c["after"]) for c in a["changes"]] == [
        ("about", "source", "drawing 7")]
    assert [(c["kind"], c["field"], c["after"]) for c in b["changes"]] == [
        ("correlation", "coefficient", 0.1)]


def test_a_file_that_was_broken_by_hand_can_be_replaced(mine: tuple[Store, str]) -> None:
    store, mid = mine
    model = services.load_model(store, mid)
    raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    (model.directory / "model.yaml").write_text("name: [broken\n  x: }")
    services.save_spec(store, mid, raw)
    assert services.load_model(store, mid).fingerprint == model.fingerprint
    assert "broken" in (model.directory / "history" / "0001.yaml").read_text()
    assert history.versions(model.directory) == []  # there is nothing to compare it with


def test_old_versions_make_room(mine: tuple[Store, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(history, "KEPT", 3)
    store, mid = mine
    for k in range(5):
        services.edit_spec(store, mid, narrower("output_friction", 0.9 - k / 100))
    assert [v["number"] for v in history.versions(services.load_model(store, mid).directory)
            ] == [5, 4, 3]


def test_a_version_with_other_moving_parts_does_not_fit(mine: tuple[Store, str]) -> None:
    store, mid = mine
    model = services.load_model(store, mid)
    services.edit_spec(store, mid, narrower("output_friction", 0.5))
    old = model.directory / "history" / "0001.yaml"
    old.write_text(old.read_text().replace("nema17_planetary_arm", "another"))
    assert not history.versions(model.directory)[0]["restorable"]
    with pytest.raises(ModelError, match="set up anew"):
        services.restore_spec(store, mid, 1)


def test_through_the_api_and_the_command_line(tmp_path: Path) -> None:
    client = signed_in(TestClient(create_app(tmp_path / "ws")))
    pid = client.post(f"{API}/projects", json={"name": "p"}).json()["id"]
    mid = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    before = client.get(f"{API}/models/{mid}").json()
    held = {"model_id": mid, "held_joints": {"elbow": 0.3}}
    assert client.post(f"{API}/mechanics/configure", json=held).status_code == 200
    (v,) = client.get(f"{API}/models/{mid}/history").json()
    assert v["changes"][0]["kind"] == "held joint" and v["changes"][0]["after"] == 0.3
    now = client.post(f"{API}/models/{mid}/history/{v['number']}/restore").json()
    assert now["fingerprint"] == before["fingerprint"]
    assert client.post(f"{API}/models/{mid}/history/77/restore").status_code == 404
    home = next(p.parent for p in (tmp_path / "ws").rglob("motionproof.db")
                if (p.parent / "projects" / pid).is_dir())
    run = CliRunner().invoke
    assert "held joint elbow" in run(cli, ["model", "history", mid, "--home", str(home)]).output
    done = run(cli, ["model", "history", mid, "--restore", "2", "--home", str(home)])
    assert done.exit_code == 0 and "as it was in version 2" in done.output
    assert client.get(f"{API}/models/{mid}").json()["spec"]["held_joints"]["elbow"] == 0.3
