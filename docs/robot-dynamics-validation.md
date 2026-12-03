# Robot dynamics and friction validation (X2, X3, X4)

Each external system is a separate model and validation case. None is treated as equivalent
to the MotionProof reference gearbox.

## X2. Unitree H1 elbow on the Anchor-Lab test stand

* Quantity: `elbow_tau`, the actuator's torque estimate (N·m). It is not a load-cell
  measurement, so the comparison tests the model against the actuator's own torque estimate.
* Signals: `elbow_q`, `elbow_dq`, `elbow_tau`, interpolated onto a common uniform 2 ms grid
  inside their shared time span. `ddq` is the Savitzky–Golay derivative of `dq` (21 samples,
  cubic); 25 samples are trimmed at each end.
* Baseline B0: `τ = J q̈ + g1 sin q + g2 cos q + τ0` (rigid joint, no friction).
* Model: B0 + `c q̇ + F_c tanh(q̇ / 0.02 rad/s)`, MotionProof's viscous damping and Coulomb
  friction (MuJoCo `frictionloss`).
* Split: stand positions 8, 9, 10 for identification; position 11 for validation. Whole trials.
* Acceptance: validation RMSE(model) ≤ 0.8 × RMSE(B0) and NRMSE(model) ≤ 0.35.
* Identifiability: scaled condition number, standard errors and parameter pairs with
  |correlation| > 0.95 are reported. Standard errors are optimistic for correlated residuals.

## X3. SO-101 elbow, simulated response to the recorded command

* Quantity: `elbow/actual_q` (rad) at its own sample instants.
* Excitation: the recorded `elbow/command_q`, held between its samples (zero-order hold, about
  29 ms).
* Model, simulated at 1 ms: a second-order position loop (natural frequency ωn, damping ζ)
  with a velocity limit `vmax`, driving the joint through a dead band of width `b` (the
  MotionProof backlash model), plus a constant offset. Parameters are fitted by nonlinear least
  squares on the identification trial only.
* Baseline B0: actual = held command + constant offset.
* Split: train trial `single-joint-elbow` for identification. Validation: every heldout trial
  whose elbow command spans at least 0.1 rad; the others are listed as unused.
* Acceptance: pooled validation RMSE(model) ≤ 0.6 × RMSE(B0).

* Blind follow-up X10 (`so101-joints`, committed in c198a7d before the identification trials
  were downloaded): the same model, unchanged, on the base rotation, wrist pitch and wrist roll,
  each fitted on its own single-joint train trial and validated on the heldout trials that
  move it. PASS: 0.273×, 0.349×, 0.107× baseline; fitted dead bands 0.024, 0.020, 0.012 rad.

* Blind follow-up X11 v1 (`g1-arm-servo`, committed in 4c15035 before any G1 file was
  downloaded): the same model on another robot, the Unitree G1 arm. Per joint (elbow, shoulder
  pitch, roll, yaw) it is fitted on the multisine trial in the neutral pose and simulated on the
  other 20 single-joint trials (seven excitations, three poses). FAIL: elbow 0.24×, shoulder
  roll 0.52×, shoulder yaw 0.48× pass; shoulder pitch 0.67× does not. No parameter at a bound.
  Shoulder pitch fits its identification trial to 7 mrad but validates at 84 mrad: in the
  neutral pose the chirp trial gives 0.19× baseline, in the two other poses 0.76× and 0.54×,
  and on the bookend trials the model is worse than the baseline. The joint that carries the
  arm's weight changes its tracking with pose, which a single-joint servo model without gravity
  does not represent.

* X11 v2 (`g1-arm-servo-v2`, **not blind**, written after v1): the set point is shifted by the
  gravity sag, `Σ a_k sin φ_k + b_k cos φ_k` over the links the joint carries in its planar
  chain (shoulder pitch → elbow; shoulder roll), with φ_k the cumulative commanded chain angle.
  A pose-dependent term cannot be identified in one pose, so v2 identifies on the multisine
  trials of all three poses and validates on the other 18 trials per joint. PASS: elbow
  0.22×, shoulder pitch 0.49×, roll 0.47×, yaw 0.45×. The same split without the sag gives
  shoulder pitch 0.63×: the new split alone does not make it pass.

* Blind test X12 (`g1-leg-servo`, committed in d79dd36 before any G1 leg file was downloaded):
  X11 v2 unchanged on six leg joints (chains hip pitch → knee → ankle pitch; hip roll → ankle
  roll; hip yaw without sag). PASS on all six: hip pitch 0.32×, hip roll 0.42×, hip yaw 0.50×,
  knee 0.23×, ankle pitch 0.21×, ankle roll 0.25×. Without the sag term, hip pitch, which
  carries the whole leg, gives 0.78× and would fail.

## X4. KUKA KR300 R2500 ultra SE, per-axis inverse dynamics

* Quantity: motor torque of each axis (N·m), on the benchmark's test set.
* Model per axis: the X2 model applied to that axis alone. Coupling between axes,
  pose-dependent inertia, Coriolis terms and the axis-2 hydraulic counterbalance are **not**
  modelled. MotionProof has no multibody model of this robot, so X4 measures only what a
  single-joint drive model can explain.
* Baseline B0 per axis: without the friction terms.
* Split: benchmark training and test sets, unchanged.
* Acceptance: every axis, test RMSE(model) ≤ 0.8 × RMSE(B0).
* v1 (`kuka-inverse`) FAILED: A1, A4, A6 passed; A2 0.93×, A3 0.85×, A5 0.91×. Each axis saw
  gravity through its own angle only, while the arm's weight acts through q2 + q3.
* v2 (`kuka-inverse-v2`, current, **not blind**: written after v1 ran) adds multibody gravity
  columns to the model: sin, cos(q2 + q3) on A2 and A3; on A5, sin and cos q5 times each of
  sin q23 cos q4, cos q23 cos q4, sin q23, cos q23. B0, split and acceptance are unchanged. Two
  A5 forms were tried against the test set (q2 + q3 + q5 alone gave 0.84×, the wrist form
  0.67×); this selection is part of why v2 is not blind. Result: PASS, all axes 0.66–0.80×.
  Friction alone, model against the same coupled gravity without friction: 0.69–0.88×, so
  friction by itself clears 0.8× on A1, A4 and A6 only. Pose-dependent inertia,
  Coriolis terms and the A2 counterbalance are still not modelled.
* Blind follow-up X9 (`nist-dynamics`, UR5, committed in 99d4c20 before any fit): the same
  idea applied to the UR5 joint currents, with column sets fixed from the UR5 kinematics and
  payload terms in both baseline and model. FAIL: J1–J5 pass (0.32–0.79×), J6 0.98×. On the UR5,
  friction carries most of the gain (0.35–0.66× alone on J1–J4); coupled gravity adds to it on
  J2–J5. See `position-accuracy-validation.md` for the same dataset's position data (X5).
* The benchmark publishes its own baseline and figures of merit. They are not reproduced here,
  and the RMSE values here are not claimed to be comparable with them.

## Reproduce

```bash
uv run motionproof external import anchor-lab
```

```bash
uv run motionproof external validate h1-friction
```

```bash
uv run motionproof external validate so101-tracking
```

```bash
uv run motionproof external import kuka-kr300
```

```bash
uv run motionproof external validate kuka-inverse-v2
```

Results: `EXTERNAL_VALIDATION_RESULTS.md`.
