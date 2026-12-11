# Parts choice

**Question:** what is the cheapest set of parts we can buy and still hit the robot's motion
target?

`motionproof procure` takes a catalogue of part options with costs, builds every combination,
simulates each one on the same seeded virtual assemblies, and reports cost per assembly, pass
rate, confidence interval and a verdict. It recommends the cheapest combination that meets the
target, or says that none does.

Everything below is a **simulation result, not a hardware test**. The costs in the example are
**synthetic**, and so is what each option is assumed to deliver.

## In the web app

**Optimisation, Parts choice** runs the same engine on the selected experiment's model and
constraints. Set the target, then list the slots and options. Each option has a cost and the
tolerances it changes: a uniform range it delivers, or a scale on the spread. You can also
attach a measured batch CSV to an option.

For the reference elbow, **Load elbow example** fills in the catalogue below.

![Parts choice screen: the recommended combination, every combination's pass-rate interval against the 95 % target, cost against pass rate, and the paired effect of each slot](images/parts-choice.png)

The table draws each combination's interval against the target line, so the decision rule is
visible:

* a bar wholly right of the line qualifies;
* a bar wholly left of it fails;
* a bar across the line is undecided.

Combinations run in parallel, and the run can be cancelled. The record keeps the catalogue it
ran with. API: `POST /api/v1/experiments/{id}/optimise` with `kind: "procurement"`, the
options as `procurement`, and batch CSV text in `batches` (keyed `"slot/option"`).

## Options file

```yaml
name: Reference elbow, bearings and gearbox supplier
costs_are_synthetic: true          # required: reports label the costs
currency: synthetic cost units
budget: 55                         # per assembly; dearer combinations are not simulated
target:
  constraint: bidirectional_positioning   # an experiment constraint, or "all"
  min_pass: 0.95
  confidence: 0.95
samples: 300                       # scenarios per combination
seed: 7
slots:
  bearings:
    - name: CN, normal clearance
      cost: 4
    - name: C2, reduced clearance
      cost: 8
      distributions:               # what the part delivers (replaces the model's)
        bearing_internal_clearance: {type: uniform, low: 0.001, high: 0.009}
  gearbox:
    - name: Supplier B, precision
      cost: 38
      scales: {s1_backlash_sp: 0.6}   # narrower spread about the same centre
      measurements: batch.csv          # optional: a measured batch replaces the assumption
  sensor:
    - name: motor encoder only
      cost: 0
    - name: add an output encoder
      cost: 15
      drives:                      # merged into the model's drive train for this joint
        shoulder: {controller: {feedback: output, encoder_counts: 4096}}
```

`drives` lets parts other than toleranced ones compete on the same scenarios: an output
encoder, a stronger motor (`motor: {...}`), a stepper instead of a servo
(`controller: {kind: stepper}`), a lubricant with less breakaway friction
(`static_friction`). Each option's patch is merged into the named joint's drive; two options
may not set the same field. See [dynamic simulation](dynamic-simulation.md#optional-drive-physics).

Optional keys: `model` (path of a `model.yaml`; default: the reference elbow) and
`experiment` (task and constraints; default: the reversal experiment of the demo, whose
`bidirectional_positioning` constraint is direction error at the end effector ≤ 2 mm).
The full example is [`examples/procurement/elbow_parts.yaml`](../examples/procurement/elbow_parts.yaml).

## Decision rule

Each combination runs the same scenarios (common random numbers): scenario *i* uses the same
uniform draws for every combination, mapped through that combination's distributions, so
differences between options are not sampling noise between runs. Simulations that do not
complete count as failures.

From the Wilson interval of the target pass rate:

| Verdict | Rule |
|---|---|
| QUALIFIES | lower bound ≥ `min_pass` |
| FAILS | upper bound < `min_pass` |
| UNDECIDED | the interval contains `min_pass`: run more scenarios before deciding |
| OVER BUDGET | cost above `budget`; not simulated |

The recommendation is the cheapest QUALIFIES combination. If there is none, the result says
"No option meets the target in simulation", the command exits with status 1, and nothing is
recommended in its place.

**How many scenarios:** with a two-sided 95 % interval, 300 passes out of 300 show at least
95 %; 60 out of 60 do not. Close calls need more scenarios, not a looser rule.

Per slot, the output also gives each option's mean pass rate over the partner parts that
every option of that slot was simulated with, so the slot that moves the result is visible.

## Example: reference elbow (synthetic costs)

Target: at least 95 % of elbows within 2 mm of direction error when reversing; 300 scenarios
per combination, seed 7. Records: [`examples/procurement/results/`](../examples/procurement/results/).

```bash
uv run motionproof procure examples/procurement/elbow_parts.yaml
```

**1. Assumed spreads.** Cost per assembly, pass rate, 95 % interval:

| Bearings | Gearbox | Cost | Pass rate | Interval | Verdict |
|---|---|---|---|---|---|
| CN, normal clearance | Supplier A, standard | 26 | 79.3 % | 74.4–83.5 % | FAILS |
| C2, reduced clearance | Supplier A, standard | 30 | 94.7 % | 91.5–96.7 % | UNDECIDED |
| **C2, matched set** | **Supplier A, standard** | **36** | **98.3 %** | **96.2–99.3 %** | **QUALIFIES** |
| CN, normal clearance | Supplier B, precision | 42 | 89.0 % | 85.0–92.1 % | FAILS |
| C2, reduced clearance | Supplier B, precision | 46 | 98.3 % | 96.2–99.3 % | QUALIFIES |
| C2, matched set | Supplier B, precision | 52 | 100.0 % | 98.7–100.0 % | QUALIFIES |

Recommendation: **C2 matched set + Supplier A, 36 per assembly.** The bearings move the result
most: mean pass rate 84.2 %, 96.5 % and 99.2 % for CN, C2 reduced and C2 matched, against
90.8 % and 95.8 % for the two gearbox suppliers. The cheaper C2 reduced + Supplier A is
undecided, not failed: 94.7 % may or may not be enough, and 300 scenarios cannot tell.

**2. Supplier B's second batch has drifted** (synthetic batch measurements: more backlash, more
friction):

```bash
uv run motionproof procure examples/procurement/elbow_parts.yaml \
  --batch "gearbox/Supplier B, precision=supplier_b_batch_2.csv"
```

Every Supplier B combination now fails (45.0 %, 56.7 %, 66.0 %). The recommendation does not
change: it never used Supplier B. The Supplier A rows are identical to run 1, as the shared
seed requires.

**3. The same drift in Supplier A's batch:**

```bash
uv run motionproof procure examples/procurement/elbow_parts.yaml \
  --batch "gearbox/Supplier A, standard=supplier_a_batch_drifted.csv"
```

Every Supplier A combination fails (44.3 %, 54.0 %, 63.7 %). The recommendation moves to
**C2 reduced clearance + Supplier B, 46 per assembly** (98.3 %, 96.2–99.3 %).

**4. Same as 3 with a budget of 45:**

```bash
uv run motionproof procure examples/procurement/elbow_parts.yaml \
  --batch "gearbox/Supplier A, standard=supplier_a_batch_drifted.csv" --budget 45
```

The Supplier B combinations that qualified are over budget; the rest fail. Result: **No option
meets the target in simulation** (exit status 1).

The batches are generated by
[`make_synthetic_batches.py`](../examples/procurement/make_synthetic_batches.py) (seeded); the
Supplier A batch was given the same drift as Supplier B's batch 2, chosen before it was run.

## Reproducibility

`--out record.json` writes every row, the decision, the target, the seed, the scenario count,
the MotionProof version, a SHA-256 of the model specification and of each batch file, and the
experiment configuration. The same inputs give the same numbers (tested).

## Limits

* The pass rates are only as good as the model. The reference elbow's backlash and friction
  model has not been checked against a physical joint (benchmark J is NOT RUN); its components
  are tested on other robots in [external validation](external-validation.md).
* What an option delivers (`distributions`, `scales`) is an input. A supplier's real batch
  measurements are the way to replace that assumption; the example batches are synthetic.
* Costs are per assembly and additive; quantity breaks, scrap and inspection costs are not
  modelled.
* Every combination is simulated. Catalogues with many slots grow multiplicatively; use
  `budget` to prune, or tolerance allocation (the Tolerance optimisation screen, API
  `optimise` with kind `allocation`; continuous scales) for large searches.
