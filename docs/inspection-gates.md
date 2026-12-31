# Inspection gates and matched parts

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

## A gauge with an error

A gate sees the reading of a gauge, not the dimension. State the expanded uncertainty *U* of the gauge
(coverage factor 2, as on its calibration certificate) and the reading is taken to scatter normally with a
standard deviation of *U*/2 around the true size. A part of size *x* is then accepted with a probability
*w(x)* between 0 and 1, and every simulated assembly counts with that weight:

```
P(pass | accepted) = sum(w_i passed_i) / sum(w_i)
```

The interval is that of `(sum w)² / sum w²` assemblies, the effective number (Kish 1965). Without an error
every weight is 0 or 1 and this is the count above. The screen also says which share of all parts is
accepted although it lies outside the band, and which is refused although it lies inside: what the gauge
costs. Fresh assemblies are drawn with a reading for every part.

## Matched parts

Selective assembly is the way to a close fit without close tolerances: measure two parts, sort both into
classes, and put large with large (a shaft with its bore) or large with small (two errors that add up). No
part is refused.

Every class holds the same share of the parts, so each pair of classes that belongs together is as frequent
in such a production as among independent draws. The simulated assemblies whose two parts happen to fall
into matching classes are therefore a sample of it, one in as many as there are classes.

**Where matching helps most** tries every pair of dimensions in both orders on every second assembly, and
judges the best on the others. With hundreds of pairs some look good by chance even then; a gain whose
interval holds the pass rate of unsorted parts is drawn grey.

## Command line

```bash
motionproof experiment gates EXP_001                                     # where sorting helps most
motionproof experiment gates EXP_001 --gate output_friction::0.055       # at most 0.055 N*m
motionproof experiment gates EXP_001 --gate output_friction::0.055 --check 200
motionproof experiment gates EXP_001 --gate output_friction::0.055:0.004  # the gauge is good to ± 0.004
motionproof experiment gates EXP_001 --pairs 3                           # where matching in 3 classes helps
motionproof experiment gates EXP_001 --match shaft_d,bore_d:3            # large with large
motionproof experiment gates EXP_001 --match play_1,-play_2:3            # large with small
```

A gate is `TOLERANCE:LOW:HIGH` in the unit of the tolerance; an empty side has no limit, and several
`--gate` options apply together.

What was chosen on a sample flatters itself, so check it. On the published run (1000 assemblies, 73.9 %
pass) accepting only an output friction up to 0.084 N·m, read by a gauge with *U* = 0.004 N·m, and mating
the two planet-to-ring backlashes large with small promised 83.1 % (78.2 to 87.0 %). Five checks with 100
fresh assemblies each gave 66 to 86 %, together 78.6 % (74.8 to 82.0 %): better than unsorted parts, by less
than promised, and 100 assemblies are too few to say so.

On 1,000 assemblies of the reference design (payload 0 to 0.5 kg) 78.8 % pass. Accepting only joints
with an output friction of up to 0.055 N·m uses 44 % of the parts, and 91.8 % (88.9 to 94.0 %) of the
assemblies then pass; 60 fresh ones gave 88 % (78 to 94 %). No single band that uses 80 % of the parts
gains more than 4 points here: many small contributions add up, and sorting by one of them is the
wrong tool. That is worth knowing before the inspection is bought.

REST: `POST /experiments/{id}/gates` with `gates` and `matches`,
`GET /experiments/{id}/gates/suggest?accept=0.8`, `GET /experiments/{id}/matches/suggest?classes=3`, and
`POST /experiments/{id}/optimise` with `"kind": "gates"` for fresh assemblies.

## Verification

`tests/unit/test_population.py`: with one uniform dimension and assemblies that pass below 70 % of its
zone, a gate at 80 % must give 0.7/0.8 = 87.5 %; it gives that within 1 point on 20,000 rows, the
interval covers it, and a gate on an unrelated dimension changes nothing. The accepted share is exact
for uniform and normal distributions. Fresh assemblies lie inside every band and agree with the
estimate. With an error of the gauge the accepted share, both kinds of mistakes, the pass rate and the
effective number of assemblies are compared with integrals of the normal distribution. A shaft and a bore
that are good when they differ by a third of the zone give 5/9 at random, all of them in three matched
classes, and a third mated the wrong way round.

## Limits

The error of a gauge is normal and without bias, and sorting into classes is taken to be exact. The classes
of two real lots never hold exactly as many parts; a few are left over at the end of each lot. Few
assemblies lie behind narrow gates, and below 10 the result says so.
