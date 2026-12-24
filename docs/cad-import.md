# CAD import

| Format | What is read | Units |
|---|---|---|
| STEP | Solids, volume, area, bounding box, centre of mass, validity; part names when the assembly structure matches the solid count | Millimetres (OpenCascade converts using the units in the file) |
| STL, OBJ | One mesh: watertightness, winding, volume when closed | **Unknown** unless you state one; nothing is scaled or guessed |
| URDF, MJCF | Bodies, joints, masses via MuJoCo; geometry meshed for display | SI |

## Robots: URDF and MJCF

A robot description is a folder: the model file names meshes in subfolders, by a ROS path
(`package://panda_description/meshes/...`) or through `<include>`.

* **Web app**: drop the folder, or *choose the folder*. All its URDF and MJCF files are listed, with
  the likeliest one selected.
* **Command line**: `motionproof model import path/to/robot.urdf my-model`. Files are looked up
  relative to the model, in the packages above it, and by name below its folder.

What you get:

* One self-contained model file. Includes are merged, meshes and textures are left out, and masses and
  inertias that MuJoCo computes from meshes are written down. The file is compiled again and compared
  with the original before the import succeeds. The files it came from are kept in `original/`.
* A picture from the visual shapes, or from the collision shapes where the visual ones are missing or
  in a format that MuJoCo cannot read (`.dae`). STL (binary or text), OBJ and MSH can be read.
* A missing mesh is no obstacle when the file states the mass of that link. When the mass would have
  to come from the mesh, the import says which file is missing.
* Mistakes that published URDF files often contain are put right, and the import says which: an inertia
  that no solid can have, a mass without an inertia, a moving link without mass, vectors with commas
  or too many numbers. A stated mass is never changed.
* Bodies and joints without a name get one (`joint_3`). A base that floats in the file is held in
  place, because contacts with the ground are not simulated.
* A xacro file must be expanded first: `xacro robot.urdf.xacro > robot.urdf`.

An upload can only refer to its own files, never to files of the server.

Checked on published files. The 15 arms and robots of robosuite 1.5 and the Fetch and Franka scenes of
gymnasium-robotics 1.4 all load; of 121 URDF and MJCF files that come with PyBullet, 108 do. The others
are damaged XML, unresolved xacro, formats that MuJoCo has dropped, or scenery. With
[suggested drives](drive-sizing.md#a-drive-to-start-with), the holding torques of the first seven joints
of 52 of these machines agree with a separate calculation from masses, centres of mass and springs
within 0.5 % of the largest load. One more has a link too light for any drive to turn, and says so.

The original file is copied to `original/` and never changed. Mass is undefined for STEP and
mesh imports until a density is stated, because they carry no reliable one. Import failures say what is wrong and what
to do (for example "contains no solid bodies: export solids from the CAD system").

From a URDF or MJCF file only bodies, masses, joints, their limits and springs are used. Its
actuators, gravity compensation, the armature of driven joints and all contacts are switched off:
the drives you define move the joints and carry the load, and collision shapes, which usually
overlap around the joints, would push the links apart. The readiness report names what was left
out. Fixed geometry, such as the base link of a URDF, is drawn as *fixed parts*.

Under **Mechanical model**, every joint of the import can be given a drive, held at a position or
left free (new drives get [values to start with](drive-sizing.md#a-drive-to-start-with)), and the point whose position error is reported can be chosen (default: the origin of the
last link). A task that sends a joint past the end of its travel says so in the result.

Fusion 360: export MJCF with an existing add-in (ACDC4Robot or Fusion2Mujoco) and import that
file together with its meshes. This path has not been tested with a real Fusion assembly.

A STEP import is geometry only until you state what moves. **Mechanical model** then builds the
dynamics from the solids: joint axes from shafts that sit in bores, masses and inertias from the
stated densities ([from STEP to motion](step-to-motion.md)). The exact solid of every part is kept in
`geometry/brep/`, so tolerances can change it. A mesh import (STL, OBJ) stays geometry only;
simulation needs a STEP, URDF or MJCF model.
