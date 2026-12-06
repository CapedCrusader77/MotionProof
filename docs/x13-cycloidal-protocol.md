# X13 protocol: cycloidal-drive transmission error (draft, not yet committed)

Status: **DRAFT.** Nothing here has been run. Once reviewed, commit this file alone, before
any data file is opened. A changed criterion after that is a new protocol ID (X13-v2), and the
old record stays.

## What was seen before this draft

Honest disclosure, so the "blind" label means what it says:

* The DaRUS record DARUS-4454 was downloaded in full and checked against the publisher's MD5
  sums. **No data file was opened.** Not a single transmission-error value has been read.
* Seen: the record description, the licence, the 245 file names (each encodes the operating
  point as load torque, input speed and lubricant temperature), the file sizes, and the title
  of the supplementary paper.
* Download came before this protocol was committed. The X8 and X12 rule was "protocol first,
  download second"; this one is "protocol first, open second". Read it as slightly weaker.
* The model form is taken from X1 v4 and X8 on a different Stäubli gearbox from the same
  research group, with load and temperature terms added. Those two terms are new here and are
  fixed below before any value is read.

## Data

| | |
|---|---|
| Record | DARUS-4454, v1, 2025: Bauer, "Replication Data for: Modeling Load-, Velocity-, and Temperature-Dependent Transmission Errors of Cycloidal Drives for Industrial Robots Using Fourier Series" |
| DOI | 10.18419/DARUS-4454 |
| Licence | CC BY 4.0 |
| Paper | C. Bauer, V. Kamm, M. Dzubba, L. Steinle, A. Lechler, A. Verl, IEEE ICIT 2025, doi 10.1109/ICIT63637.2025.10965256 |
| Files | 243 data files (224 identification, 19 validation) plus 2 MATLAB scripts; 1.48 GB |
| Columns | input-side position theta (rad), transmission error theta_TE (rad), one file per measurement |
| Operating point | file name: `tau_load` (N·m), `theta_dot` (rad/s, input side), `T` (°C, lubricant) |
| Stored | `external_data/stuttgart-cycloid/raw/` (git-ignored; never modified) |

Identification files cover load −1000 to +1000 N·m (0, ±333, ±500, ±1000), speeds ±0.0436,
±0.0873, ±0.1309, ±0.1745 rad/s, and temperatures from about 26 to 52 °C. The 19 validation
files are off that grid (for example load ±125, 188, ±250, ±313, ±375, 625, 688, ±750, ±813,
875 N·m; speeds 0.0109 to 0.1636 rad/s; 22 to 48 °C). So the published split tests
**interpolation to operating points the model has never seen**, which is the claim the paper
makes. That is the split used here. It is disjoint by file.

## Question

Does the MotionProof drive-model structure (a periodic transmission-error term, a dead band, and
windup of a finite-stiffness drive under load and viscous friction) predict a cycloidal drive's
transmission error at unseen load, speed and temperature?

Scope: **a cycloidal reducer on a test stand.** It says nothing about the reference planetary
gearbox, about backlash as such (transmission error is wider than backlash), or about the link
from part tolerances to motion error. Only the drive-train components are tested.

## Quantity

theta_TE (rad), as published, at every published sample. Input-side position theta is the
abscissa. Recordings are used whole; the unit in the file name is taken as the unit of the
operating point (N·m, rad/s, °C). Any unit that cannot be confirmed from the record or the
paper's text is reported in the run's transformations, as for X1.

## Split

* **Identification:** all files in `identification/`.
* **Validation:** all files in `validation/` (published split, 19 whole recordings).
* **Unused:** none. The two `.m` scripts are read for the file format only, as in X1.
* `check_disjoint` must pass: no file appears in both sets.

## Models

Write `u = theta`, `w = theta_dot`, `L = tau_load / 1000` (N·m / 1000), `Tc = T − 40` (°C).

**B0 (baseline):** constant theta_TE equal to the identification mean.

**B1 (static baseline, to show the periodic part earns its place):**
`c0 + c1 L + c2 Tc + (b/2) sign(w) + v w`, fitted by least squares on identification files. The
last three terms are the dead band and the viscous windup of X1 v4; `c1 L` is windup under load
(torque over stiffness); `c2 Tc` is thermal drift of the mean.

**M (model under test):** B1 plus a periodic term whose amplitude depends on load:

`sum_k [ (a_k + a'_k L) sin(k u) + (c_k + c'_k L) cos(k u) ]`

* Orders `k` are integer cycles per input revolution, **1 to 120**.
* Selection, from identification files only: resample each file to a uniform grid of step
  1e-3 rad over its own span (linear interpolation, no extrapolation), subtract the B1 fit,
  average the amplitude spectra of all files with `|tau_load| ≤ 0.1` N·m, keep the **30
  orders with the largest mean amplitude** that complete at least 2 full periods over the
  shortest identification recording (as X1 v2).
* If fewer than 30 orders qualify, use all that do and say so in the record.
* Fit: ordinary least squares on identification files. All files weighted equally per file (each
  file's residual sum is divided by its sample count).
* Periodic terms for the negative-speed files use the same `k`, with `u` the measured
  position; no per-direction parameters.

## Metrics

Per validation file `f`: `r_M(f) = RMSE(M)`, `r_B0(f)`, `r_B1(f)`. Reported also: bias, MAE,
maximum error, R², and the errors grouped by load, speed and temperature band, to show where it
works and where not.

## Acceptance (fixed now)

All of:

1. **Against the constant:** mean over the 19 validation files of `r_M / r_B0` ≤ **0.5**.
2. **No bad file:** every one of the 19 files has `r_M / r_B0` ≤ **0.8**.
3. **Periodic part earns its place:** mean over the 19 files of `r_M / r_B1` ≤ **0.8**.
4. **No overfit:** the mean over the 19 validation files of `r_M` is ≤ **1.5×** the mean over
   the 224 identification files of the RMSE of M (equal weight per file in both means).

Pass only if 1 to 4 all hold. A pass on 1 and 2 with 3 failing means the dead band, load and
temperature terms explain the data and the periodic term is not needed: that is reported as
**FAIL** for the periodic part, with the numbers.

Failure modes are recorded as they come: FAIL, INCOMPATIBLE DATA (units or columns differ from
the record description) or INSUFFICIENT DATA. No parameter bound is hidden: parameters at a
bound are listed, as in X11 and X12.

## What a pass and a fail would mean

* **Pass:** the transmission-error structure, with windup under load, predicts a second
  gearbox family (cycloidal) at unseen operating points. Evidence for the drive model, not for
  the tolerance-to-motion step.
* **Fail on criterion 3:** the periodic term is not what carries predictions on this drive.
* **Fail on 1 or 2:** the model form does not transfer to cycloidal drives; revise with a
  new protocol ID, not by editing this one.

## Code and reproduce (to be written after this protocol is committed)

* Adapter `stuttgart-cycloid` in `motionproof/external_validation/adapters/`, importing the
  DaRUS files with MD5 verification (as `stuttgart-te`).
* Protocol entry `cycloidal-te` in `experiments/protocols.py`, benchmark `X13`.
* `motionproof external import stuttgart-cycloid`
* `motionproof external validate cycloidal-te`
