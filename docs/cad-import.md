# CAD import

| Format | What is read | Units |
|---|---|---|
| STEP | Solids, volume, area, bounding box, centre of mass, validity; part names when the assembly structure matches the solid count | Millimetres (OpenCascade converts using the units in the file) |
| STL, OBJ | One mesh: watertightness, winding, volume when closed | **Unknown** unless you state one; nothing is scaled or guessed |
| URDF, MJCF | Bodies, joints, masses via MuJoCo; geometry meshed for display | SI |

The original file is copied to `original/` and never changed. Mass is undefined for STEP and
mesh imports until a density is stated, because they carry no reliable one. Import failures say what is wrong and what
to do (for example "contains no solid bodies: export solids from the CAD system").

From a URDF or MJCF file only bodies, masses, joints, their limits and springs are used. Its
actuators, gravity compensation, the armature of driven joints and all contacts are switched off:
the drives you define move the joints and carry the load, and collision shapes, which usually
overlap around the joints, would push the links apart. The readiness report names what was left
out. Fixed geometry, such as the base link of a URDF, is drawn as *fixed parts*.

Under **Mechanical model**, every joint of the import can be given a drive, held at a position or
left free, and the point whose position error is reported can be chosen (default: the origin of the
last link).

Fusion 360: export MJCF with an existing add-in (ACDC4Robot or Fusion2Mujoco) and import that
file together with its meshes. This path has not been tested with a real Fusion assembly.

A STEP import is geometry only until you state what moves. **Mechanical model** then builds the
dynamics from the solids: joint axes from shafts that sit in bores, masses and inertias from the
stated densities ([from STEP to motion](step-to-motion.md)). The exact solid of every part is kept in
`geometry/brep/`, so tolerances can change it. A mesh import (STL, OBJ) stays geometry only;
simulation needs a STEP, URDF or MJCF model.
