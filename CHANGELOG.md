# Changelog

## Unreleased

* **The web app is redesigned.** It now looks and works like a set of engineering drawings. Six stages of
  work run across the top, each with the figure that says where the study stands. The headline of a
  screen is its finding ("Without backlash the direction error would be 0.03 mm instead of 1.93 mm"),
  not its name. Values are set on grey at the side, results are read on white, limits are drawn as lines
  that are hatched on the side that is not allowed. Blue conforms, red does not. Names are written out
  ("stage 2 backlash, planet to ring" instead of `s2_backlash_pr`). Every text was measured for contrast
  in both themes.
* **Error budget by mechanism** ([docs](docs/error-budget.md)). Which physics makes the error: backlash,
  windup, friction, the position of the axis, the transmission or the zero point. Each is taken out in
  turn, for one machine or for the assemblies of an experiment. New screen, a tab under Sensitivity,
  `motionproof model budget` and `motionproof experiment budget`. One machine is run at five paces and
  the range is shown, because where gravity does not hold the gears on one side a single run is chance.
* **Inspection gates** ([docs](docs/inspection-gates.md)). What the pass rate would be if a dimension
  were inspected and only a narrower band accepted, from the assemblies that are already simulated, with
  the share of parts that are sorted out. It finds the gate that helps most and checks it with fresh
  assemblies. New screen and `motionproof experiment gates`.
* **A batch that is going to be built** ([docs](docs/batch-forecast.md)). How many of twenty machines will
  miss a requirement, and how many to build to have twenty good ones. On the Robustness screen and as
  `motionproof experiment batch`.
