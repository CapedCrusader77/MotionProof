# Virtual as-manufactured assemblies

A variant is one set of actual dimensions drawn from the tolerance distributions, together with
everything derived from it. Each derived quantity is labelled with the level that produced it.

| Level | Meaning | Available for |
|---|---|---|
| A | Solids are regenerated with the actual dimensions and measured with OpenCascade (diameters, hole-pattern shift, radial clearance, exact minimum distance, interference volume) | The parametric reference design |
| B | Cylindrical features of imported solids are resized and moved on the B-rep and measured again; the joint axis follows the features that carry it | STEP imports ([from STEP to motion](step-to-motion.md)) |
| C | A documented reduced-order relation; geometry is not regenerated | Every model |

Level B in short: a diameter, position or tilt tolerance on a detected cylinder changes the real
solid. When the feature is a bearing seat or a journal of a joint, the joint axis moves with it in
every simulation, and a journal that no longer clears its seat over a full turn is an assembly
violation (`alignment`). See [from STEP to motion](step-to-motion.md) for the relations, the checks
on each solid and the limits.

Level C relations:

* Fit clearance = bore − shaft (diametral); state clearance, line or interference; violation
  when interference exceeds the allowed value.
* Radial play = bearing internal clearance + positive fit clearances. The shaft is seated in a
  worst-case position: dropped by half the play and tilted by play ÷ bearing span.
* Gear-stage backlash and binding (see `gearbox-modelling.md`).
* Direct effects: a tolerance added to, set as, or scaling a joint parameter (backlash,
  efficiency, stiffness, friction, tilt, offset, zero offset, torque scale).

The viewer overlays the variant on the nominal assembly. Misalignments of a few micrometres are
invisible, so the overlay magnifies the pose deviation by a factor you choose; the factor is
shown in the legend. For the reference design, regenerated diameters are reported as numbers, not
drawn. For a STEP import, *Real solids* draws the changed parts themselves.
