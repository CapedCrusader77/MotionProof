# Python SDK

The same experiment as the web app and the CLI, from Python. This example is executed as a test
(`tests/integration/test_sdk_readme_example.py`), so it runs against the real implementation.

```python
from motionproof import MechanicalModel
from motionproof.experiments import ManufacturingExperiment
from motionproof.uncertainty import Uniform

model = MechanicalModel.load("demo/model.yaml")
experiment = ManufacturingExperiment(
    model=model,
    task={"type": "reversal", "joint": "shoulder", "target": {"shoulder": 1.5708}},
    samples=100,
    seed=42,
)
experiment.add_operating_variation("payload_mass", Uniform(0.0, 0.5))
experiment.add_constraint("lost_motion", "<=", 0.0065)
results = experiment.run()
print(results.failure_estimate)
print(results.sensitivity("lost_motion")[:5])
```

See [`docs/experiment-design.md`](experiment-design.md) for sampling designs and
[`docs/statistical-analysis.md`](statistical-analysis.md) for what `failure_estimate` and
`sensitivity` report.

## Drive options and what-if runs

`with_drives` gives a copy of the model with other drive trains (nothing is saved), so drive
concepts can be compared on the same assembly, one task at a time or as whole experiments. The
options themselves are described in
[dynamic simulation](dynamic-simulation.md#optional-drive-physics). This example is a test as
well.

```python
from motionproof.simulation.tasks import FrequencyResponse, Reversal

drives = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)["drives"]
drives["shoulder"]["controller"]["feedback"] = "output"   # add an output encoder
dual = model.with_drives(drives)

task = Reversal(target={"shoulder": 1.5708}, joint="shoulder", payload_mass=0.2)
for name, m in (("motor encoder", model), ("output encoder", dual)):
    print(name, m.simulate(task, keep_trace=False).metrics["lost_motion"])

frf = dual.simulate(FrequencyResponse(pose={"shoulder": 0.0}, joint="shoulder",
                                      amplitude=0.002))
print(frf.metrics["frf_bandwidth"], frf.trace["frf_gain"])

robust = ManufacturingExperiment(model=dual, task=task.model_dump(), samples=100, seed=42)
robust.add_constraint("lost_motion", "<=", 0.0065)
print(robust.run().failure_estimate)
```

## From a STEP file

[`examples/step_to_motion/hinge_study.py`](../examples/step_to_motion/hinge_study.py) goes the whole
way in Python: import a STEP assembly, build its joint on the real bearing seats, tolerance those
seats, compare three designs, and measure the worst assembly on its changed solids. The steps are
explained in [from STEP to motion](step-to-motion.md).
