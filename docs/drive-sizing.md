# Loads and drive sizing

What does a task ask of every joint, and can the motor do it? This is answered without a simulation, in
a fraction of a second, and before any drive exists.

* **Web app**: *What this task asks of the drives*, at the end of the Mechanical model screen. It
  follows the task and the drive on screen, saved or not.
* **Command line**: `motionproof model loads MODEL TASK.yaml [--joint J]`
* **Python**: `motionproof.transmissions.sizing.requirements(model, task)`

## How it is worked out

The machine is moved exactly along the commanded path, and inverse dynamics (MuJoCo) gives the torque
or force at every joint: weight, inertia, the coupling between joints, springs of the model, payload.
Links and gearboxes are rigid. Joints without a drive stay where they are.

With a drive, the load is carried through to the motor shaft: friction, viscous damping, the mesh loss
`(1 - eta)|torque|`, which costs the motor torque when it drives and saves some when the load drives it,
the ratio, and the rotor's own inertia. Three shares are given, each of what the motor has:

| Share | Of |
|---|---|
| Peak torque | the torque-speed curve at the speed of that moment, back EMF included |
| Continuous | the continuous torque, against the RMS over the task |
| Speed | the top speed |

*Ratios that do* is the range of gear ratios with which all three stay below 100 %. Too low a ratio lacks
torque, too high a ratio lacks speed, and so does one whose rotor eats up the torque.

## A drive to start with

*Add drive* and *Drive all free joints* (or `motionproof model drives MODEL --save`) give a joint a drive
that can move it, so that the first run says something. **The values are invented** and marked as
*assumed*. Replace them with data sheet values before you draw conclusions.

* Peak load: the limit the URDF or MJCF file states for that joint. Without one, 1.5 times what the
  joint needs at its worst of 200 poses, with 0.2 kg at the tool, plus a brisk move.
* Ratio: a motor speed of 300 rad/s at the fastest move. For a sliding joint, the lead of a screw.
* Rotor inertia, stiffness, continuous torque: common proportions of servo drives.

## Checks

`tests/physics/test_sizing.py`: the textbook equations of a two-link arm with its centrifugal and
Coriolis terms; a weight on a screw; power flowing backwards through a gearbox. The simulation computes
the motor torque in another way, from the spring between rotor and link, and agrees within 3 % on peak
torque, RMS torque and speed. At both ends of the range of ratios the simulated motor starts to saturate.

## Limits

No backlash, elasticity, settling or resonance: a motor that passes here can still miss the accuracy.
The simulation decides that. Continuous torque is a simple RMS over one task, without a thermal model of
the motor (see [optional drive physics](dynamic-simulation.md#optional-drive-physics) for one).
