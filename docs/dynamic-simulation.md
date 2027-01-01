# Dynamic simulation

Joints turn or slide; for a joint that slides read m, N and N/m where this page says rad, N·m and
N·m/rad ([linear axes](linear-axes.md)).

Engine: MuJoCo 3.14 for the rigid bodies, `implicitfast` integrator, default time step 0.5 ms.
The drive train is integrated beside it, explicitly, which is only stable while
`gain × step / rotor inertia` and `frequency × step` stay below 2. A rotor that is light for its
joint (a low gear ratio, or a heavy payload) passes that limit. From 1.5 on, the position loop is
therefore evaluated at the end of the step, which is stable at any gain, and the step is cut until
the rotor-on-gearbox oscillation is resolved; the result says so. Below 1.5 nothing changes.
Joints in series are judged by the modes of all rotors and links together, since a light link between
two gearboxes swings much faster than its own joint suggests, and along the whole path: an arm that
passes through its straight pose is lightest there. The torque-speed curve limits driving;
braking is limited by the peak torque alone, so a motor above its top speed still slows its load
down.
Payload is added as a point mass at the end effector. Joint misalignment (tilt, offset) is
applied to the model geometry of the variant.

As a last check the energy is balanced: links, rotors and springs may never hold more than they started
with plus the work of the motors. A run that gains energy, or whose numbers grow without end, is done
again with a step five times finer, and the result says so; if that does not hold either, it is reported
as invalid. The limits above are for the motion of rotor against link. A heavy load that friction holds
still can come loose a little below them, from `frequency × step` 0.97 on in a map of 896 runs.

**Joints that follow others.** Mimic joints of a URDF and the equality constraints of an MJCF file (a
coupled joint, a closed linkage) are solved with the drives: the passive joints are placed where the
constraints want them, the coupling is as rigid as the links, and the drives carry the whole linkage.
From the pose of the file the linkage is followed in small steps, so it keeps to the side on which it was
drawn. Where it could fold either way (a parallelogram lying flat) it goes straight on, and the run
says so. A pose that it does not reach makes the run invalid.

A planar loop of hinges is over-constrained: if one axis is tilted, or rounded in the file, a gap across
the plane remains that no joint can close. In a machine, play and bending take it up. Here the pins give
way in exactly those directions, up to 1 mm or 1 mrad; the drives feel nothing of it. How much force it
takes to press such a linkage together is not computed.

**Tasks:** point-to-point, joint reversal, static hold, repeated cycles, workspace sweep,
frequency response. Motion between poses is a rest-to-rest quintic.

**Frequency response** (`type: frequency_response`): a stepped sine of `amplitude` rad on one
joint about `pose`, at each of `frequencies` (Hz) for `cycles` whole periods. Each frequency
fades in over its first cycle and out over its last, so command position and velocity stay
continuous. Least squares of `a sin + b cos + c` over the settled second half gives the
closed-loop gain (output / command) and phase. Metrics: `frf_gain_peak`, `frf_peak_frequency`,
`frf_bandwidth` (first -3 dB crossing relative to the lowest frequency, interpolated in log
frequency; the highest tested frequency when the gain never falls that far), `frf_phase_low`
and `frf_distortion_max` (RMS of what the fitted sine does not explain, over the fitted RMS:
near 0 for a linear drive; the screen warns above 10 %). The trace adds `frf_frequency`, `frf_gain`, `frf_phase` and `frf_distortion`, and the
Mechanical model screen draws them as a Bode plot. On the linear analytic model the gain
matches the two-mass transfer function `(kd s + kp)/(Jr s^2 + kd s + kp) * (c s + k)/(JL s^2 +
c s + k)` within 3 % (6 % at the lightly damped 24 Hz resonance, 30 cycles). Backlash,
friction and torque saturation make the response amplitude dependent; the screen warns when
the motor saturated.

**Metrics:** end-effector error (final, max, mean, RMS) against the nominal design at the
commanded pose; with several drives, the angle by which the tool points elsewhere (final, max);
angle error; tracking error; lost motion and direction-dependent error
(reversal); repeatability (cycles); backlash; radial play; torque utilisation (peak demand over
peak torque), RMS torque over continuous torque, speed ratio, saturated fraction; minimum mesh
backlash; fit clearance.

**Traces:** time, command, motor and output angle, velocity, acceleration, motor torque,
available torque, tracking error, end-effector error (about 400 points per run).

A run is `invalid` when the state is non-finite, MuJoCo reports unstable acceleration, the energy
balance does not hold or a linkage does not reach a pose;
invalid runs are counted separately and never as passes.

Typical cost on the development laptop: about 0.05–0.1 s per reversal scenario.

## Optional drive physics

Each of these is off by default. A model that does not set them gives bit-identical results
to earlier versions (`tests/physics/test_drive_options.py` checks this). All are set per drive
in `model.yaml` or on the **Mechanical model** screen (Control, friction and end stops).

