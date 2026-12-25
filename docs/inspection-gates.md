# Inspection gates

`motionproof/statistics/population.py`. A gate accepts a part only when one of its dimensions lies in
a band narrower than its tolerance: 100 % inspection, or sorting. The screen *Inspection gates* (stage
Improve) shows what that would do to the pass rate, from the assemblies that are already simulated.

## Method

The rows of a Monte Carlo experiment are independent draws. Those that happen to lie inside all bands
are independent draws from exactly the population that the gates let through, so

```
P(pass | every gated dimension inside its band) = passed inside / simulated inside
```

with a Wilson interval on the number inside. Nothing is simulated for this, so a band can be dragged
and the answer follows. The share of parts that a gate accepts comes from the distribution of the
dimension, not from the sample. Experiments with Latin hypercube, Sobol, boundary or corner sampling
are refused: their rows depend on each other.

**Where a gate helps most.** For each dimension, bands that hold the share of parts you are ready to
use (80 % at first) are tried on every second assembly; the best one is then judged on the others, so
that its gain is not flattered by the choice.

**Fresh assemblies.** Bands chosen on a sample look better on that sample than they are. *Check with
fresh assemblies* simulates new ones, built only from accepted parts, with an independent seed.

## Command line

```bash
motionproof experiment gates EXP_001                                     # where sorting helps most
motionproof experiment gates EXP_001 --gate output_friction::0.055       # at most 0.055 N*m
motionproof experiment gates EXP_001 --gate output_friction::0.055 --check 200
```

A gate is `TOLERANCE:LOW:HIGH` in the unit of the tolerance; an empty side has no limit, and several
`--gate` options apply together.

On 1,000 assemblies of the reference design (payload 0 to 0.5 kg) 78.8 % pass. Accepting only joints
with an output friction of up to 0.055 N·m uses 44 % of the parts, and 91.8 % (88.9 to 94.0 %) of the
assemblies then pass; 60 fresh ones gave 88 % (78 to 94 %). No single band that uses 80 % of the parts
gains more than 4 points here: many small contributions add up, and sorting by one of them is the
wrong tool. That is worth knowing before the inspection is bought.

REST: `POST /experiments/{id}/gates`, `GET /experiments/{id}/gates/suggest?accept=0.8`, and
`POST /experiments/{id}/optimise` with `"kind": "gates"` for fresh assemblies.

## Verification

`tests/unit/test_population.py`: with one uniform dimension and assemblies that pass below 70 % of its
zone, a gate at 80 % must give 0.7/0.8 = 87.5 %; it gives that within 1 point on 20,000 rows, the
interval covers it, and a gate on an unrelated dimension changes nothing. The accepted share is exact
for uniform and normal distributions. Fresh assemblies lie inside every band and agree with the
estimate.

## Limits

A gate measures without error here. A real one has a gauge; narrow the band by its uncertainty. Few
assemblies lie behind narrow gates, and below 10 the result says so.
