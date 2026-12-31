# What to expect of a batch, what to promise, and how many assemblies to simulate

`motionproof/statistics/batch.py`. A pass rate of 74 % belongs to endless production. Somebody who builds
twenty machines wants to know how many of the twenty will miss a requirement, and how many to build to have
twenty good ones. The panel *If you build some of them* on the Robustness screen answers both.

## Method

Two things make the number uncertain: the pass rate is only known from the `n` assemblies that were
simulated, and twenty machines are a small draw from it. With `k` of `n` passing and the Jeffreys prior,
both are in one distribution:

```
p | data                     ~ Beta(k + 1/2, n - k + 1/2)
good machines of m | data    ~ BetaBinomial(m, k + 1/2, n - k + 1/2)
```

The interval of the failures runs from its 2.5 % to its 97.5 % quantile. The number to build is the
smallest `m` that gives the wanted number of good machines with 95 % probability.

With 739 of 1000 assemblies passing, as in the published run, 2 to 9 of 20 machines will miss a
requirement, and it takes 33 to have 20 good ones.

## What you could promise

A data sheet says "better than 2.4 mm". `motionproof/statistics/promise.py` reads such a promise from the
sorted results, without assuming a distribution. The *r*-th smallest of *n* independent values lies above the
*p* quantile of the population with probability `P(Binomial(n, p) ≤ r − 1)`; the smallest *r* for which that
reaches 95 % gives the value that a share *p* of all machines will keep, with 95 % confidence (Wilks 1941, the
one-sided limit of ISO 16269-6). It is a little worse than the *p* quantile of the assemblies: that is the
price of having simulated only so many. An assembly that cannot be simulated counts as the worst value.

A promise takes a minimum of assemblies, `ln(0.05) / ln(p)`: 59 for 95 % of the machines, 299 for 99 %, 2995
for 99.9 %. With fewer the screen says how many are missing instead of giving a value.

## More assemblies for an experiment

*Make it more certain* on the same screen, or *More assemblies* in the menu of an experiment, says how many
assemblies the wanted precision takes and simulates only those that are missing. A random sequence with the
same seed starts with the same draws, so the assemblies there are become the first ones of a second, longer
experiment; the first one stays as it is. The results are taken over only when that is really so:

* the first rows of the new design must equal the old ones exactly (a Latin hypercube is laid out anew for
  every size and is refused),
* the model must be the one of the first experiment,
* two stored assemblies are simulated again and must give what is stored. Another version of MotionProof or
  MuJoCo may not.

## Command line

```bash
motionproof experiment batch EXP_001 20 --good 20    # how many of 20 fail; how many to build for 20
motionproof experiment promise EXP_001 --share 99    # what 99 % of all machines will keep
motionproof experiment extend EXP_001 1000           # 1000 in all, keeping those that are there
motionproof experiment extend EXP_001 --within 2     # as many as it takes for ± 2 points
```

REST: `GET /experiments/{id}/batch?size=20&good=20`, `GET /experiments/{id}/promise?share=0.99`, `POST /experiments/{id}/extend` with `samples`.

## Verification

`tests/unit/test_batch.py`: one and two machines by hand; the binomial for many assemblies; over 3000 made-up
experiments each at pass rates of 50, 74 and 95 %, the interval holds the true number of failures in at least
95 % of the cases; the number to build against 400,000 drawn batches.
`tests/unit/test_promise.py`: the published sample sizes (59, 90, 299; the second and third largest value
from 93 and 124 on), and over 3000 made-up experiments each the promise holds in at least 95 % of them.
`tests/integration/test_study_management.py`: a run of 12 assemblies extended to 20 is identical to a run of
20, and results that do not reproduce are refused.

## Limits

The machines are taken to be independent of each other. Parts of one lot share its errors, so real batches
scatter more; [manufacturing process models](manufacturing-process-models.md) describe that. The forecast is
as good as the tolerances and the model behind it.
