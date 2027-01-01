<p align="center">
  <img src="docs/images/demo.gif" alt="40-second demo: a fresh MotionProof workspace simulates 64 virtual assemblies of a robot joint, 47 of which meet every requirement; the limit is dragged; the assembly furthest out moves beside the nominal machine; the error is split up by cause; it ends with the separate run of 1000 assemblies, of which 739 pass (simulation results, not hardware tests)" width="100%">
</p>
<p align="center"><sub>The 64-assembly demo, recorded from a fresh start (<a href="#quick-start">quick start</a>). Simulated, not measured on hardware.</sub></p>

<p align="center">
  <b>What happens to your mechanism's motion when the parts come off the machine slightly wrong?</b>
</p>

<p align="center">
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-2f6f4f"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3b5b92">
  <img alt="MuJoCo 3.14" src="https://img.shields.io/badge/physics-MuJoCo%203.14-555">
  <img alt="tests" src="https://img.shields.io/badge/tests-817%20%2B%2027%20e2e-2f6f4f">
  <img alt="benchmarks" src="https://img.shields.io/badge/benchmarks-13%2F14%20pass-2f6f4f">
</p>

MotionProof builds **virtual as-manufactured copies** of a CAD assembly from its tolerance
specification, simulates each one on MuJoCo with a drive train that has backlash, stiffness and
friction, and tells you **which copies fail, how often, and which tolerances are to blame**.

| 1 | 2 | 3 | 4 |
|:--|:--|:--|:--|
| **Import** a STEP, STL, URDF or MJCF model | **Specify** limits, distributions and fits | **Simulate** hundreds to thousands of variants | **Rank** the tolerances that drive failures, then find the cheapest set that still passes |

> [!NOTE]
> Results are model predictions, conditional on the geometry, tolerances and drive-train values you
> supply, not a certification. Every value is marked `specified`, `assumed` or `measured`. No
> physical measurement has been made yet; see [verification](docs/verification.md).

## A real run

<p align="center"><img src="docs/images/title.gif" alt="MotionProof replaying a real 1000-assembly experiment: each virtual assembly drops onto the pile of those with the same direction error, red beyond the 2 mm limit, while the pass rate and its 95 % interval settle at 73.9 %" width="100%"></p>

<p align="center"><img src="docs/images/results.png" alt="Three figures of the run: backlash against direction error of every assembly with the limit at 2 mm; payload and output friction move the error most; allowing more direction error helps up to 2.3 mm, then 9 % still miss another requirement" width="100%"></p>

The reference elbow (a NEMA 17 motor and a two-stage 33:1 planetary gearbox), 1000 virtual
assemblies reversing the joint:

* **73.9 % pass** (95 % interval 71.1 to 76.5 %); 261 miss a requirement.
* Almost all failures (259 of 261) are a direction error above 2 mm.
* Of the tolerances, output friction and the stage 2 planet bearing clearance drive the error most.
* The whole run as a [report](docs/sample-report.pdf), as MotionProof prints it.

## What the error is made of

<p align="center"><img src="docs/images/budget.png" alt="Error budget: without backlash the direction error would be 0.029 mm instead of 1.93 mm; without friction, with a stiffer gearbox or with a perfect axis it would stay about as large; thin lines show how far each result spreads when the move is up to a tenth slower or faster" width="100%"></p>

Backlash, windup, friction, the position of the axis: each is taken out in turn, for one machine or for
the assemblies of an experiment. Here only curing the backlash helps; a stiffer gearbox would be money
for nothing. Where gravity does not hold the gears on one side, one run is chance, so every case runs at
five paces and the spread is shown. [Error budget](docs/error-budget.md).

An [inspection gate](docs/inspection-gates.md) is the other way out: measure one dimension of every part
and accept only a narrower band. MotionProof shows from the simulated assemblies what that would do to
the pass rate and how many parts it costs, then checks the answer with fresh ones.

## Which parts to buy

<p align="center"><img src="docs/images/parts-choice.png" alt="Parts choice: the cheapest qualifying combination (C2 matched bearings with Supplier A's gearbox, 36 per assembly, 98.3 % pass), each combination's pass-rate interval against the 95 % target, cost against pass rate, and which part makes the difference" width="100%"></p>

