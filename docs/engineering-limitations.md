# Engineering limitations

MotionProof is not a substitute for engineering approval. It does not certify structural
strength, fatigue life, thermal behaviour, material failure, manufacturability or real-world
reliability.

* Rigid multibody dynamics with a reduced-order drive train. No gear-tooth contact, no bearing
  contact, no structural deformation, no thermal effects, no wear.
* Backlash is a lost-motion relation from centre distance and clearance. Tooth profile, pitch
  and lead errors are not modelled; load sharing between planets is ignored.
* Radial play uses a fixed worst-case seating of the shaft. A joint carried by real seats uses the
  line through their actual centres instead; its bearings have no stiffness of their own.
* Static friction is a stick/slip switch. A breakaway level with a Stribeck fall to Coulomb
  friction is optional; there is no pre-sliding displacement.
* The motor is a position-controlled torque source within its torque-speed limit, or optionally
  an open-loop stepper that can lose steps, with cogging and an inductive torque roll-off.
  The winding temperature follows copper loss through one or two lumped bodies; no iron losses, no
  heat from the gearbox, and the torque does not fall when the magnets are warm.
* Geometric tolerances are scalar deviations, not full GD&T zones.
* Real geometry varies per part for the parametric reference design (Level A) and for cylindrical
  features of STEP imports (Level B). Planes, gear teeth and free-form surfaces of imported parts
  keep their drawn shape. Errors over several parts in series are tolerances that all act on the
  feature carrying the joint; the stack is not found from the assembly.
* Revolute and prismatic joints can be driven; planar, pin-slot and ball joints cannot. Payload, speed
  scale, supply voltage and the temperature of screws and belts vary as operating conditions.
* Parts pass through each other: contacts are not simulated, and collision shapes of an imported
  URDF or MJCF file are ignored.
* Worst-case results are the worst found within a search budget.
* Nothing has been validated against physical measurements. The reference design is synthetic
  and its numbers are assumptions.
* Fusion 360 integration has not been tested.
