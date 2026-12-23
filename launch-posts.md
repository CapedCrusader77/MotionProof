# MotionProof launch posts (drafts, for you to post)

Every number below is in the repository. Keep the "simulation, not hardware" wording: it is
what makes the posts credible to engineers.

Repository: https://github.com/CapedCrusader77/MotionProof

Before posting:

1. In the GitHub repository settings, set the **description**:
   "Tolerance-aware motion simulation: virtual as-manufactured assemblies on MuJoCo, which
   ones fail, why, and the cheapest parts that still pass."
2. Add the **topics**: `robotics`, `mujoco`, `tolerance-analysis`, `monte-carlo`,
   `mechanical-engineering`, `simulation`, `backlash`, `fastapi`, `react`, `manufacturing`.
3. Set the **social preview image** (Settings, General, Social preview) to
   `docs/images/results.png`. It is the image link previews show.
4. Check that the Actions run on `main` is green, so the badges are accurate.

---

## 1. MuJoCo GitHub Discussions, "Show and tell"

**Title:** MotionProof: Monte Carlo over manufacturing tolerances, with MuJoCo as the plant

I built an open-source tool that asks what happens to a mechanism's motion when its parts come
off the machine slightly wrong.

It takes a CAD assembly (STEP, STL, URDF or MJCF) and its tolerance specification, and
generates virtual as-manufactured copies: fits, radial play, tilt, and planetary gearbox
backlash. It then simulates each copy in MuJoCo, with a drive train that has a dead band,
stiffness and friction.

On the reference elbow (a NEMA 17 motor and a 33:1 two-stage planetary gearbox), 1000 virtual
assemblies reverse the joint:

- 73.9 % pass, with a 95 % interval of 71.1 to 76.5 %.
- 259 of the 261 failures are more than 2 mm of direction error at reversal.
- Output friction and the stage 2 planet bearing clearance drive that error most.

All of this is simulation, not hardware.

The new part is **parts choice**: it finds the cheapest combination of catalogue parts that
still meets the motion target, or reports that none does.

- Every option is simulated on the same seeded scenarios.
- It judges each option on the lower end of a Wilson interval.
- A supplier's measured batch can replace the assumed spread.

Model checks against public robot data: 7 external validations pass and 4 fail (all recorded
as they came out). That includes a pre-registered blind test of the servo-plus-gravity model on
six Unitree G1 leg joints, which passed.

How MuJoCo is used: one model per virtual assembly; backlash and dead band are in the drive
train, outside the contact solver. I'd welcome feedback on that split.

[attach docs/images/demo.gif]

---

## 2. Hacker News, "Show HN"

**Title:** Show HN: MotionProof – simulate 1000 slightly-wrong copies of your mechanism

**URL:** https://github.com/CapedCrusader77/MotionProof

**First comment:**

Hi HN. Tolerance stack-up tools tell you whether parts fit. I wanted to know whether the
*assembled mechanism still moves correctly*: backlash, play and friction all show up as motion
error, not as interference.

MotionProof samples the tolerance specification and builds each virtual assembly. It then
simulates each one in MuJoCo and gives you:

- the pass rate with a confidence interval;
- the tolerances that drive the failures (rank correlation and Sobol indices);
- a worst-case search;
- tolerance allocation;
- as of today, the cheapest set of catalogue parts that still meets the target, or "no option
  qualifies".

What it is not: a hardware test. Every value is labelled specified, assumed or measured.

The external validation table lists its failures too: 7 pass, 4 fail and 1 has insufficient
data. The blind tests were pre-registered by committing the protocol before downloading the
data.

Stack: Python (FastAPI, MuJoCo, numba), React. Runs locally with one Docker command, with no
sign-in on localhost.

---

## 3. Reddit r/robotics (also r/MechanicalEngineering)

**Title:** I built an open-source tool that simulates manufacturing tolerances through a
robot joint's motion (MuJoCo, Monte Carlo)

Body: use the Show and tell text above, and lead with the GIF. Point r/MechanicalEngineering
at the parts-choice example (`docs/parts-choice.md`): bearings class against gearbox supplier,
synthetic costs, and what changes when a supplier's batch drifts.

---

## 4. LinkedIn

Tolerances are usually checked for fit. I wanted to know what they do to motion.

MotionProof is an open-source tool I built. It generates virtual as-manufactured copies of an
assembly from its tolerance specification, then simulates each copy on MuJoCo.

On a robot elbow it finds that 26 % of assemblies miss a 2 mm reversal-accuracy target, and
which two tolerances cause it.

The newest feature picks the cheapest combination of parts that still meets the target, or
says no combination does. If a supplier's batch drifts, swapping in their measurements changes
the answer.

Simulation results, not hardware tests, and the validation table publishes the failures as
well as the passes.

github.com/CapedCrusader77/MotionProof

---

## 5. X / Bluesky thread

1/ What happens to a robot joint's accuracy when the parts are slightly wrong? I built
MotionProof to simulate it: 1000 virtual as-manufactured elbows on MuJoCo. [GIF]

2/ 73.9 % pass a 2 mm reversal target. 259 of 261 failures are direction error. Output friction
and the stage 2 planet bearing clearance are to blame.

3/ New: parts choice. Give it bearing classes and gearbox suppliers with costs, and it returns
the cheapest combination that still passes, or none. A drifted supplier batch flips the answer.

4/ It is honest about limits: simulation, not hardware. External checks: 7 pass, 4 fail, all
published. Open source, MIT licence, one Docker command.
github.com/CapedCrusader77/MotionProof