| Option | `model.yaml` | Model | New metrics |
|---|---|---|---|
| Breakaway (Stribeck) friction | `drives.<j>.static_friction`, `stribeck_velocity` | The output sticks until the torque on it exceeds `static_friction`; while sliding, friction falls as `fc + (fs - fc) exp(-(w / vs)^2)`. A tolerance can drive it with the effect target `static_friction`. | – |
| Open-loop stepper | `controller.kind: stepper`, `pole_pairs`, `stepper_damping_ratio`, `detent_torque`, `microsteps` | Two-phase hybrid stepper with a microstepping driver: rotor torque `T(w) sin(p N (q_cmd - th_r))` plus damping against the field speed, minus cogging `Td sin(4 p N th_r)` that pulls microsteps towards full steps. With `motor.winding_inductance` and `winding_resistance` the phase current lags the microstep command by `atan(p w L / R)` and its torque falls as `1 / sqrt(1 + (p w L / R)^2)` (w the field speed), so fast moves can lose steps. The field advances during the sub-steps rather than being held for a whole step. With `microsteps` the driver places the field only on multiples of a full step / `microsteps`. The rotor is integrated in sub-steps when its magnetic stiffness needs it. No feedback and no load feedforward, so the rotor lags by its load angle and slips whole electrical cycles (4 full steps) when the load passes pull-out. | `steps_lost`, `stepper_load_angle_peak` (1.0 = pull-out); trace `load_angle` |
| Output encoder (dual loop) | `controller.feedback: output`, `outer_bandwidth` | The motor loop runs as before; an integrating outer loop trims its set point until the output encoder reads the command, so backlash and windup are corrected at rest (not during fast reversals). The trim does not integrate further into a torque limit (anti-windup). | – |
| Encoder resolution | `controller.encoder_counts` | Counts per revolution of the sensed shaft. The measured position is quantised; a motor encoder resolves `2 pi / (counts N)` at the output. | – |
| Load-dependent bearing friction | `drives.<j>.bearing_friction_arm` (m) | Friction coefficient times bore radius: adds `arm * |F_radial|` to the output friction, where `F_radial` is the joint's reaction force perpendicular to its axis (from MuJoCo), so payload and pose change the friction. | `bearing_radial_load_max` (N) |
| End stops | `drives.<j>.limits: [lower, upper]` (rad) | A stiff, critically damped one-sided joint limit at the output. | `end_stop_hits`, `end_stop_impact_speed` |
| Electrical motor | `motor.torque_constant`, `winding_resistance`, `supply_voltage` | With all three, available torque is also capped by back EMF, `kt (V - kt w) / R`. With `kt` and `R`, winding current is `tau / kt` and copper loss `R I^2`; with `thermal_resistance` (K/W), the steady winding temperature rise if the task repeats without a pause is `R_th` times the mean loss. The driver of an open-loop stepper keeps the phase current up whatever the load is, so its loss is that of the holding torque, at rest too. | `current_peak` (A), `copper_loss_mean` (W), `winding_temperature_rise` (K) |

### Winding temperature over time

`motionproof/transmissions/thermal.py`. With `motor.thermal_time_constant` (s) the panel below a run on the
*Mechanical model* screen, and `motionproof model heat`, say how warm the winding gets when the task is
repeated for hours with a pause after every run: where it settles, when it passes
`motor.max_winding_temperature`, and which pause would prevent that.

```
C_w dT_w/dt = R I² (1 + 0.00393 (T_w - 25)) - (T_w - T_h) / R_1
C_h dT_h/dt = (T_w - T_h) / R_1 - (T_h - T_amb) / R_2
```

`R_1` (`winding_housing_resistance`) and the time constant `C_w R_1` of the winding
(`winding_time_constant`) are the values of a motor data sheet, `R_1 + R_2` is `thermal_resistance`, and
`C_h R_2` is `thermal_time_constant`. Without the data of the winding, motor and winding are one body. Copper
resists more the warmer it is; when `0.00393 R I² R_th` reaches 1 the winding heats itself faster than it
cools, and the result says that it never settles. For a current that is constant over each stretch of the run
the equations are linear and solved exactly, whole cycles at a time, so eight hours cost no more than a
minute.

`tests/physics/test_thermal.py`: constant current, intermittent use, the pause that is needed and the time to
the limit against closed formulas; winding and housing under a changing current against a separate numerical
integration. Not modelled: iron losses, the heat of the gearbox, a motor cooled by its frame, and magnets that
weaken when warm.

```bash
motionproof model heat model.yaml task.json --pause 5 --ambient 40 --hours 8   # --hold: loaded in the pause
```

A worked comparison on the reference elbow (servo with motor encoder, dual loop, open-loop
stepper; reversal, frequency response and a payload sweep to step loss) is in
[examples/drive_options](../examples/drive_options/results.md), generated by
`examples/drive_options/compare_drives.py`.

Closed-form checks (all in `tests/physics/test_drive_options.py`):

* a stepper holding a horizontal arm settles at `asin(m g L / (N T)) / (p N) + m g L / k`
  (agrees to 0.1 %); a load above `N T` loses a multiple of 4 full steps; with cogging, a
  rotor commanded between full steps settles where `T sin(p N (q - th)) = Td sin(4 p N th)`
  (agrees to 0.1 %); with `m` microsteps an unloaded rotor settles on the microstep nearest the
  command; at constant speed an unloaded rotor trails the command by the current lag
  `atan(p w L / R)` (within 8 % at mid-move of a quintic);
* breakaway friction raises reversal lost motion from about `2 fc / k` towards `2 fs / k`,
  never above;
* an output encoder brings lost motion on a reversal below 1 % of the backlash and removes
  gravity windup at a static hold;
* a motor encoder of `c` counts settles within one quantum `2 pi / (c N)` of the command;
* bearing friction: the radial load of the analytic arm is `m g` (to 1e-6), and reversing
  about the vertical loses `b + 2 a m g / k` (within 1 %);
* the back-EMF limit falls linearly to zero at `V / kt`; a static hold draws
  `I = m g L / (N kt)` and dissipates `R I^2` (within 5 %).

Limits: the stepper's electrical model is a first-order lag at the field frequency (no
back EMF of the stepper itself, no chopper limits) and there is no mid-band resonance from the
driver; the
outer loop stops integrating while the motor sits at its torque limit (conditional
integration, a simple anti-windup).
