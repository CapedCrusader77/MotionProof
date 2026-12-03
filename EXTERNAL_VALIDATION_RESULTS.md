# External validation results

Generated 2026-12-03T12:31:00+00:00 with MotionProof 0.4.0 (adapter 1.0.0) on Windows-11-10.0.26300-SP0, by `uv run motionproof external benchmark`.

Every number below comes from these runs on **public experimental data of other robots**. They show how well MotionProof's model components reproduce measured behaviour of those systems on trials that were not used for fitting. They are not measurements of the MotionProof reference gearbox and do not validate it; project-specific physical validation (benchmark J) is still NOT RUN.

Acceptance criteria were committed before the first run (`motionproof/external_validation/experiments/protocols.py`), except for X7: it was written after its published value was known, and only its tolerance model was fixed beforehand. X7 compares with one published number, not with measurement series. X1 (transmission-error-v4), X4 (kuka-inverse-v2) and X5 (nist-tracking-v2) are revisions written after their earlier versions had run and failed: each adds one physical effect the earlier residuals showed to be missing, with data split and acceptance unchanged. They are not blind; the earlier runs are listed under superseded protocols. X8 is a blind test of the X1 revision: its protocol was committed (40d911f) before any axis 1 file was downloaded. X9 is a blind test of the X4 revision on a second robot (UR5), committed (99d4c20) before any model was fitted to its joint currents. X10 is a blind test of the X3 servo model on three other SO-101 joints, committed (c198a7d) before their identification trials were downloaded. X11 v1, a blind test of the same servo model on the Unitree G1 arm (committed in 4c15035 before any G1 file was downloaded), failed on the shoulder pitch; X11 (v2) adds gravity sag and is not blind. X12 is a blind test of X11 v2 on the G1 legs, committed (d79dd36) before any leg file was downloaded.

| ID | Validation | System | Status | Headline | Run |
|---|---|---|---|---|---|
| X1 | Gearbox transmission error, Staubli TX2-40 axes 2 and 3 (speed holdout, viscous windup; not blind) | Staubli TX2-40 gearboxes on an experimental setup | **PASS** | axis_2 PASS (0.04); axis_3 PASS (0.28) | VALIDATION_082 |
| X8 | Gearbox transmission error, Staubli TX2-40 axis 1 (blind test of the X1 v4 model) | Staubli TX2-40 gearbox, axis 1, on an experimental setup | **PASS** | axis_1 PASS (0.22) | VALIDATION_083 |
| X2 | Joint friction and dynamics, Unitree H1 elbow test stand | Unitree H1 elbow actuator on the Anchor-Lab test stand | **FAIL** | validation RMSE model/baseline 0.990 | VALIDATION_084 |
| X3 | Simulated joint response to the recorded command, SO-101 elbow servo | SO-101 arm, elbow joint (Feetech servo) | **PASS** | validation RMSE model/baseline 0.317 | VALIDATION_085 |
| X10 | Simulated joint response, SO-101 rotation, wrist pitch and wrist roll (blind test of the X3 servo model) | SO-101 arm, base rotation, wrist pitch and wrist roll (Feetech servos) | **PASS** | rotation PASS (0.27); wrist_pitch PASS (0.35); wrist_roll PASS (0.11) | VALIDATION_086 |
| X11 | Simulated joint response, Unitree G1 arm single-joint trials (servo model plus gravity sag; not blind) | Unitree G1 humanoid arm: elbow, shoulder pitch, shoulder roll, shoulder yaw | **PASS** | elbow PASS (0.22); shoulder-pitch PASS (0.49); shoulder-roll PASS (0.47); shoulder-yaw PASS (0.45) | VALIDATION_087 |
| X12 | Simulated joint response, Unitree G1 leg single-joint trials (blind test of the X11 v2 servo-plus-gravity model) | Unitree G1 humanoid leg: hip pitch, hip roll, hip yaw, knee, ankle pitch, ankle roll | **PASS** | hip-pitch PASS (0.32); hip-roll PASS (0.42); hip-yaw PASS (0.50); knee PASS (0.23); ankle-pitch PASS (0.20); ankle-roll PASS (0.25) | VALIDATION_088 |
| X4 | Inverse dynamics per axis, KUKA KR300 R2500 ultra SE (coupled gravity; not blind) | KUKA KR300 R2500 ultra SE (6 axes) | **PASS** | A1 PASS (0.71); A2 PASS (0.66); A3 PASS (0.70); A4 PASS (0.80); A5 PASS (0.67); A6 PASS (0.69) | VALIDATION_089 |
| X9 | Joint current per axis, UR5 (blind test of the multibody-gravity model) | Universal Robots UR5 | **FAIL** | J1 PASS (0.35); J2 PASS (0.37); J3 PASS (0.32); J4 PASS (0.49); J5 PASS (0.78); J6 FAIL (0.98) | VALIDATION_090 |
| X5 | Joint position error under speed, payload and temperature, UR5 (position-loop acceleration lag; not blind) | Universal Robots UR5 | **FAIL** | J1 PASS (0.73); J2 FAIL (0.86); J3 PASS (0.80); J4 PASS (0.79); J5 FAIL (0.97); J6 FAIL (1.00) | VALIDATION_091 |
| X6 | TCP accuracy degradation, UR5 | Universal Robots UR5 | **INSUFFICIENT DATA** | the dataset publishes measured TCP deviation for 6 positions only, without the run, condition or trajectory they belong to; a TCP accuracy or degradation prediction cannot be compared with it | VALIDATION_092 |
| X7 | No-load backlash of a 3D-printed planetary gearbox, COMPAct SSPG 7.2:1 (not blind) | COMPAct SSPG 7.2:1, printed PLA planetary actuator | **FAIL** | published 10.3 mrad; predicted 5 to 95 % 1.4 to 5.5 mrad (median 3.4); print files alone 0.58 mrad | VALIDATION_093 |

