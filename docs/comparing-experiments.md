# One experiment against another

`motionproof/statistics/versus.py`. You changed a tolerance, a drive or a part and ran the experiment
again. Did it help, how sure is that, and what exactly was changed? The screen *Before and after* (stage
Results) puts two finished experiments of a project side by side. Nothing is simulated for it.

Both are judged by the requirements of the later one, from the metrics that are stored with every
assembly. Two experiments whose tasks give different results cannot be compared, and that is said.

## How sure the difference is

**The same assemblies.** Two Monte Carlo experiments with the same seed and the same list of dimensions
build assembly *i* from the same random numbers, whatever its tolerances are. Each assembly is then
compared with itself: how many pass now that failed, how many fail now that passed. The interval of the
difference is Newcombe's for paired shares (1998, method 10), and an exact sign test says how often luck
alone would give so uneven a count. Luck in the draw hits both alike and drops out, so far fewer
assemblies are needed to see a change. With different sample sizes the assemblies that both have are
compared, and the page says how many.

**Independent assemblies.** With another seed, or other dimensions, the interval is Newcombe's for two
independent shares, built from the two Wilson intervals.

**Other designs.** The rows of Latin hypercube, Sobol, boundary and corner designs depend on each other:
the shares are given without an interval.

When the interval holds zero, the headline says that the change may be chance.

## What was changed

The list below the figures names every difference between the two set-ups: tolerances with their limits
and distributions, drives, gear stages, fits, held joints, the reported point, the task, what varies in
operation, and the requirements. If the list is longer than you remember, the comparison answers another
question than you think.

## Example

The reference design in the published run (1000 assemblies, seed 42), and the same run with matched C2
bearings, the recommendation of [parts choice](parts-choice.md): 98.3 % pass instead of 73.9 %. Of the
1000 assemblies 245 pass now that failed and one fails now that passed. The change is +24.4 points, with
95 % confidence between +21.8 and +27.2.

```bash
motionproof experiment versus EXP_002 EXP_003
```

REST: `GET /experiments/{id}/versus/{before}`. Python: `compare(before, after)`.

## Verification

`tests/unit/test_versus.py`: the independent interval gives the published examples (56 of 70 against 48
of 80, and 9 of 10 against 3 of 10); the paired interval held the true difference in 94 to 98 of 100
simulated samples and was narrower than the independent one in all of them; an arm on one gearbox whose
backlash zone shrinks to five eighths changes exactly the verdicts that a calculation by hand says.