Give it the parts you could buy (bearing classes, gearbox suppliers) with a cost each. It
simulates every combination on the same seeded assemblies and recommends the cheapest one
whose pass-rate interval clears the target. If none does, it says so. Swap in a supplier's
measured batch and the answer can change. Costs in this example are synthetic.
[Parts choice](docs/parts-choice.md), in the web app or as `motionproof procure`.

## Your own CAD, as it will be made

<p align="center"><img src="docs/images/step-variant.png" alt="One virtual assembly of an imported hinge does not go together: both diameters clear, but the position error of one bearing seat tilts the axis, so a journal binds; the changed parts are drawn with deviations 20 times larger, next to what was measured on them" width="100%"></p>

Import a STEP assembly and say which parts move. MotionProof finds the shafts that sit in bores
and builds the moving model from the solids. Tolerances then change the **real parts**: a bearing
seat that is 0.1 mm off tilts the joint in the simulation, and shows when a shaft binds although
both diameters fit. Any virtual assembly exports as STEP. Joints can turn, or slide like a [linear axis](docs/linear-axes.md).
[From STEP to motion](docs/step-to-motion.md), with a
[worked example](examples/step_to_motion/results.md).

## Your robot

<p align="center"><img src="docs/images/robot-loads.png" alt="A six-axis arm imported from a URDF file, and a table of what one move asks of its six drives: peak and RMS load, speed, inertia, the share of the motor's torque and speed that takes, and the gear ratios with which the motor could do it" width="100%"></p>