## X1. Gearbox transmission error, Staubli TX2-40 axes 2 and 3 (speed holdout, viscous windup; not blind)

- Status: **PASS**
- Quantity: theta_TE (rad) without compensation, at every published sample
- Baseline: B0: constant transmission error equal to the identification mean, per axis
- Model: as transmission-error-v3 plus w x q_set_dot: windup of the gearbox stiffness under viscous friction torque (w = c / k)
- Acceptance: as transmission-error-v3: per axis validation RMSE(model) <= 0.5 x validation RMSE(B0) and <= 1.5 x identification RMSE(model); both axes
- Identification: as transmission-error-v3 (even-rank velocity setpoints)
- Validation: as transmission-error-v3 (odd-rank velocity setpoints, whole recordings)
- Not blind: written after transmission-error-v3 (axis 3 FAIL); the windup term was chosen from the v3 residuals, which fall linearly with the velocity setpoint.
- Fitted windup w (rad per rad/s): axis_2 -8.28e-03; axis_3 -5.63e-03.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| axis_2 | PASS | 0.0003775 | 0.01024 | 0.037 | 0.037 |
| axis_3 | PASS | 0.0004342 | 0.001545 | 0.281 | 0.281 |

- Data: C. J. E. Bauer et al., "Replication Data for: Transmission Error Compensation for Industrial Robots Using Fourier Series", DaRUS, V1, 2026, doi:10.18419/DARUS-5760 (CC BY 4.0). Supplement to C. Bauer, S. Nowinski, V. Kamm, L. Steinle, A. Lechler, A. Verl, "Transmission Error Compensation for Industrial Robots Using Fourier Series", MHI 2026.
- Licence: CC BY 4.0
- Report: `external_data/runs/VALIDATION_082/report.md`; reproduce: `motionproof external validate transmission-error-v4`

## X8. Gearbox transmission error, Staubli TX2-40 axis 1 (blind test of the X1 v4 model)

- Status: **PASS**
- Quantity: theta_TE (rad) without compensation, at every published sample
- Baseline: B0: constant transmission error equal to the identification mean
- Model: transmission-error-v4 unchanged: c0 + (b/2) sign(q_set_dot) + w q_set_dot + the 30 largest identifiable orders (>= 2 periods over the shortest identification recording), fitted on axis 1 identification files only
- Acceptance: validation RMSE(model) <= 0.5 x validation RMSE(B0) and validation RMSE(model) <= 1.5 x identification RMSE(model)
- Identification: identification/axis_1 files whose velocity setpoint has an even rank when the setpoints of each sign are sorted by magnitude
- Validation: identification/axis_1 files with odd rank (whole recordings)
- Blind: protocol committed before any axis 1 file was downloaded; the model form was chosen on axes 2 and 3 only.
- Fitted windup w (rad per rad/s): axis_1 -7.90e-03.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| axis_1 | PASS | 0.0004987 | 0.002236 | 0.223 | 0.223 |

