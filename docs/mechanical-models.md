# Mechanical models

A model file (`model.yaml`) declares the source geometry and dynamics, features, datums,
tolerances, correlations, fits, radial supports, gear stages, drives, held joints, effects, the
end effector and simulation settings. `motionproof model validate` checks it.

| Fidelity | Contents | Status |
|---|---|---|
| F1 geometry and kinematics | Transforms, dimensional variation, fits, clearance, interference | Implemented |
| F2 reduced-order dynamics | Rigid bodies, motor limit, gearbox ratio, backlash, stiffness, efficiency, friction, payload; optionally breakaway and load-dependent bearing friction, open-loop stepper, output encoder, encoder resolution, end stops, electrical and thermal motor terms | Implemented |
| F3 contact and compliance | Gear mesh, bearing contact, elastic deformation | Not implemented |
| F4 structural and thermal | FEA coupling | Not implemented |

Every result carries the fidelity that produced it. Only revolute joints can be driven. Joints
listed under `held_joints` are locked at a fixed angle (an ideal servo).

Motor data are user input: continuous and peak torque, maximum speed, optional torque-speed
curve, rotor inertia, friction torque, source and confidence; optionally torque constant,
winding resistance and inductance, supply voltage and thermal resistance. MotionProof supplies no
manufacturer data; the reference design's motor values are labelled assumed.

Effects bind a tolerance to a joint parameter: `backlash`, `efficiency`, `stiffness`,
`friction`, `static_friction`, `bearing_friction_arm`, `damping`, `radial_play`, `tilt_x`,
`tilt_y`, `offset_x`/`_y`/`_z`, `zero_offset`, `torque_scale`. The drive options and their
checks are in [dynamic simulation](dynamic-simulation.md#optional-drive-physics).

For a STEP import, `mechanism` states the moving parts and their materials, `joint_axes` the seats and
journals that carry each joint, and `geometry_effects` what a tolerance does to a cylindrical
feature ([from STEP to motion](step-to-motion.md)). These need no effect: the joint moves to where
its real features are.