Drop the folder of a URDF or MJCF robot, as it was published. MotionProof shows what a move asks of
every joint and how much of it the motors can give, and suggests drives to start with. Give the
gearboxes backlash, and it tells you which of them have to be precise: in the
[worked example](examples/robot_arm/results.md), two of six.
[Import](docs/cad-import.md#robots-urdf-and-mjcf), [drive sizing](docs/drive-sizing.md).

## How it works

```mermaid
flowchart LR
    A[CAD / URDF / MJCF] --> B[Model<br/>features, datums,<br/>tolerances, fits, gears]
    B --> C[Sampling<br/>Monte Carlo, LHS, Sobol,<br/>copula correlations]
    C --> D[Virtual assemblies<br/>fits, radial play, tilt,<br/>planetary backlash]
    D --> E[MuJoCo + drive train<br/>motor, dead band,<br/>stiffness, friction]
    E --> F[Statistics<br/>pass rate, intervals,<br/>sensitivity, worst case]
    F --> G[Optimise<br/>least-cost tolerances,<br/>verified reliability]
    S[3D scans /<br/>measured parts] -.-> D
    H[Hardware rig] -.-> F
```

## The app

<p align="center"><img src="docs/images/workflow-tour.gif" alt="Tour of the app: project, assembly in 3D, tolerances, virtual assemblies, robustness, sensitivity, error budget, inspection gates, parts choice and the sheets of the report" width="100%"></p>

35 screens along six stages of work, drawn like an engineering drawing: what conforms is blue, what does
not is red, and a limit is a line hatched on the side that is not allowed. A REST API, a CLI and a
[Python SDK](docs/python-sdk.md) do the same. Dark and light themes. Accounts keep their own workspaces.
[All features](docs/features.md).

## Quick start

With [Docker](https://docs.docker.com/get-docker/), no Python or Node needed:

```bash
docker run --rm -p 127.0.0.1:8000:8000 -e MOTIONPROOF_LOCAL=1 -v motionproof-data:/data ghcr.io/capedcrusader77/motionproof
```

Then open http://127.0.0.1:8000. (To build the image yourself: `docker build -t motionproof .`)

Keep the `127.0.0.1:` in front of the port: with `MOTIONPROOF_LOCAL=1` there is no sign-in.

Or from source: Python 3.12 with [`uv`](https://docs.astral.sh/uv/), Node 24 for the web app.

```bash
uv sync
cd frontend && npm ci && npm run build && cd ..
uv run motionproof serve --home workspace
```

Open http://127.0.0.1:8000. There is no sign-in on your own computer, and a **Demo** project is
made on the first start: the reference design and an experiment with 64 assemblies, computed on your
machine in about a minute. *See what fails* opens its results. From the command line:
`uv run motionproof reference create demo`.

## Limitations

* **No physical measurement yet.** The reference design is synthetic and several of its values
  are assumed. The rig procedure, with predictions recorded before measuring, is in
  [docs/rig-build-and-test.md](docs/rig-build-and-test.md); it has not been carried out.
* **External validation is mixed.** Against public data from other robots: 7 pass, 4 fail, 1
  with too little data ([results](EXTERNAL_VALIDATION_RESULTS.md)). X1, X4 and X5 are revised
  protocols written after their first versions failed, each adding one physical effect the
  residuals showed missing; they are not blind. X1 and X4 now pass, X5 still fails. X8, a blind
  test of the X1 revision on a gearbox axis it had never seen (protocol committed before the
  data was downloaded), passes. X9, a blind test of the X4 revision on a second robot (UR5),
  passes on five of six joints and so fails. X10, a blind test of the X3 servo model on three
  more SO-101 joints, passes. The same blind test on four Unitree G1 arm joints failed on the
  gravity-loaded shoulder pitch; a revision adding gravity sag (X11, not blind) passes, and a
  blind test of that revision on six G1 leg joints (X12) passes on all six. A further, non-blind check against a published
  3D-printed planetary gearbox also fails: the model predicts 1.4 to 5.5 mrad of backlash where
  10.3 mrad was measured (X7).
* **Reduced-order physics.** Rigid bodies and a drive train with backlash, stiffness and
  friction, optionally a stepper that can lose steps, an output encoder, end stops and a
  winding temperature estimate ([optional drive physics](docs/dynamic-simulation.md#optional-drive-physics));
  no gear-tooth or bearing contact, deformation, transient heating or wear.
* **Narrower than a CAD tool.** Joints turn or slide, parts do not collide; geometric tolerances are
  scalar deviations, not full GD&T zones.

All of them: [engineering limitations](docs/engineering-limitations.md),
[development status](docs/development-status.md).

## Go deeper

| | |
|:--|:--|
| [Features](docs/features.md) | Everything the tool does, by area |
| [From STEP to motion](docs/step-to-motion.md) | A moving model from a STEP assembly, and tolerances that change its real parts |
| [Linear axes](docs/linear-axes.md) | Screws, belts and racks: lead error, nut play, warm screws, linear scales ([worked example](examples/linear_axis/results.md)) |
| [Loads and drive sizing](docs/drive-sizing.md) | What a task asks of every joint, and whether motor and gear ratio can do it |
| [Parts choice](docs/parts-choice.md) | Cheapest bearings and gearbox that still meet the motion target |
| [Error budget](docs/error-budget.md) · [Inspection gates](docs/inspection-gates.md) · [Before and after](docs/comparing-experiments.md) · [Batch forecast](docs/batch-forecast.md) · [Closer tolerances](docs/closer-tolerances.md) | Which physics makes the error, what sorting parts would buy, whether a change helped, what to expect of a batch, and which tolerance is worth closing |
| [Drive options](docs/dynamic-simulation.md#optional-drive-physics) | Steppers that lose steps, output encoders, friction, end stops, motor heating, frequency response ([worked example](examples/drive_options/results.md)) |
| [Project files](docs/project-files.md) | A whole project as one file, to keep, send or open elsewhere |
| [Python SDK](docs/python-sdk.md) | The same experiment from Python |
| [Verification](docs/verification.md) | Benchmarks, tests, external validation, what is not proven |
| [Project report](docs/project-report.md) | The whole system in one document |
| [Architecture](docs/architecture.md) | Packages and design decisions |
| [Getting started](docs/getting-started.md) | A guided first session |
| [Development](docs/development.md) · [Contributing](CONTRIBUTING.md) | Lint, types, tests, e2e |
| [Hosting](docs/hosting.md) | Where to run it and how to run it safely |
| [Security](SECURITY.md) · [Changelog](CHANGELOG.md) | Accounts and sessions; release notes |

[MIT licence](LICENSE).
