# What happens to your mechanism when the parts come off the machine slightly wrong?

*An open-source tool that builds imperfect virtual copies of a mechanism and simulates how each one moves.*

> [Image: docs/images/title.gif]

A CAD model describes a mechanism that will never exist. Every bore in it is exactly on size, every shaft is perfectly centred and every gear meshes with the intended clearance.

Real parts are not like that. A bearing seat comes out a few hundredths of a millimetre large. A planet gear has more play than planned. A joint has more friction than the datasheet suggested. Each deviation is small, but they add up, and they add up differently in every unit you build.

Tolerance analysis usually answers the geometric part of this: will the parts fit, and how far can a dimension drift? I wanted to ask the next question: **does the mechanism still move the way it needs to?**

That is what MotionProof does.

## The idea

MotionProof takes an assembly and its tolerance specification and then:

1. **Imports** the model (STEP, STL, URDF or MJCF).
2. **Samples** limits, distributions and fits to create virtual as-manufactured copies.
3. **Simulates** each copy on MuJoCo, with a drive train that has backlash, stiffness and friction.
4. **Reports** which copies fail the motion requirements, how often, and which inputs drive the failures.

It can then search for a cheaper set of tolerances that still passes, using the manufacturing costs you give it.

Every value in the model is marked `specified`, `assumed` or `measured`, so you can see how much of a result rests on a guess.

## One run, with real output

The repository includes a synthetic reference design: an elbow joint with a NEMA 17 motor and a two-stage 33:1 planetary gearbox. I ran 1000 virtual assemblies of it, each one reversing the joint.

> [Image: docs/images/results.png]

* **73.9 % passed** (95 % interval 71.1 % to 76.5 %). 261 assemblies missed a requirement.
* Almost all failures (259 of 261) were a direction error above 2 mm.
* The inputs that drove the error most were **output friction** and **stage 2 planet bearing clearance**.

The useful part is not the pass rate on its own. It is the ranking. It tells you where tightening a tolerance would change something, and, by omission, where you may be paying for precision that does not matter.

## What it cannot tell you

This part matters as much as the results.

* **No physical measurement of the reference gearbox has been made.** The numbers above are model predictions for a synthetic design, not facts about a piece of hardware.
* **The results are only as good as the inputs.** Several drive-train values are assumed.
* **External validation is mixed.** I tested model components against public experimental data from other robots, with acceptance criteria fixed before the first run. Three validations pass, two fail and one had too little data. Two of the passes are revised versions written after the first attempt failed, each adding one physical effect the errors showed was missing, so they are not blind tests. One of those fixes was then tested blind: I committed the test before downloading a gearbox axis the model had never seen, and it passed. The other was tested blind on a second robot and passed on five of its six joints, which under the rules counts as a fail. A third blind test, of the servo and backlash model on three more joints of a small robot arm, passed. A fourth blind test put the same servo model on a different robot, four arm joints of a Unitree G1 humanoid: three joints passed, but the shoulder joint that carries the arm's weight did not, so it counts as a fail. Its error changed with the arm's pose, so I added the sag of the drive under the weight of the links it carries. That revision passes on the arm, but I wrote it after seeing the failure, so I tested it blind on the robot's legs: I committed the test before downloading any leg data, and it passed on all six joints. A later check against a published 3D-printed planetary gearbox also failed: the model predicted about a third of the measured backlash.
* **The physics is reduced-order.** It does not model individual gear-tooth contact, deformation, thermal expansion, fatigue or wear.
* **It is not a certification tool** and does not replace physical testing.

Today it is suited to learning, exploring a design and research. It is not ready for manufacturing quality assurance.

## Try it

The quickest way, with [Docker](https://docs.docker.com/get-docker/) installed:

```bash
docker run --rm -p 127.0.0.1:8000:8000 -e MOTIONPROOF_LOCAL=1 -v motionproof-data:/data ghcr.io/capedcrusader77/motionproof
```

Then open http://127.0.0.1:8000. To run from source instead, you need Python 3.12 with [`uv`](https://docs.astral.sh/uv/), and Node 24 for the web app.

```bash
git clone https://github.com/CapedCrusader77/MotionProof
cd MotionProof
uv sync
cd frontend
npm ci
npm run build
cd ..
uv run motionproof serve --home workspace
```

Open http://127.0.0.1:8000. On your own computer there is no sign-in, and a **Demo** project with the reference design is created on the first start. Open **Virtual assemblies** or **Robustness** to run it.

> [Image: docs/images/workflow-tour.gif]

There is also a command-line interface, a REST API and a Python SDK.

## Where I would like help

The most valuable thing the project is missing is real data. If you have measured dimensions from a batch of parts, a gearbox on a test bench, or an assembly whose behaviour differs from its CAD model, I would like to hear from you.

If you find the idea useful, a star on the repository helps other people find it. If you find something wrong, an issue helps even more.

**Repository:** https://github.com/CapedCrusader77/MotionProof (MIT licence)
