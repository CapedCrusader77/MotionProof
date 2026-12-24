# Linear axes

A joint can slide as well as turn: a carriage on a ball screw, a belt or a rack, a ram in its
bushings, the Z axis of a gantry. It goes through the same steps as a joint that turns; its
quantities are metres and newtons.

## The drive

```yaml
drives:
  x:
    motor: {continuous_torque: 0.3, peak_torque: 0.9, max_speed: 400, rotor_inertia: 2.0e-5,
            source: data sheet, confidence: specified}
    gearbox:
      ratio: 1                   # motor turns per turn of the screw or pulley
      travel_per_rev: 0.005      # m per turn: the lead, or belt pitch x pulley teeth
      stiffness: 4.0e7           # N/m along the axis: screw, nut and support bearings in series
      backlash: 1.2e-5           # m
      efficiency: 0.9
      thermal_expansion: 11.7e-6 # 1/K, optional
      source: data sheet
      confidence: specified
    friction: 12                 # N, of the guide
```

`travel_per_rev` is what makes the drive linear. It must be there for a prismatic joint and must
not be there for a revolute one; a mismatch is refused. Everything of the
[optional drive physics](dynamic-simulation.md#optional-drive-physics) works on a linear axis too:
an open-loop stepper, breakaway friction, end stops (`limits` in m), and an output encoder, which
is then a linear scale (`encoder_counts` per metre).

`bearing_friction_arm` is the friction coefficient of the guide here: it multiplies the load across
the axis. Planetary stages may sit before the screw; their backlash is converted by the lead.

## What makes an axis miss

| Cause | How to state it | Effect |
|---|---|---|
| Lead error, wrong belt pitch | effect target `lead_error` (`mm/m`, `um/m`, `ppm`) | grows with travel. ISO 3408-3 class C7, 52 um in 300 mm, is 0.173 mm/m |
| Wobble of the screw, pulley eccentricity | `periodic_error` (a length, the amplitude) | repeats with every turn |
| Play of the nut | `backlash` | lost when the direction changes |
| Friction against a springy screw | `friction`, `stiffness` | up to 2 x friction / stiffness lost on a reversal |
| Warm screw | operating condition `temperature_change` (K) with `thermal_expansion` | a lead error; the zero position (fixed bearing) stays |
| Play of the guide | a `radial_supports` entry, `bearing_span` = distance between the bushings | the carriage drops by half the play and leans by play / span; the tool, away from the guide, moves with it |
| Guide out of square | `tilt_x`, `tilt_y`; from STEP, the real position of the seats | the travel itself points elsewhere |

A motor encoder sees none of them. A linear scale sees those along the travel, but not those
across it.

## Results

Metrics of sliding joints have names of their own, so that a length is never compared with an
angle: `travel_error_final`, `travel_error_max`, `travel_lost_motion`, `travel_backlash`,
`travel_tracking_error_max` and `_rms`, `travel_deflection_max`, `travel_speed_max`,
`travel_acceleration_max`, `travel_settling_speed_final`, `travel_impact_speed`. Errors at the end
effector keep their names. The web app shows millimetres, micrometres and newtons.

## From STEP

Under *What carries the joint*, choose that the part **slides along this axis**. The axis is the line
through the chosen seats, as for a hinge. On the command line, `motion: prismatic` in the mechanism
file. *Use the example linear axis* and `motionproof reference slide FILE.step` give an example.

Whether the journal binds is judged for a part that slides: seat and journal keep their directions,
so only the difference of their errors takes up clearance.

## Worked example

Which upgrade of a linear axis is worth buying: a ground screw, a preloaded nut, a linear scale or
two dowel pins? [`examples/linear_axis/results.md`](../examples/linear_axis/results.md)

## Checks

`tests/physics/test_linear_axis.py`, against hand calculations: holding torque `M g p / 2 pi` and sag
`M g / k`, lost motion between `b` and `b + 2 fc / k`, motor speed and acceleration of a move, lead
and periodic error, stepper load angle on a screw, guide friction, leaning carriage, end stops. A
turning joint on a sliding one keeps both sets of units apart.
`tests/integration/test_linear_axis_workflow.py`: the tool error of the STEP example from the
geometry, in every scenario; calibration of a lead error from a position recording.

## Limits

* The time step is cut until it resolves the carriage on the screw's stiffness, so a stiff axis takes
  a few times longer to simulate than a robot joint. Friction windup of single reversals can still be
  off by up to a fifth of `2 fc / k` (median 2 %).
* The screw is a spring of constant stiffness: nut position, whip and torsion are not modelled.
* A carriage on two parallel rods is guided by one of them; the second only keeps it from turning.
* The binding check uses the drawn position: how much of the ram is engaged is not followed along
  the stroke.
* The rig protocol measures angles; record a linear axis with your own equipment and use
  [calibration](physical-calibration.md).