* **Matched parts** ([docs](docs/inspection-gates.md#matched-parts)). Selective assembly: sort two parts into
  classes and mate large with large, or large with small, without refusing any. MotionProof finds the pairs
  where it helps and checks them with fresh assemblies.
* **Inspection gates know the error of the gauge** ([docs](docs/inspection-gates.md#a-gauge-with-an-error)):
  how many bad parts it lets through, how many good ones it refuses, and what is left of the gain.
* **Explore**: any dimension or result against any other over the assemblies that are simulated, as marks or as
  a map of the share that passes; a mark opens its assembly.
* **ISO tolerance classes** ([docs](docs/tolerance-modelling.md)). Type `g6` or `H7` as it stands on the drawing
  and take its limits; `motionproof tolerance iso "20 H7" "20 p6"` names the fit. Mean and spread can be taken
  from the Cp and Cpk that a supplier states.
* **Run it again after a change.** An experiment can be run again on the model as it is now, with the same
  task, requirements and seed, so that *Before and after* compares every assembly with itself; Robustness says
  when the model has changed since. A new experiment can start from the set-up of another one.
* **The report says what could be promised and what to expect of a batch**, with the value that 90, 95 and
  99 % of all machines will keep.
* **Closer tolerances, at once** ([docs](docs/closer-tolerances.md)). Drag the width of any zone and see how
  many assemblies would pass, from those already simulated, with what every zone would gain on its own. New
  screen *Closer tolerances* and `motionproof experiment tighter`.
* **Other requirements for a finished run** ([docs](docs/closer-tolerances.md#other-requirements)). Every result
  is stored, so other limits need no new simulation. *Other requirements* on the Robustness screen,
  `motionproof experiment judge`.
* **A project as one file** ([docs](docs/project-files.md)). Models, experiments, analyses and measurements in
  one archive, to keep or to open in another workspace, where every experiment still replays to the last bit.
  *Save as a file* and *Open a project file* on the Projects screen, `motionproof project export` and
  `import`.
* **What you could promise** ([docs](docs/batch-forecast.md#what-you-could-promise)). The value of every judged
  result that 90, 95, 99 or 99.9 % of all machines will keep, with 95 % confidence and without assuming a
  distribution. On the Robustness screen and as `motionproof experiment promise`.
* **History of a model.** Every saved change is listed with what it changed and can be undone. *History* on
  the Tolerances and Mechanical model screens, `motionproof model history`.
* **More assemblies for a finished experiment** ([docs](docs/batch-forecast.md#more-assemblies-for-an-experiment)).
  Say how precisely the pass rate has to be known; only the assemblies that are missing are simulated.
  `motionproof experiment extend`.
* **Winding temperature over time** ([docs](docs/dynamic-simulation.md#winding-temperature-over-time)). How warm
  the motor gets when a task is repeated for hours, when it passes its limit, and which pause prevents that.
  On the Mechanical model screen and as `motionproof model heat`.
* **Fixed: the copper loss of open-loop steppers.** Their drivers keep the phase current up whatever the
  load is; it was computed from the torque in use, so a stepper that stood still seemed to stay cold.
  `current_peak`, `copper_loss_mean` and `winding_temperature_rise` change for steppers with a torque
  constant and a winding resistance. **Rerun experiments that judge these.** Servos are not affected.
* **Links say what is open.** The address names the experiment and the assembly, so it can be kept, sent to
  a colleague who uses the same workspace, or opened in a second tab, and *back* returns to the experiment
  that was open before. *Copy link* in the study menu.
* **Keys for the way around**: `1` to `7` for the stages, `[` and `]` for the screens of a stage, `?` for the
  list.
* **Screens without a result show a sketch of what they will answer**, instead of an empty page.
* **Fixed: running one reference problem hid the results of the others**, and the list showed ids
  (`two_link`) instead of titles.
* **Experiments and models can be renamed, given a note and deleted**, projects renamed and described. So
  far only whole projects could be deleted. `motionproof experiment list`, `describe` and `delete`.
* **Before and after** ([docs](docs/comparing-experiments.md)). One experiment against another: which
  passes more, how sure that is, and what was changed between them. With the same seed every assembly is
  compared with itself. New screen and `motionproof experiment versus`.
* **Tolerances from a spreadsheet** ([docs](docs/tolerance-modelling.md#out-to-a-spreadsheet-and-back)).
  All tolerances can be saved as a table, edited and read back. Every change is shown before it is
  written, problems are named by line, and a distribution follows its limits. On the Tolerances screen and
  as `motionproof tolerance export` and `import`.
* **An assembly in motion next to the nominal one.** Robustness replays a stored assembly in 3D with its
  deviation from the nominal machine drawn larger, in step with the charts of the run.
* **The PDF report is typeset.** It used to be the Markdown text line by line: tables showed their pipes
  and long lines were cut at the edge of the page. Now it is a set of A4 sheets with the finding first,
  histograms against their limits, what moves the result, every analysis that was run, all inputs with
  how well they are known, and a title block on every sheet. The Reports screen shows the sheets before
  they are saved.
* **The report draws the machine.** A line drawing from the side and from above, made from the CAD parts
  with hidden lines removed, shows the joint axes and the point whose error is reported.
* **Easier with a keyboard and a screen reader.** Content and tables can be scrolled from the keyboard,
  files are chosen with a real button, and columns without a heading have a name.
* **Fixed: adaptive experiments promised too few failures.** The share of failures was counted from the
  surrogate's best guess at each point, which is too smooth: 0.2 % for a true 6.7 % in the test. It now
  weighs how sure the surrogate is of every point (5.7 % in the same test) and says how much of the
  answer is still open.
* **Fixed: scans of round parts did not align.** A shaft can be turned about its axis without any change
  in the points, and the alignment wandered along that direction until it ran out of steps. Directions
  that the points cannot fix are now found, left alone and named.
* **Fixed: runs that came loose near the limit of the time step.** Under a heavy held load the solution
  could gain energy half-way, and the run was rejected. It is now done again with a step five times
  finer, and says so. Runs that did not come loose are bit-identical.
* The only project of a workspace opens by itself, and a running experiment is followed on the Projects
  screen. After the first start the app used to look empty.
* Parts are read from a cache in the 3D views, so that a model opens at once the second time.
* The homepage and the sign-in page show the numbers of the run in the README instead of numbers of
  their own.
* **Security: update servers that several people use.** An uploaded robot file can no longer refer to
  files outside the upload. A file can be included once, as in MuJoCo, and the server goes on answering
  while it imports.
* **Fixed: wrong results for imported URDF and MJCF robots.** What such a file says about actuation and
  collision used to act on the simulation, next to the drives defined here. Collision shapes, which
  overlap around the joints of most robots, pushed the links apart with tens of kN: a two-joint robot
  that sags 0.7 um was reported 69 mm off, with its motor at the limit. A position actuator pulled its
  joint to zero; gravity compensation hid the load; the armature counted the rotor twice. All four
  are now switched off, and readiness names what was left out. **Rerun experiments on imported URDF or
  MJCF models that have any of these.** STEP models and the reference design are not affected.
* **Fixed: models with several drives.** Lost motion was always that of the first drive, whichever joint
  the reversal named (0.007 instead of 20 mrad in the test). RMS torque and saturation were averaged
  over all motors, so an overloaded one hid behind an idle one (84 instead of 118 %); they are now
  those of the motor that is worst off. The quasi-static model, and with it every workspace map,
  computed the load of a joint with the joints after it still at zero. A light link between two
  gearboxes made the simulation unstable. Calibration and the simulated rig read the joint that is
  measured. Traces hold every joint. **Rerun experiments on models with two or more drives.** With one
  drive, results are bit-identical.
* **Fixed: runs that fell apart half-way.** With two or more joints the time step was judged at the poses
  where a move stops. An arm that passes through its straight pose swings much faster there; such runs
  ended as invalid, and a few as valid with nonsense in them. The whole path counts now, and an energy
  balance rejects any solution that gains energy no motor supplied. **Rerun experiments on models with
  two or more drives.**
* Counterbalance springs on imported joints count in the start position, in friction and in the
  quasi-static model.
* A servo above its top speed can brake. The model gave it no torque at all there, so an axis without
  friction coasted on for ever.
* **Fixed: lost edits.** Edits of one model at the same time kept only the last (2 of 8 in a test), and a
  reader could meet a half-written model file. Edits are now serialised, and files are replaced in one
  step.
* **Robots import as they are published** ([docs](docs/cad-import.md)). A URDF or MJCF file only worked
  when every mesh lay right beside it. Now a whole folder can be dropped: subfolders, `package://`
  paths, includes, missing or unreadable meshes, floating bases, impossible inertias. Of 16 robot files
  published with robosuite and gymnasium-robotics 2 loaded before and 16 do now, and 108 of 121 of
  PyBullet; the holding torques of 52 machines agree with a separate calculation within 0.5 %.
* [Worked example](examples/robot_arm/results.md): a six-axis arm from a URDF file. Of its six gearboxes
  only two have to be precise. *Use the example robot arm* and `motionproof reference arm` give the file.
* **Mimic joints and closed linkages** of a model file (its equality constraints) take part: the joints
  that nothing drives are placed where the linkage wants them, the drives carry their share of the load,
  and the coupling is as rigid as the links. A linkage that fits together in two ways keeps to its side,
  and a pose it cannot reach is refused; at a change point it goes straight on, and the run says so. A
  tilted axis does not jam a planar linkage: the pins give way across the plane. Before, such a machine started torn apart, and the soft
  coupling that MuJoCo uses by default added more than a millimetre of false error. The joint table and
  the workbench mark joints that follow.
* **Linear axes** ([docs](docs/linear-axes.md)). A joint can slide on a screw, a belt or a rack:
  `gearbox.travel_per_rev` gives the lead, and positions, loads and metrics are in metres and newtons
  under names of their own (`travel_error_max`, `travel_lost_motion`, ...). Lead error, periodic error,
  nut play, guide friction and play, a linear scale, stepper drives and end stops; calibration from
  position recordings. In a STEP assembly a part can slide in its bushings instead of turning
  (`motionproof reference slide` and *Use the example linear axis* give an example).
  [Worked example](examples/linear_axis/results.md): of five upgrades of an inaccurate axis, only two
  dowel pins help.
* New operating condition `temperature_change` (K): screws and belts that state a thermal expansion
  grow with it.
* **What a task asks of every joint** ([docs](docs/drive-sizing.md)): torque or force, speed and inertia
  by inverse dynamics, the share of the motor's torque, continuous torque and speed that takes, and the
  gear ratios with which the motor could do it. On the Mechanical model screen and as
  `motionproof model loads`.
* A new drive starts with values that can move its joint, taken from the limits in the robot file or from
  the weight it carries, and marked as assumed. It used to be 1 N·m without a gearbox for every joint.
  All free joints can be driven or held with one click; `motionproof model drives` does it on the
  command line.
* Mechanical model screen: a table of all joints, each driven, held at a position or free, and the point
  whose error is reported. A second drive could not be added before, and the reported point of an
  imported robot was silently the origin of its first link. Tasks have a field for every joint.
* Readiness names joints that nothing drives or holds, and is blocked when no drive moves the reported
  point, whose error would always be zero.
* A robot file without features is no longer "blocked".
* Tolerances screen, *For several joints*: one size of backlash, stiffness, friction, tilt, ... for the
  drives of all joints you tick. A six-axis robot needed six forms. Angles can be given in mrad, arcmin
  and arcsec.
* Tolerances screen: a tolerance can act on a drive parameter (backlash, stiffness, friction, lead error,
  tilt, ...). Until now the web app could only warn that a tolerance "cannot influence simulation
  results". The unit is checked against the parameter.
* Workspace, Degradation and Model fidelity screens: a pose has a box for every joint, in degrees or
  millimetres. They used to set the first joint only, and a workspace map of a six-axis robot could not
  be started. A progression can act on any joint.
* New metrics `ee_rotation_error_final` and `ee_rotation_error_max` for machines with several drives:
  the angle by which the tool points elsewhere. In the quasi-static model as well.
* A run names the joints that are neither driven nor held.
* A task that sends a joint past the end of its travel says so.
* Limits are typed in the unit they are shown in (mm, mrad, um) instead of SI.
* The base link of a URDF and other fixed geometry is drawn.
* Reports, the command line and the explanation of a failure give metrics with their units, the same as
  on the screens (`ee_error_final <= 1.5 mm` instead of `<= 0.0015`). CSV and JSON stay in SI units.
* Failure investigation showed the travel of a sliding joint in degrees.
* An experiment that was running when the server stopped is marked *interrupted* and can be resumed; it
  used to say "running" for ever, with a Cancel button that failed. `motionproof experiment resume`
  does the same on the command line. Results are no longer rewritten on every start.
* `motionproof experiment resume` of an experiment whose last scenario was already stored records it as
  completed.
* Deleting a project also removes its scans, batches and runs, and is refused while a job of it runs.
* The simulation loop is 1.6 times faster, with the same bits as before.
* A misspelled tolerance name in the values of a variant is an error; it used to be ignored, and the
  result was the nominal one. Dimensions that give no solid, infinite numbers and negative seeds are
  refused with a message.
* An infinite metric in one scenario no longer makes the whole analysis fail. Histograms show a limit
  that lies outside the data. Deleting an unknown tolerance is an error. Several layout defects on
  phones and on the Virtual assemblies, Worst case, Parts choice and Calibration screens.
* From a STEP file to a moving joint ([docs](docs/step-to-motion.md)). A STEP import used to be
  geometry only. Now the Mechanical model screen (or `motionproof model mechanism`) asks which
  parts move, finds the shafts that sit in bores, and builds the dynamics from the solids: joint
  axes from the bearing seats, masses and inertias from volumes and stated densities.
  `motionproof reference hinge` and *Use the example hinge* give an example file.
* Level B: tolerances change the real solids of a STEP import. A diameter, position or tilt
  tolerance on a cylindrical feature resizes or moves it on the B-rep, next to chamfers, keyways
  and cross holes too, and the result is measured again; a solid that does not measure as asked
  is refused with a reason. A joint moves to where its actual seats and journals are, in every
  scenario. New metrics `axis_offset`, `axis_tilt` and `min_running_gap`; a journal that binds
  in a misaligned seat although both diameters fit is a failure of category `alignment`. Virtual
  assemblies draws the changed parts and exports them as STEP (`motionproof assembly
  regenerate`). Models that do not use this keep their results and fingerprints bit for bit.
* **Fixed: wrong results for drives with a light rotor.** The position loop is sized for the whole
  joint but acts on the rotor. When the rotor was light for it (a gear ratio of 12 on a 1 kg arm,
  or a heavy payload), the explicit loop became unstable: the simulated motor chattered
  at its torque limit, and the results were wrong by a factor without any warning. An example:
  5.5 mm of positioning error and a saturated motor, where the converged answer is 0.74 mm at 9 %
  torque. The loop is now stable at any gain, and the time step is cut, with a note, when the
  rotor swings on the gearbox faster than the step. **Rerun experiments that reported a motor at
  its torque limit with a low gear ratio or a heavy payload.** Drives that were stable give
  bit-identical results. One published benchmark value changes (overload case, 0.355 to 0.608 rad).
* Sensitivity lists parameters that matter by the size of their deviation, whichever its sign,
  such as the position of a bearing seat. Their rank correlation is near zero, so the ranking
  alone hid them. On the Sensitivity screen, in reports and in `experiment analyse`.
* Fits can be added on the Tolerances screen for two mating features with diameter tolerances.
* Fixed: a detected cylinder at an angle to the coordinate axes had the wrong length, and two
  bearing seats on one axis were one feature.

* Optional drive physics, each off by default (existing models give bit-identical results):
  breakaway friction with a Stribeck fall to Coulomb friction (`static_friction`,
  `stribeck_velocity`, and the effect target `static_friction`); an open-loop stepper that
  lags by its load angle, feels cogging (`detent_torque`) and the driver's microstep resolution (`microsteps`), loses torque
  and lags in phase at speed through its winding time constant (`winding_inductance`) and loses whole electrical cycles under overload (`controller.kind:
  stepper`, metrics `steps_lost` and `stepper_load_angle_peak`, trace `load_angle`); an output
  encoder with a dual-loop set-point trim (with anti-windup) that corrects backlash and windup at rest
  (`controller.feedback: output`); encoder quantisation (`encoder_counts`); and mechanical end
  stops (`limits`, metrics `end_stop_hits` and `end_stop_impact_speed`); an electrical motor
  model, where torque constant, resistance and supply voltage add a back-EMF torque limit and
  the metrics `current_peak`, `copper_loss_mean` and, with a thermal resistance,
  `winding_temperature_rise`. Twenty-three closed-form tests
  in `tests/physics/test_drive_options.py`; see docs/dynamic-simulation.md.
* Frequency-response task (stepped sine): closed-loop gain and phase per frequency, with
  bandwidth, resonance frequency, peak gain and distortion (how far the response is from a
  sine) as metrics, a Bode plot on the Mechanical model
  screen and a warning when the motor saturates. Checked against the closed-form two-mass
  transfer function.
* `examples/drive_options/`: the reference elbow with a motor-encoder servo, a dual-loop servo
  and an open-loop stepper, and a parts choice where an output encoder competes with bearing
  and gearbox grades (with the synthetic costs, normal bearings + standard gearbox + output
  encoder is the cheapest qualifier). The output encoder cuts reversal lost motion from 5.8 to 0.08 mrad;
  the stepper shows a lightly damped magnetic resonance and starts losing steps between 4 and
  5 kg of payload held horizontal (synthetic design, assumed values).
* `motionproof model simulate MODEL TASK`: run one task on the nominal design from the command
  line; prints the metrics and, for a frequency response, a Bode table (`--json` for scripts;
  `--drives PATCH` for a what-if without changing the model file).
* Failure categories for the new metrics: step loss, end stop, thermal, dynamics.
* Clearer metric names in the web app ("end-effector error max", "FRF bandwidth").
* New operating condition `supply_voltage_scale` (for example a sagging battery): experiments
  can vary the motors' supply voltage, which acts through the back-EMF limit; a toggle in the
  experiment builder warns when no motor has an electrical model.
* Model readiness names drive settings that are ignored or clamped (supply voltage without
  kt and R, an encoder on an open-loop stepper, breakaway below Coulomb friction, ...); the
  Mechanical model screen shows them under the drive's controls.
* Calibration can fit breakaway friction and the bearing friction arm (a synthetic reversal
  recording recovers 0.8 N*m of breakaway friction within 10 %).
* Load-dependent bearing friction (`bearing_friction_arm`): friction grows with the joint's
  radial reaction force, so payload changes lost motion; metric `bearing_radial_load_max`. A
  tolerance can drive it (effect target `bearing_friction_arm`, a length).
* Parts choice options can change the drive train as well as tolerances (`drives`: a patch
  merged into the drive, for example `{shoulder: {controller: {feedback: output}}}`), so an
  output encoder or a different motor competes with tighter parts on the same scenarios. The
  web app's catalogue editor offers "+ output encoder" and "stepper instead" per option. Two
  options may not set the same drive field.
* Reports (JSON, Markdown, PDF) state the drive trains an experiment ran with: control
  (servo with motor or output encoder, or stepper), friction model, end stops, electrical terms.
* Task results can be downloaded as CSV (every trace column, plus gain and phase for a
  frequency response).
* What-if runs: "Run task" on the Mechanical model screen simulates the parameters on screen
  without saving them (`POST /tasks` takes optional `drives`), and keeps the previous run for
  comparison: previous values under each result and dashed previous traces and Bode lines.
* Mechanical model screen: a Control, friction and end stops panel with a drive-train chain
  diagram; a stepper load-angle chart; an "unsaved changes" marker; single-column forms on narrow screens.

* Parts choice in the web app (Optimisation, Parts choice): a catalogue editor with per-option
  tolerance changes and batch CSV upload; a verdict panel; each combination's pass-rate interval
  drawn against the target; cost against pass rate; and paired slot effects. It runs through
  `POST /experiments/{id}/optimise` with `kind: "procurement"`. Combinations now run in
  parallel with per-combination progress and cancellation (CLI too), and the record keeps the
  catalogue it ran with. The web run reproduces the CLI numbers of docs/parts-choice.md
  exactly (runs 1 and 4 checked).

* `motionproof procure`: parts choice. Give it part options per slot (bearings, gearbox
  supplier, ...) with costs per assembly, a budget and a motion target; it simulates every
  affordable combination on shared seeded scenarios and reports cost, pass rate, Wilson
  interval and a verdict (QUALIFIES, FAILS, UNDECIDED, OVER BUDGET). It recommends the
  cheapest qualifying combination or says that none qualifies. `--batch` swaps in a
  supplier's measured batch. Example with synthetic costs and batches in
  `examples/procurement/`, walkthrough in docs/parts-choice.md.

* README opens with a 45-second demo (`docs/images/demo.gif`): a fresh workspace, the
  64-scenario Robustness result, the failed assemblies, the replay of one reversing, and the
  1000-assembly simulation result. Recorded with `frontend/tools/record-demo.mjs` and
  assembled by `frontend/tools/demo_gif.py`.

* X13, prepared and **not run**: transmission error of a cycloidal drive at unseen load, speed
  and temperature (DaRUS-4454). Protocol committed (88cc558) before any data file was opened.
  Adds the `stuttgart-cycloid` adapter (1.48 GB, MD5-verified) and
  `motionproof external validate cycloidal-te`, tested on synthetic fixtures only. It gives no
  verdict on a partial import.
* External validation: acceptance criteria that are checked one by one, the result line and
  per-file errors now appear in the run report, the results file, the CLI and the web screen.
  A dataset import started in the web app shows its progress and can be cancelled; files
  already imported are kept.

* X12, a blind test: the X11 v2 servo-plus-gravity model, unchanged, on six Unitree G1 leg
  joints, committed (d79dd36) before any leg file was downloaded. PASS on all six: hip pitch
  0.32×, hip roll 0.42×, hip yaw 0.50×, knee 0.23×, ankle pitch 0.21×, ankle roll 0.25×. The
  same split without the sag term would fail on hip pitch (0.78×).
* X11 v2 (not blind): the X3 servo model plus the gravity sag of the links each joint carries,
  identified on the multisine trials of all three poses. PASS on all four arm joints (elbow
  0.22×, shoulder pitch 0.49×, roll 0.47×, yaw 0.45×). v1 stays on record as a FAIL.

* X11, a blind test: the X3 servo model, unchanged, on four Unitree G1 arm joints (Anchor-Lab
  single-joint trials), committed (4c15035) before any G1 file was downloaded. FAIL: elbow
  0.24×, shoulder roll 0.52×, shoulder yaw 0.48× pass; shoulder pitch 0.67× does not (needs
  ≤ 0.6×). The servo loop is compiled with numba when it is installed (`external` extra),
  bit-identical to the Python loop and about 45 times faster; X3 and X10 results unchanged.

* `motionproof external benchmark` runs independent protocols in worker processes, and the
  SO-101 servo simulation loop no longer calls numpy per step: the full external suite takes
  about 2 minutes instead of over 10, with bit-identical results.

* X10, a blind test: the X3 servo model, unchanged, on SO-101 base rotation, wrist pitch and
  wrist roll, committed (c198a7d) before their identification trials were downloaded. PASS:
  0.273×, 0.349×, 0.107× baseline.

* X9, a blind test: the X4 multibody-gravity idea on the UR5 joint currents (NIST), committed
  (99d4c20) before any fit. FAIL: J1–J5 pass (0.32–0.79× baseline), J6 0.98×. Friction carries
  most of the gain on this robot; coupled gravity adds to it on J2–J5.

* X8, a blind test: the X1 v4 transmission-error model, chosen on Stäubli axes 2 and 3, applied
  unchanged to axis 1. The protocol was committed (40d911f) before any axis 1 file was
  downloaded. PASS, 0.223× baseline; without the windup term the same fit gives 0.863×.
* X7 checked against the print files: planet shafts and bearing seats are drawn without
  clearance, so pin or bearing play cannot explain the missing backlash; X7 is not revised.

* Product screenshots, homepage images and the workflow tour retaken with the current engine
  (reference run 73.9 % pass, real benchmark timings). `frontend/tools/capture-screens.mjs` now
  also waits for "Analysing", so a screen is not captured before its analysis finishes.

* External benchmarks X1 and X4 revised (not blind; the earlier runs stay on record as
  superseded). X1 `transmission-error-v4` adds the gearbox windup under viscous friction, which
  the v3 residuals showed growing linearly with speed: axis 3 0.82× to 0.28× baseline, PASS.
  X4 `kuka-inverse-v2` adds multibody gravity coupling (q2 + q3, wrist on A5): A2, A3, A5 pass,
  all axes 0.66–0.80×, PASS; friction alone gives 0.69–0.88×, reported alongside. X5
  `nist-tracking-v2` adds the position loop's acceleration lag: J3 and J4 now pass, J2, J5, J6
  do not, still FAIL. X2 stays FAIL: its torque is dominated by a ~200 Hz oscillation no joint
  model predicts, and the stand's friction is about 0.1 N·m.

* Friction windup is now kept: a stuck output is held until the torque on it exceeds friction,
  and the sliding friction constraint is stiff. Before, MuJoCo's soft friction let trapped
  spring preload creep out and reversal lost motion sat at the backlash; it now reaches about
  90 % of backlash + 2·friction/stiffness. This changes simulation results wherever output
  friction and a load reversal meet, including the README reference run (re-run).
* Planetary stages take two more lost-motion sources: `carrier_pin_clearance` (planet pin in
  its carrier hole) and `sun_coupling_play` (torsional play between motor shaft and sun).
  Both are optional; existing models are unchanged.
* Not done on purpose: X7 is not re-run with these. Its protocol fixed the model inputs, and
  adding terms after seeing that result would be fitting to it.
* External benchmark X7 (not blind): the planetary backlash model against the published
  COMPAct 3D-printed planetary gearbox (arXiv:2510.07197, design files MIT, pinned commit). The
  geometry is measured from the print files; the tolerance model is the project's FDM
  assumption of 2026-11-15, unchanged. Predicted 1.4 to 5.5 mrad (5 to 95 %), published
  10.3 mrad: FAIL. `motionproof external import compact-sspg`, then
  `motionproof external validate compact-sspg-backlash`.
* `motionproof hardware predict` records the predicted lost motion of a rig test (5 to 95 % over
  virtual copies, an acceptance margin, the model fingerprint and a hash) before measuring;
  `motionproof hardware check` applies it unchanged to the measured analyses and rejects an
  edited prediction or a different test. Tested with the simulated device only; no rig has been
  measured.
* README: a Limitations section.
* The Demo project now includes a finished 64-scenario reversal experiment, computed on first
  start.
* `Dockerfile`, and a `docker` workflow that builds and starts the image and publishes it to
  `ghcr.io/capedcrusader77/motionproof` for version tags and manual runs.

## 0.4.0 - 2026-11-24 - accounts, interface and reproducibility

* Vercel: `vercel.json` and `.vercelignore` deploy the web app alone and forward `/api/*` to a
  backend hosted elsewhere (the backend's dependencies, about 1.07 GB, exceed Vercel's 500 MB
  Python function limit). See `docs/hosting.md`. Not deployed or tested on Vercel.

* First start on your own computer adds a Demo project holding the reference design, once.
* No sign-in on your own computer: `motionproof serve` on 127.0.0.1 opens straight into the
  workspace of the first account (a fresh workspace gets an administrator nobody signs in as) and
  answers only to `localhost` names, so a web page cannot reach it by rebinding its own name.
  `--production` and non-loopback hosts still require sign-in; `--require-sign-in` restores it.
* Hardening for a server other people can reach (`docs/hosting.md`, `motionproof serve
  --production`): Secure cookies, closed registration, HSTS, no API docs page, no serial devices
  on the server, a strict Content-Security-Policy (all 29 screens run with no violations),
  `X-Frame-Options`, `nosniff`, `Referrer-Policy`, a same-origin check on state-changing requests,
  no `server:` banner, per-address limits on failed sign-ins and new accounts, 4 jobs per account,
  scrypt cost raised from 2^14 to 2^16 (old accounts rehashed at their next sign-in), auth events
  logged, `/system` hides the server path from members.
* Fixed: the hardware test route opened any path given as `device` as a serial port; it now accepts
  only the ports the server lists, and only when serial devices are allowed. Dataset downloads
  need the administrator.
* Accounts: `motionproof account create|reset-password|list` (with `--password-stdin`), an
  Add account form for the administrator, and the sign-in page hides "Create an account" when
  registration is closed.
* Deployment files in `deploy/` (Caddyfile, systemd unit, environment example), Dependabot, and a
  CI job that fails on known vulnerabilities in the Python and JavaScript dependencies.

* AI assistant: optional cloud providers besides local Ollama (`MOTIONPROOF_AI_PROVIDER=anthropic`
  or `openai`, any OpenAI-compatible endpoint). The API key comes from the server's environment
  only and never reaches the browser, a response or an error message; keys are only sent over
  https; a per-account daily limit (default 30) is counted before each request; the Reports panel
  and Settings say where data goes. See `docs/ai-assistant.md`.

* Themes: dark is a near-black neutral with rounded cards, light is a blue-grey ground with white
  shadowed cards and a navy sidebar. A DOM contrast audit (`frontend/tools/audit-contrast.mjs`,
  439 panels and rows on ten screens) now passes in both themes; faint text, status colours and
  the sidebar were darkened or lightened to reach 4.5:1, and the breadcrumb no longer greys out
  the "Synthetic" badge.
* README cut to one scannable page (88 lines): pitch, the four steps, one real run, the flow, the
  app tour, quick start and a table of links. The feature table, the SDK example, the verification
  notes and the development commands moved unchanged into `docs/features.md`, `docs/python-sdk.md`,
  `docs/verification.md` and `docs/development.md`.
* README screenshots, the tour GIF and the homepage screenshots retaken in the current dark
  theme with `frontend/tools/capture-screens.mjs` and `scripts/make_tour.py`.

* Accounts: `POST /api/v1/auth/register|login|logout`, `GET /auth/me`; scrypt password hashes,
  random session tokens stored only as SHA-256, HttpOnly SameSite=Strict cookie (Secure over
  HTTPS), 14-day sessions, sign-in throttling. Every other route needs a session.
* Per-account workspaces (the first account keeps the workspace root, later accounts use
  `users/<id>/`) and private background jobs.
* `GET /health` answers only `{"status": "ok"}`; versions, workspace path, job count and AI
  status moved to `GET /system`, behind sign-in.
* Web app: sign-in and account creation against the server, a chooser instead of disabled
  navigation (lists the workspace's projects, models and experiments), dark theme by default,
  3D screens loaded on demand, and a live long-exposure of the reference gearbox's planet
  motion on the sign-in page.
* Benchmarks: `publish.py --help`; published results contain no timings or run date, so two
  runs give byte-identical files; the reference STEP file has a fixed header timestamp.
* Sobol sensitivity: percentile bootstrap intervals when BCa is undefined.
* Accounts: change password (other sessions signed out), delete own account, administrator
  (first account) lists accounts, sets passwords and deletes accounts; sign-in throttle kept in
  `auth.db` across restarts. Account panels in Settings.
* Experiments of 100 scenarios or more run in worker processes (`--workers`,
  `MOTIONPROOF_WORKERS`, default half the cores, at most 4) with records identical to a
  one-process run; 400 reference scenarios took 105 s instead of 215 s on the development laptop.
* E2E: process batch, adaptive experiment and degradation projection launched from the UI, and
  the account panel (13 tests).
* README rebuilt around a real 1000-assembly run (`scripts/make_title_anim.py`,
  `scripts/make_result_figures.py`).

## Unreleased - external experimental validation

* `motionproof/external_validation`: adapters for NVIDIA Anchor-Lab (Apache-2.0), Stuttgart
  DaRUS-5760 transmission error (CC BY 4.0), NIST UR5 accuracy degradation and the KUKA KR300
  identification benchmark; download only on explicit import, checksum verification,
  immutable originals, SI signal schema that rejects missing samples, time alignment without
  extrapolation.
* Pre-registered protocols X1–X6 with fixed splits by whole trial, leakage guard, baselines and
  acceptance criteria; run records with checksums, trial IDs, parameters, identifiability,
  metrics, plots and reproduce commands (`validation/external/`).
* Results: X3 PASS; X1, X2, X4, X5 FAIL; X6 INSUFFICIENT DATA (`EXTERNAL_VALIDATION_RESULTS.md`).
* CLI `motionproof external ...`, API `/api/v1/external/*`, External validation screen,
  optional extra `external` (pyarrow).

## Unreleased - validation and hardening

Tooling for physical validation (no physical measurement has been made yet), a published
benchmark package and software hardening.

* Physical rig: `SerialDevice` (pyserial, optional `hardware` extra) with keep-alive, silence
  watchdog and explicit `done`/`stopped`/`fault` status; ESP32 firmware sketch
  (`hardware/firmware/motionproof_rig`, not compiled); build and test procedure
  (`docs/rig-build-and-test.md`); rig test files for the forearm elbow.
* Model-independent session analysis (`motionproof hardware analyse`): positioning error at each
  settle point, lost motion, repeatability, encoder resolution, measured ratio from same-flank
  settle pairs with an explicit flank assumption.
* Measured dimensions: CSV schema with instrument and resolution, `motionproof measurements
  template|summary|apply|evaluate` (Cp/Cpk, resolution check, measured distributions written to
  a new model file, per-part evaluation); the original model is never overwritten.
* Engineering Challenge yield cost model: cost per accepted part = (unit + inspection cost) /
  yield from a measured or specified process spread; accepted parts follow the process normal
  truncated to the specification. Closed-form test and benchmark M checks; fill-in template
  `examples/forearm_elbow/challenge_yield_TEMPLATE.yaml` refuses to run until real values are
  entered.
* Benchmark package `benchmarks/`: input models, raw SYNTHETIC data, suite output, file hashes and
  `reference_calculations.py`, an independent NumPy/SciPy implementation that does not import
  MotionProof; `publish.py` cross-checks 57 quantities and rewrites `BENCHMARK_RESULTS.md`.
* Hardening: `mypy --strict` clean; CLI `--help` contract over every command; API contract (no
  route answers 5xx to bad input, collection routes succeed on an empty workspace); Playwright
  end-to-end tests against the real backend (`npm run e2e`); frontend `npm run typecheck`
  covers the E2E sources; CI on Windows and Linux with lint, types, tests, benchmark
  regeneration and E2E. CLI configuration errors list each invalid field.

## 0.3.0 - 2026-11-15

Advanced upgrade.

* As-built inspection: PLY/PCD/XYZ/CSV/STL/OBJ point clouds with explicit units, cleaning,
  datum and trimmed point-to-plane ICP registration with locked DOF and quality gating,
  deviation heatmaps with coverage, cylinder fits, approval workflow, as-built variants.
* Process-aware manufacturing: hierarchical variance sources, shared setup errors, drift and
  tool life, virtual batches, variance components, control charts, assembly impact.
* Adaptive experiments: Gaussian-process active learning with input screening and Q2-gated
  stopping; observed and predicted results kept apart.
* Workspace reliability maps with Level 2 checks; lifetime degradation projections;
  multi-fidelity Level 1 model with discrepancy and sufficiency rule; root-cause analysis with
  counterfactual reruns.
* Hardware in the loop: JSON-lines protocol, simulated device with fault injection, optional
  serial device, software safety monitor, session CSV and comparison.
* Engineering Challenge: cost minimisation under a Clopper-Pearson reliability constraint
  with Level 2 verification.
* Benchmark suite A-N writing BENCHMARK_RESULTS.md; model trust panel; command palette;
  11 new screens.

## 0.2.0 - 2026-11-15

First functional version of the tolerance-to-dynamics workflow.

* Model schema with features, datums, tolerances, correlations, fits, gear stages and drives.
* CAD import for STEP, STL, OBJ, URDF and MJCF; cylinder detection; exact fit measurement.
* Distributions, Gaussian-copula sampling, five sampling designs, Cp/Cpk.
* Virtual as-manufactured variants (Level A for the reference design, Level C elsewhere).
* Planetary lost-motion model and drive-train dynamics on MuJoCo with five task types.
* Experiments with immutable manifests, resume and exact replay.
* Robustness statistics, sensitivity, worst-case search, failure minimisation, allocation
  screen, design comparison, calibration with holdout.
* REST API, CLI, Python SDK, React application, reports in four formats.
* Synthetic NEMA 17 planetary-joint reference design and a 1,000-scenario example.

## 0.1.0 - 2026-11-14

Environment set-up and the CAD-to-MuJoCo verification script (23 checks).