- Data: C. J. E. Bauer et al., "Replication Data for: Transmission Error Compensation for Industrial Robots Using Fourier Series", DaRUS, V1, 2026, doi:10.18419/DARUS-5760 (CC BY 4.0). Supplement to C. Bauer, S. Nowinski, V. Kamm, L. Steinle, A. Lechler, A. Verl, "Transmission Error Compensation for Industrial Robots Using Fourier Series", MHI 2026.
- Licence: CC BY 4.0
- Report: `external_data/runs/VALIDATION_083/report.md`; reproduce: `motionproof external validate transmission-error-axis1`

## X2. Joint friction and dynamics, Unitree H1 elbow test stand

- Status: **FAIL**
- Quantity: elbow_tau (actuator torque estimate, N*m), on a uniform 2 ms grid
- Baseline: B0: rigid joint without friction, tau = J ddq + g1 sin q + g2 cos q + tau0
- Model: MotionProof joint friction: B0 + c dq + Fc tanh(dq / 0.02 rad/s) (viscous damping plus smoothed Coulomb friction, as the drive model's damping and frictionloss)
- Acceptance: validation RMSE(model) <= 0.8 x validation RMSE(B0) and validation NRMSE(model) <= 0.35
- Identification: 36 sine trials (0.5/1.0/1.5 Hz x small/medium/large) at stand positions 8, 9 and 10
- Validation: the 12 sine trials at stand position 11 (whole trials, never mixed)

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| all | FAIL | 3.027 | 3.057 | 0.990 | 0.877 |

- Data: NVIDIA Robotics, "Anchor-Lab Dataset", v1.0, Hugging Face, June 2026, https://huggingface.co/datasets/nvidia/Anchor-Lab (Apache License 2.0).
- Licence: Apache-2.0
- Report: `external_data/runs/VALIDATION_084/report.md`; reproduce: `motionproof external validate h1-friction`

## X3. Simulated joint response to the recorded command, SO-101 elbow servo

- Status: **PASS**
- Quantity: elbow/actual_q (rad) at its own sample instants
- Baseline: B0: actual = command held between samples (zero-order hold) + constant offset fitted on identification
- Model: MotionProof drive response: second-order position loop (wn, zeta) with velocity limit vmax driving the joint through a dead band b (the drive model's backlash), plus offset; simulated at 1 ms from the recorded command
- Acceptance: pooled validation RMSE(model) <= 0.6 x pooled validation RMSE(B0)
- Identification: trial so101-sysid-50motion-train-single-joint-elbow
- Validation: every heldout trial in which the elbow command spans >= 0.1 rad

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| all | PASS | 0.01019 | 0.03209 | 0.317 | 0.094 |

- Data: NVIDIA Robotics, "Anchor-Lab Dataset", v1.0, Hugging Face, June 2026, https://huggingface.co/datasets/nvidia/Anchor-Lab (Apache License 2.0).
- Licence: Apache-2.0
- Report: `external_data/runs/VALIDATION_085/report.md`; reproduce: `motionproof external validate so101-tracking`

## X10. Simulated joint response, SO-101 rotation, wrist pitch and wrist roll (blind test of the X3 servo model)

- Status: **PASS**
- Quantity: <joint>/actual_q (rad) at its own sample instants
- Baseline: B0 per joint: actual = command held between samples + constant offset fitted on identification (as X3)
- Model: X3 unchanged: second-order position loop (wn, zeta) with velocity limit vmax through a dead band b, plus offset; fitted per joint on its identification trial
- Acceptance: per joint: pooled validation RMSE(model) <= 0.6 x pooled validation RMSE(B0); X10 passes if every joint with at least one validation trial passes and at least one joint has one
- Identification: per joint, the train trial single-joint-rotation, single-joint-wrist-pitch or single-joint-wrist-roll
- Validation: per joint, every heldout trial in which that joint's command spans >= 0.1 rad
- Blind: protocol committed before the single-joint identification trials of these joints were downloaded and before any fit to them; the model is X3's, unchanged.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| rotation | PASS | 0.005052 | 0.01849 | 0.273 | 0.033 |
| wrist_pitch | PASS | 0.007555 | 0.02165 | 0.349 | 0.062 |
| wrist_roll | PASS | 0.002319 | 0.02166 | 0.107 | 0.021 |

- Data: NVIDIA Robotics, "Anchor-Lab Dataset", v1.0, Hugging Face, June 2026, https://huggingface.co/datasets/nvidia/Anchor-Lab (Apache License 2.0).
- Licence: Apache-2.0
- Report: `external_data/runs/VALIDATION_086/report.md`; reproduce: `motionproof external validate so101-joints`

## X11. Simulated joint response, Unitree G1 arm single-joint trials (servo model plus gravity sag; not blind)

- Status: **PASS**
- Quantity: as g1-arm-servo
- Baseline: B0 per joint: q = command held + constant offset fitted on identification (unchanged)
- Model: X3 servo model with the set point shifted by the gravity sag: sum over the links the joint carries in its planar chain (shoulder pitch -> elbow; shoulder roll) of a_k sin(phi_k) + b_k cos(phi_k), phi_k the cumulative commanded chain angle from the chain root to link k. Joints in no chain (shoulder yaw) get no sag. Cross-plane coupling (roll on the pitch plane) is NOT modelled
- Acceptance: per joint: pooled validation RMSE(model) <= 0.6 x pooled validation RMSE(B0) (unchanged); every joint with a validation trial must pass
- Identification: per joint, its multisine trials in poses a, b and c
- Validation: per joint, its other 18 trials whose excited joint is the identification trials' and whose command spans >= 0.1 rad
- Not blind: written after g1-arm-servo (v1) failed on the shoulder pitch, whose tracking error changed with pose. Adds the gravity sag and identifies on the multisine trials of all three poses; B0 and threshold unchanged. diagnostic_without_sag gives the same split without the sag term.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| elbow | PASS | 0.01795 | 0.08098 | 0.222 | 0.024 |
| shoulder-pitch | PASS | 0.06312 | 0.1299 | 0.486 | 0.097 |
| shoulder-roll | PASS | 0.0549 | 0.1159 | 0.474 | 0.232 |
| shoulder-yaw | PASS | 0.02262 | 0.05027 | 0.450 | 0.192 |

- Data: NVIDIA Robotics, "Anchor-Lab Dataset", v1.0, Hugging Face, June 2026, https://huggingface.co/datasets/nvidia/Anchor-Lab (Apache License 2.0).
- Licence: Apache-2.0
- Report: `external_data/runs/VALIDATION_087/report.md`; reproduce: `motionproof external validate g1-arm-servo-v2`

## X12. Simulated joint response, Unitree G1 leg single-joint trials (blind test of the X11 v2 servo-plus-gravity model)

- Status: **PASS**
- Quantity: <joint>/q (rad) of the excited joint (largest command span) at its own sample instants
- Baseline: B0 per joint: q = command held + constant offset fitted on identification
- Model: X11 v2 unchanged: X3 servo model with the set point shifted by the gravity sag of the links the joint carries in its planar chain (hip pitch -> knee -> ankle pitch; hip roll -> ankle roll); hip yaw gets no sag. Same bounds, start values, 1 ms step. Ground contact: none assumed (legs free)
- Acceptance: per joint: pooled validation RMSE(model) <= 0.6 x pooled validation RMSE(B0); X12 passes if every joint with at least one validation trial passes and at least one joint has one. No commanded position: INSUFFICIENT DATA
- Identification: per joint, its multisine trials in poses a, b and c
- Validation: per joint, its other trials whose excited joint is the identification trials' and whose command spans >= 0.1 rad
- Blind: protocol and code committed before any G1 leg file was downloaded; the model is X11 v2's (servo model plus gravity sag), unchanged.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| hip-pitch | PASS | 0.04835 | 0.1527 | 0.317 | 0.087 |
| hip-roll | PASS | 0.01832 | 0.04404 | 0.416 | 0.149 |
| hip-yaw | PASS | 0.01947 | 0.03893 | 0.500 | 0.105 |
| knee | PASS | 0.008487 | 0.03657 | 0.232 | 0.014 |
| ankle-pitch | PASS | 0.005711 | 0.0279 | 0.205 | 0.032 |
| ankle-roll | PASS | 0.003741 | 0.01476 | 0.253 | 0.102 |

- Data: NVIDIA Robotics, "Anchor-Lab Dataset", v1.0, Hugging Face, June 2026, https://huggingface.co/datasets/nvidia/Anchor-Lab (Apache License 2.0).
- Licence: Apache-2.0
- Report: `external_data/runs/VALIDATION_088/report.md`; reproduce: `motionproof external validate g1-leg-servo`

## X4. Inverse dynamics per axis, KUKA KR300 R2500 ultra SE (coupled gravity; not blind)

- Status: **PASS**
- Quantity: motor torque per axis (N*m), benchmark test set
- Baseline: B0 per axis: tau = J ddq + g1 sin q + g2 cos q + tau0 (unchanged)
- Model: kuka-inverse model plus multibody gravity: A2 and A3 add sin, cos(q2 + q3); A5 adds sin, cos(q5) times each of sin(q23) cos q4, cos(q23) cos q4, sin q23, cos q23 (q23 = q2 + q3). Pose-dependent inertia and the axis-2 hydraulic counterbalance are NOT modelled
- Acceptance: every axis: test RMSE(model) <= 0.8 x test RMSE(B0) (unchanged)
- Identification: benchmark training set (inverse identification, without raw data)
- Validation: benchmark test set
- Not blind: written after kuka-inverse (v1) failed on A2, A3 and A5; two A5 gravity forms were tried against the test set.
- Friction-only contribution, test RMSE of the model / the same coupled gravity without friction: A1 0.71; A2 0.88; A3 0.80; A4 0.80; A5 0.85; A6 0.69.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| A1 | PASS | 1.033 | 1.451 | 0.712 | 0.401 |
| A2 | PASS | 1.786 | 2.714 | 0.658 | 0.585 |
| A3 | PASS | 1.407 | 2.001 | 0.703 | 0.435 |
| A4 | PASS | 0.6157 | 0.7734 | 0.796 | 0.661 |
| A5 | PASS | 0.7408 | 1.109 | 0.668 | 0.548 |
| A6 | PASS | 0.6532 | 0.945 | 0.691 | 0.518 |

- Data: J. Weigand, J. Goetz, J. Ulmen, M. Ruskowski, "Dataset and Baseline for an Industrial Robot Identification Benchmark", 6th Workshop on Nonlinear System Identification Benchmarks, Leuven, 2022, urn:nbn:de:hbz:386-kluedo-67317; data doi:10.26204/data/5.
- Licence: as stated by the publisher at doi:10.26204/data/5 (benchmark data for research use with citation)
- Report: `external_data/runs/VALIDATION_089/report.md`; reproduce: `motionproof external validate kuka-inverse-v2`

## X9. Joint current per axis, UR5 (blind test of the multibody-gravity model)

- Status: **FAIL**
- Quantity: actual joint current per joint (A), controller data, every sample
- Baseline: B0 per joint: i = J ddq_target + (g1 + p1 m) sin q + (g2 + p2 m) cos q + i0, with m the run's payload mass (kg)
- Model: B0 + c dq + Fc tanh(dq / 0.02 rad/s) + multibody gravity columns, each also times m: J2 and J3 sin, cos of q23 and q234; J4 sin, cos of q234 and the same times cos q5 and sin q5; J5 sin, cos q5 times sin q234 and cos q234; J1 and J6 none (q23 = q2 + q3, q234 = q2 + q3 + q4)
- Acceptance: every joint J1..J6: validation RMSE(model) <= 0.8 x validation RMSE(B0) (as X4)
- Identification: repeats 1 and 2 of every condition
- Validation: repeat 3 of every condition
- Blind: protocol committed before any model was fitted to the UR5 joint currents; the model idea comes from X4 (KUKA).
- Friction-only contribution, validation RMSE of the model / the same gravity without friction: J1 0.35; J2 0.45; J3 0.37; J4 0.66; J5 0.81; J6 0.98.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| J1 | PASS | 0.2259 | 0.6486 | 0.348 | 0.345 |
| J2 | PASS | 0.2902 | 0.7891 | 0.368 | 0.163 |
| J3 | PASS | 0.1774 | 0.5565 | 0.319 | 0.259 |
| J4 | PASS | 0.09678 | 0.1985 | 0.488 | 0.382 |
| J5 | PASS | 0.1199 | 0.1528 | 0.785 | 0.781 |
| J6 | FAIL | 0.04026 | 0.04094 | 0.984 | 1.008 |

- Data: G. Qiao, NIST, "Degradation Measurement of Robot Arm Position Accuracy", 2018, doi:10.18434/M31962. Related: G. Qiao, B. A. Weiss, J. Manuf. Syst. 48 (2018), doi:10.1016/j.jmsy.2018.04.004.
- Licence: NIST licence statement (linked from the data.gov record): https://www.nist.gov/open/license
- Report: `external_data/runs/VALIDATION_090/report.md`; reproduce: `motionproof external validate nist-dynamics`

## X5. Joint position error under speed, payload and temperature, UR5 (position-loop acceleration lag; not blind)

- Status: **FAIL**
- Quantity: joint position error e = target q - actual q (rad), controller data
- Baseline: B0 per joint: constant error equal to the identification mean
- Model: nist-tracking model plus a x ddq_target (acceleration lag of the second-order position loop, a = 1 / wn^2)
- Acceptance: every joint J1..J6: validation RMSE(model) <= 0.8 x validation RMSE(B0) (unchanged)
- Identification: repeats 1 and 2 of every condition
- Validation: repeat 3 of every condition
- Not blind: written after nist-tracking (v1) failed on J2 to J6; the acceleration term is the 1/wn^2 error of the second-order position loop used in X3, taken from the controller's recorded target acceleration.

| Part | Status | Validation RMSE model | Validation RMSE baseline | Ratio | Model NRMSE |
|---|---|---|---|---|---|
| J1 | PASS | 0.000125 | 0.0001712 | 0.730 | 0.730 |
| J2 | FAIL | 0.0001482 | 0.000173 | 0.857 | 0.857 |
| J3 | PASS | 0.0001034 | 0.0001294 | 0.799 | 0.799 |
| J4 | PASS | 0.0001458 | 0.0001844 | 0.791 | 0.791 |
| J5 | FAIL | 0.0001212 | 0.0001253 | 0.967 | 0.967 |
| J6 | FAIL | 4.565e-05 | 4.585e-05 | 0.996 | 1.005 |

- Data: G. Qiao, NIST, "Degradation Measurement of Robot Arm Position Accuracy", 2018, doi:10.18434/M31962. Related: G. Qiao, B. A. Weiss, J. Manuf. Syst. 48 (2018), doi:10.1016/j.jmsy.2018.04.004.
- Licence: NIST licence statement (linked from the data.gov record): https://www.nist.gov/open/license
- Report: `external_data/runs/VALIDATION_091/report.md`; reproduce: `motionproof external validate nist-tracking-v2`

## X6. TCP accuracy degradation, UR5

- Status: **INSUFFICIENT DATA**
- Quantity: TCP deviation from the 7-D measurement system
- Baseline: -
- Model: -
- Acceptance: requires measured TCP deviation per run and condition
- Identification: -
- Validation: -
- Reason: the dataset publishes measured TCP deviation for 6 positions only, without the run, condition or trajectory they belong to; a TCP accuracy or degradation prediction cannot be compared with it

- Data: G. Qiao, NIST, "Degradation Measurement of Robot Arm Position Accuracy", 2018, doi:10.18434/M31962. Related: G. Qiao, B. A. Weiss, J. Manuf. Syst. 48 (2018), doi:10.1016/j.jmsy.2018.04.004.
- Licence: NIST licence statement (linked from the data.gov record): https://www.nist.gov/open/license
- Report: `external_data/runs/VALIDATION_092/report.md`; reproduce: `motionproof external validate nist-tcp`

## X7. No-load backlash of a 3D-printed planetary gearbox, COMPAct SSPG 7.2:1 (not blind)

- Status: **FAIL**
- Quantity: output backlash at no load (rad); published: 0.59 deg, one value
- Baseline: B0: the print files alone (CAD clearances, no manufacturing variation, no bearing clearance)
- Model: MotionProof planetary stage model (transmissions.gears.evaluate_stage) with the measured CAD clearances and the project's FDM assumptions of 2026-11-15: mesh backlash and planet pin position each truncated normal, sd 0.04 mm, within +-0.10 mm; planet bearing clearance uniform 0.02 to 0.10 mm; sun runout TIR uniform 0 to 0.10 mm with uniform phase; ring offset x, y truncated normal sd 0.04 mm within +-0.10 mm; 20000 copies, seed 2026
- Acceptance: PASS if the published value lies within the 5 to 95 % range of the predicted backlash
- Identification: nothing is fitted; the geometry is measured from the published print files (sun, planet, ring, carrier)
- Validation: the published no-load backlash of the printed actuator
- Result: published 10.3 mrad; predicted 5 to 95 % 1.4 to 5.5 mrad (median 3.4); print files alone 0.58 mrad
- Measured from the print files: tooth thickness on the pitch circle sun 0.7671, planet 0.7799, ring 0.7885 mm (standard 0.7854); planet pins at 22.500 mm (nominal 22.500).
- Designed mesh backlash: sun-planet 0.0238 mm, planet-ring 0.0024 mm. Faceting of the STL files biases these by a few micrometres.
- The published value lies at the 100.0 percentile of the 20000 predicted copies.
- Not blind: the published value was known when the protocol was written; only the tolerance model was fixed beforehand (2026-11-15).
- Not the same quantity: the paper's backlash is the peak-to-peak gap between motor angle / 7.2 and output angle over a slow sinusoidal motion, which also contains friction windup, eccentricity and encoder error. One value, no repeats or spread published.

- Data: A. Singh, D. Kapa, S. Joshi, S. Kolathaya, "COMPAct: Computational Optimization and Automated Modular design of Planetary Actuators", arXiv:2510.07197v2, 2026 (CC BY 4.0); design files https://github.com/singhaman1750/COMPAct (MIT), commit bd88fbe6761aa67d7853c5880e063245b7f252a1, CADs/Actuator_STL_files/sspg_7.2.
- Licence: MIT (design files); CC BY 4.0 (paper)
- Report: `external_data/runs/VALIDATION_093/report.md`; reproduce: `motionproof external validate compact-sspg-backlash`

## Superseded protocols (kept on record)

These runs are not counted above. They stay on record with their original status.

| Run | Protocol | Recorded status | Why superseded |
|---|---|---|---|
| VALIDATION_001 | transmission-error | FAIL | superseded by v2 (unidentifiable low orders) and v3; also compared against compensated validation recordings (different quantity) |
| VALIDATION_002 | kuka-inverse | FAIL | superseded by v2 (written after this run): adds multibody gravity coupling; not blind |
| VALIDATION_003 | transmission-error-v2 | FAIL | superseded by v3: validation recordings contain the residual after the authors' compensation, a different quantity |
| VALIDATION_004 | transmission-error-v3 | FAIL | superseded by v4 (written after this run): adds the viscous windup term the residuals showed; not blind |
| VALIDATION_007 | nist-tracking | FAIL | superseded by v2 (written after this run): adds the position-loop acceleration lag; not blind |
| VALIDATION_008 | transmission-error-v3 | FAIL | superseded by v4 (written after this run): adds the viscous windup term the residuals showed; not blind |
| VALIDATION_011 | kuka-inverse | FAIL | superseded by v2 (written after this run): adds multibody gravity coupling; not blind |
| VALIDATION_012 | nist-tracking | FAIL | superseded by v2 (written after this run): adds the position-loop acceleration lag; not blind |
| VALIDATION_016 | transmission-error-v3 | FAIL | superseded by v4 (written after this run): adds the viscous windup term the residuals showed; not blind |
| VALIDATION_019 | kuka-inverse | FAIL | superseded by v2 (written after this run): adds multibody gravity coupling; not blind |
| VALIDATION_020 | nist-tracking | FAIL | superseded by v2 (written after this run): adds the position-loop acceleration lag; not blind |
| VALIDATION_027 | nist-tracking | FAIL | superseded by v2 (written after this run): adds the position-loop acceleration lag; not blind |
| VALIDATION_076 | g1-arm-servo | FAIL | superseded by v2 (written after this run): adds the gravity sag the pose-dependent shoulder-pitch error showed; not blind |
