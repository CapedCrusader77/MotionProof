# From a STEP file to a moving joint

STEP holds shapes. It does not say what moves, what the parts weigh or how accurately they are
made. This page is the path from such a file to simulated motion:

1. import the assembly,
2. state which parts move; the shafts that sit in bores are found, and the dynamics model is
   built from the solids,
3. put tolerances on real features of the parts,
4. simulate. In every virtual assembly the joint sits where its bearing seats really are, and any
   assembly can be turned into real solids, measured and exported.

Results are simulation, not hardware tests.

## In the web app

**CAD import** reads the file. Without one at hand, *Use the example hinge* loads a synthetic
assembly of three parts, and *Use the example linear axis* one that slides. *Build the moving model* then opens **Mechanical model**:

![Building the moving model: the arm is ticked as the moving part, the two bores that carry it are found and marked green, and its mass follows from the material](images/step-build.png)

* **What moves.** Tick the parts, or click them in the view. Everything else stays fixed. A
  second moving body can be mounted on the first.
* **How it moves.** The part turns about the axis of its bearings, or slides along it
  ([linear axes](linear-axes.md)).
* **What carries the joint.** Shafts of the moving parts that sit in bores of the others are
  listed, or the other way round. The snug ones on a common axis are ticked; parts that merely
  nest with a wide gap are not. Tick only what really guides the joint.
* **What it is made of.** A density per part, with a fill below 100 % for a print with infill.
  Handbook values are marked `estimated`.
* **The point whose error is reported.** The one farthest from the joint axis, or yours.

*Change* opens the same form again later. Each build writes its own model file, so experiments
made with an earlier one still replay.

Under **Tolerances**, choose a feature that lies on a cylinder. *Changes on the solid* says what
the tolerance does to it, and in which direction x and y point. Two mating features with diameter
tolerances can be added as a fit with one click.

Under **Virtual assemblies**, *Real solids* shows the parts of the chosen assembly, at true size or
with the deviations drawn larger, next to what was measured on them:

![One virtual assembly of the hinge: both diameters clear, but the position error of cheek B tilts the axis, so a journal binds; the changed parts are drawn with deviations 20 times larger](images/step-variant.png)

## On the command line

```bash
uv run motionproof reference hinge hinge.step
```

```bash
uv run motionproof model import hinge.step hinge
```

```bash
uv run motionproof model pairs hinge
```

```bash
uv run motionproof model mechanism hinge examples/step_to_motion/mechanism.yaml
```

[`mechanism.yaml`](../examples/step_to_motion/mechanism.yaml) names the moving parts, the pairs that
carry the joint and the materials. Tolerances, fits and a drive are then added to
`hinge/model.yaml`:

```yaml
tolerances:
  - {id: cheek_B_x, component: solid_002, feature: solid_002_seat_1, parameter: position,
     characteristic: position_x, category: geometric, nominal: 0, lower: -0.1, upper: 0.1,
     unit: mm, distribution: {type: uniform, low: -0.1, high: 0.1},
     source: drawing 12-034, confidence: specified}
geometry_effects:              # what a tolerance does to the solid
  - {tolerance: cheek_B_x, feature: solid_002_seat_1, parameter: offset_x}
```

```bash
uv run motionproof assembly regenerate hinge --set cheek_B_x=0.08 -o out
```

writes the changed parts as STEP and STL with a report of what was measured. `--sample 7` takes the
seventh virtual assembly instead of single values.

## What a tolerance can do to a feature

| `parameter` | Effect on the cylinder |
|---|---|
| `diameter` | It gets the actual diameter. Needs no entry: a diameter tolerance on a feature with a detected cylinder always does this |
| `offset_x`, `offset_y` | Its axis moves by the deviation from nominal |
| `tilt_x`, `tilt_y` | Its axis turns about its mid-length point. An angle, or a length taken over the length of the feature |

x is `axis × up` and y is `axis × x`, where up is Z (X for a nearly vertical axis). For an axis
along +Y, x is +X and y is −Z. Joint tilts use the same directions.

## What is computed, and from what

| Quantity | From |
|---|---|
| Joint axis | The line through the chosen seats, as drawn |
| Mass, centre of mass, inertia | Exact integration over the solids, times density and fill |
| Joint axis in a virtual assembly | One seat: its actual axis. Two or more: the best line through their actual centres, like shaft bearings that accept a small misalignment |
| Error of a journal | It is off centre in the moving part, so it turns with the joint. An error of a seat stays put |
| Smallest gap | Half the actual clearance, minus the distance between the axes of seat and journal over the length they share, worst over a full turn. Below zero the journal binds, although both diameters may fit |

Metrics: `axis_offset`, `axis_tilt` and `min_running_gap`. A binding journal is an assembly
violation of category `alignment`. The gap needs a fit that puts the journal directly into the
seat; a rolling bearing in between accepts some misalignment and is not judged.

These relations are closed formulas, so experiments with thousands of assemblies cost no CAD
operations. The solids are changed on request, for the assemblies you look at.

## How a solid is changed

STEP has no feature history, so the model cannot be replayed with another dimension. The skin of
the feature is replaced on the B-rep instead: material is grown from the feature's own faces, so
keyways, flats and cross holes stay open, and then cut back with the exact new cylinder. Next to a
chamfer or a rounded edge the cut runs on until that surface is clear of the new one; otherwise a
ridge of the old diameter would remain.

OpenCascade can return a wrong solid and call it valid. So every result is measured again: axis,
diameter, area and change of volume must be what was asked for. If not, the feature is reported as
**not changed**, with the reason, and never passes as nominal without a word.

## Checks

* **Closed formulas.** Volumes of resized, moved and tilted bores and journals, mass and inertia of
  a turned pin, tip errors from seat and journal errors, and the gap: `tests/unit/test_level_b.py`,
  `tests/physics/test_joint_axis.py`, `tests/integration/test_step_to_motion.py`.
* **The solids against the formulas.** The axis measured on changed parts is the one the
  simulation uses, and a journal that is said to bind really cuts into its seat.
* **Wrong results on purpose.** Four faulty solids that OpenCascade calls valid are all refused.
* **A real assembly.** The powered elbow in the repository's history (37 parts, 32 MB) was imported
  from one file. The only snug pairs between its moving and fixed parts are its three 6805
  bearings, on the axis that comparing two poses had given. The mass matches the model built by
  hand to ten digits. Of 635 changes tried on 13 of its parts during development, 615
  were made and measured and 20 were refused with a reason. The checks were tightened after that
  count, so it may differ slightly now.

## Limits

* Cylinders only. Planes, threads, gear teeth and free-form surfaces keep their drawn shape.
* Joints that turn or slide. The mechanism is a tree: no closed loops of parts.
* Parts are rigid, and bearings have no stiffness of their own.
* The position of a feature is its own error. Where errors add up over several parts in series, such as
  a block on a plate, give each its own tolerance and let all of them act on the feature that
  carries the joint: they are summed in every virtual assembly.
* The mass change of a variant is reported but not simulated. For the example hinge it is a few
  milligrams in 154 g.
* An axis cannot be moved where a slanted wall rises from the cylinder; its diameter can change.
* A part with thousands of faces takes seconds per changed feature (a housing with 2785 faces:
  about 3 to 15 s). Ordinary parts take 0.05 to 0.3 s.

## Worked example

Why do some of these hinges bind, and what helps? The study builds the hinge from its STEP file and
compares three designs on 1000 virtual assemblies each:
[`examples/step_to_motion/results.md`](../examples/step_to_motion/results.md).
