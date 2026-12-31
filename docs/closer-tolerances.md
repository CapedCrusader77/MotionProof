# Closer tolerances and other requirements, without simulating again

## Closer tolerances

`motionproof/statistics/tighten.py`. Which tolerance is worth paying for? The screen *Closer tolerances*
(stage Improve) lets the width of every zone be dragged and shows at once how many assemblies would pass.
Nothing is simulated for it.

The assemblies of a Monte Carlo experiment are drawn from the density *f* of today's tolerances. With closer
ones they would come from a density *g* that lies within the same zones, and an assembly *x* is
`w(x) = g(x) / f(x)` times as likely as before. Counted with that weight, the stored assemblies stand for the
new production (importance sampling):

```
P(pass | g) = sum(w_i passed_i) / sum(w_i)
```

The interval is that of `(sum w)² / sum w²` assemblies, the effective number (Kish 1965). That is the price:
closing one uniform zone to 80 % leaves 80 % of the assemblies, closing five of them leaves a third. Below 30
the screen says that the answer is weak. *Closed* means what it means in tolerance optimisation: limits and
spread shrink about the centre of the zone. Dimensions that are correlated keep their correlation.

**What every zone would gain alone** compares the same assemblies with and without their weights, so most of
the luck in the draw cancels. Its interval follows from the influence of every assembly on the difference.
With 27 dimensions one interval in twenty lies beside zero by luck, so a gain is only called sure when it
stands the test with the confidence shared among all that were tried (Bonferroni).

**Fresh assemblies** settle it: *Check with fresh assemblies* builds today's and the closer tolerances from
the same new random parts, as [design comparison](tolerance-optimisation.md) does.

On the published run (1000 assemblies, 73.9 % pass) no single zone is sure to help: many small contributions
add up. Closing output friction, the stage 2 planet-to-ring backlash and the stage 2 planet bearing clearance
all to half their width would give 75.7 % (68.8 to 81.5 %, as sure as 174 assemblies make it). 900 fresh
assemblies gave 76.8 % (73.9 to 79.4 %). That is little for three expensive tolerances, and good to know before
they are ordered.

```bash
motionproof experiment tighter EXP_001                                # what each zone would gain, closed to 80 %
motionproof experiment tighter EXP_001 --scale output_friction=0.5    # this one closed to half
```

REST: `POST /experiments/{id}/tighter` with `scales`, `GET /experiments/{id}/tighter/rank?factor=0.8`.

**Limits.** Only closer zones: nothing was simulated outside today's, so wider ones have to be. Uniform, normal
and cut normal distributions. A zone closed so far that hardly any assembly is left needs fresh ones.

`tests/unit/test_tighten.py`: a uniform and a normal zone by formula, with the effective number; two
correlated dimensions of different kinds against 400,000 new draws; over 300 made-up experiments the intervals
hold the true pass rate and the true gain at least 92 % of the time; and among 30 dimensions without any
influence hardly ever is one called sure.

## Other requirements

What a requirement judges is stored with every assembly. *Other requirements* on the Robustness screen changes
limits, adds a requirement on any stored result or drops one, and makes a second experiment with the same
assemblies. The first one stays as it is, and [before and after](comparing-experiments.md) compares the two.

```bash
motionproof experiment judge EXP_001 --limit lost_motion=0.005 --require "ee_error_max<=0.003"
```

Limits are in SI units here. An assembly whose parts do not go together fails whatever is required of it. REST:
`POST /experiments/{id}/judge` with `constraints`. `tests/integration/test_other_requirements.py` compares the
result with a run that was made with these requirements from the start.
