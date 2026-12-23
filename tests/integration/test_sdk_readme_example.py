"""The SDK example in docs/python-sdk.md must run against the real implementation."""

from __future__ import annotations

from motionproof.experiments import ManufacturingExperiment
from motionproof.model import MechanicalModel
from motionproof.uncertainty import Uniform


def test_readme_sdk_example(reference_model: MechanicalModel) -> None:
    experiment = ManufacturingExperiment(
        model=reference_model,
        task={"type": "reversal", "joint": "shoulder", "target": {"shoulder": 1.5708}},
        samples=16,
        seed=42,
    )
    experiment.add_operating_variation("payload_mass", Uniform(0.0, 0.5))
    experiment.add_constraint("lost_motion", "<=", 0.0065)
    results = experiment.run()
    assert results.performance["lost_motion"]["max"] > 0
    assert results.failure_estimate["n"] == 16
    assert results.failure_estimate["interval_method"].startswith("Wilson")
    assert len(results.sensitivity("lost_motion")) == len(experiment.model.spec.tolerances) + 1


def test_sdk_drive_options_example(reference_model: MechanicalModel) -> None:
    from motionproof.simulation.tasks import FrequencyResponse, Reversal

    model = reference_model
    drives = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)["drives"]
    drives["shoulder"]["controller"]["feedback"] = "output"
    dual = model.with_drives(drives)
    assert model.spec.drives["shoulder"].controller.feedback == "motor"  # original untouched

    task = Reversal(target={"shoulder": 1.5708}, joint="shoulder", payload_mass=0.2)
    lost = {name: m.simulate(task, keep_trace=False).metrics["lost_motion"]
            for name, m in (("motor encoder", model), ("output encoder", dual))}
    assert lost["output encoder"] < 0.1 * lost["motor encoder"]

    frf = dual.simulate(FrequencyResponse(pose={"shoulder": 0.0}, joint="shoulder",
                                          amplitude=0.002, frequencies=[1.0, 4.0], cycles=6))
    assert frf.metrics["frf_bandwidth"] > 0 and len(frf.trace["frf_gain"]) == 2

    robust = ManufacturingExperiment(model=dual, task=task.model_dump(), samples=8, seed=42)
    robust.add_constraint("lost_motion", "<=", 0.0065)
    assert robust.run().failure_estimate["n"] == 8


def test_supply_voltage_can_vary_in_an_experiment(reference_model: MechanicalModel) -> None:
    drives = reference_model.spec.model_dump(mode="json", by_alias=True,
                                             exclude_none=True)["drives"]
    drives["shoulder"]["motor"] |= {"torque_constant": 0.3, "winding_resistance": 1.6,
                                    "supply_voltage": 12.0}
    experiment = ManufacturingExperiment(
        model=reference_model.with_drives(drives),
        task={"type": "reversal", "joint": "shoulder", "target": {"shoulder": 1.5708}},
        samples=8, seed=1)
    experiment.add_operating_variation("supply_voltage_scale", Uniform(0.7, 1.0))
    experiment.add_constraint("lost_motion", "<=", 0.0065)
    results = experiment.run()
    assert results.failure_estimate["n"] == 8
