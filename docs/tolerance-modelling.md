# Tolerance modelling

Every tolerance has: id, component, feature, parameter, characteristic, category, nominal, upper
and lower deviation, unit, datum, distribution, correlation group, source, confidence
(`specified`, `measured`, `estimated`, `assumed`) and verification status.

**Distributions:** uniform, normal, truncated normal, log-normal, discrete, empirical
(resampled measurements). All are sampled through their quantile function.

**Out-of-spec parts are simulated, not discarded.** If a distribution extends beyond the limits,
those scenarios are flagged `out_of_spec` and still evaluated.

**Nominal assembly:** uses the nominal size when it lies inside the limits, otherwise the middle
of the zone (an 8 g6 shaft is never exactly 8.000 mm).

**Correlation:** pairwise coefficients applied through a Gaussian copula; the coefficient is the
correlation of the normal scores. Each pair records whether it is measured or assumed.
Inconsistent sets of coefficients are rejected. Nothing is correlated unless you say so.

**Geometric tolerances (scoped):** position as x and y deviations sharing a `zone_group`
(checked against a circular zone), runout as a total indicator reading plus a phase, and
perpendicularity/parallelism/angularity as an angle. Flatness and circularity are stored but
have no propagation model, and the validation panel says so.

**Capability:** with process mean and standard deviation, Cp and Cpk are reported with warnings
for assumed data, fewer than 30 measurements and Cpk below 1.0 or 1.33. The indices assume a
stable normal process.

**Drives:** a tolerance can act on a parameter of a drive: backlash, stiffness, friction, lead error,
axis tilt and others. *For several joints* on the Tolerances screen gives the drives of a robot the same
tolerance in one step, each joint its own. Backlash is usually quoted in arcmin; rad, mrad, deg and
arcsec work too.

A tolerance only affects results if it is bound to a fit, a gear stage or an effect; unbound
tolerances are flagged.

## Out to a spreadsheet and back

*As a table* on the Tolerances screen saves all tolerances as CSV, one row each, and reads such a table
back (`motionproof/tolerances/table.py`). On the command line:

```bash
motionproof tolerance export model.yaml -o tolerances.csv
```

```bash
motionproof tolerance import model.yaml tolerances.csv --dry-run
```

* A row whose `id` exists changes that tolerance. An empty cell or a missing column leaves the value
  alone, so a table with only `id, upper, lower` is enough to change limits. A new `id` adds a tolerance
  and has to be complete. Nothing is ever deleted.
* What is simulated is the distribution, not the limits. When a row has new limits and its distribution
  was not edited, the distribution moves and stretches with the zone, and the preview says so. A tighter
  tolerance would otherwise change nothing. Distributions that a table cannot hold (discrete values,
  measured samples, log-normal) stay as they were, which is said too.
* Every change is shown before it is written, and every problem is named by its line. While there is one,
  nothing is written.
* Decimal commas with semicolons between the cells are read, as spreadsheets of many countries write them.
