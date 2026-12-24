# Error budget by mechanism

`motionproof/sensitivity/mechanisms.py`. Sensitivity ranks the *dimensions* of a machine. An error
budget asks for the *mechanisms* behind them: is it the dead band of the gears, the windup of the
gearbox, friction, a joint axis that lies elsewhere, or the lead of a screw? The answer decides
between a preloaded gear pair, a stiffer gearbox, a better bearing seat and an encoder on the output.

## What is computed

A task is simulated as the machine is, and then again without each mechanism, all others left in:

| Mechanism | Taken out by | What an engineer does about it |
|---|---|---|
| Backlash | no dead band | preload the gears, or measure position at the output |
| Windup | a gearbox ten times as stiff (a tenth is left) | a stiffer gearbox or screw, or less load |
| Friction and losses | no Coulomb, breakaway, bearing and viscous friction, efficiency 1 | other bearings, seals or lubrication |
| Position of the axis | no tilt, offset or carriage tilt, and features where the CAD has them | closer bearing seats and bores |
| Error of the transmission | no gear harmonics, lead error or periodic error | a better gear or screw class, a correction table |
| Zero offset | none | homing against a better reference |

Two numbers are given for each: the result **without** it, which is what curing it alone would gain,
and the result with it **alone** in an otherwise ideal drive train. What stays when all of them are
taken out is the tracking error of the controller and the limits of the motor.

**The parts need not add up**, and nothing is spread over them to make them. Friction holds the
windup of the gearbox and the flank on which the gears rest; without either there is no lost motion
for it to make. Curing backlash and curing friction then both remove the same share.

**Why windup is only cut to a tenth.** An infinitely stiff gearbox cannot be simulated, and a very
stiff one is no cure to compare with: its flanks hit harder when the load changes sides, because the
peak torque grows with the root of the stiffness. At 100 times the stiffness, 23 of 34 assemblies of
the reference design that met every requirement missed the one on the motor torque, with their
position errors unchanged. At ten times, none did.

## One machine

The screen *Error budget* (stage Model) takes the nominal design, or the assembly chosen last under
Results. On the command line, with a task file as for `model simulate`:

```bash
motionproof model budget model.yaml task.yaml --metric direction_error_ee
```

The reference joint in a reversal with 0.2 kg: the direction error is 2.04 mm. Without backlash
0.03 mm are left, without friction 0.60 mm, with a gearbox ten times as stiff 1.95 mm, and with a
perfect joint axis 2.04 mm. A stiffer gearbox would be wasted money here. Backlash alone gives only
0.05 mm: without friction, gravity always returns the arm to the same flank. With several driven
joints there is a second list: the result with one joint ideal, for each joint.

## Over an experiment

The tab *By mechanism* under Sensitivity simulates stored assemblies again without each mechanism and
counts how many would pass.

```bash
motionproof experiment budget EXP_001 --samples 60
```

Every assembly is compared with itself, so only those that change sides count: *now pass* and *now
fail*. An exact sign test on them says whether the change may be chance. In a run of the reference
design with a payload of 0 to 0.5 kg, 47 of 60 assemblies pass; without backlash all 60 would
(p = 0.0002). Without friction 11 more pass and 5 that passed fail, which may be chance (p = 0.2).

Python: `error_budget(model, task, values)` and `over_population(experiment, samples)`. REST:
`POST /tasks/budget` and `POST /experiments/{id}/optimise` with `"kind": "budget"`; both are jobs.

## Verification

`tests/physics/test_error_budget.py` uses one arm on one gearbox, whose budget can be written down.
Held level, the load `W` rests on one flank of the backlash `b` and winds up the spring `k`: the tool
is off by `L (b/2 + W/k)`, each part to 0.2 %. Reversed without gravity, the lost motion is
`b + 2 fc/k`; the friction share disappears with either friction or windup, and friction alone makes
none. A joint axis tilted by `t` moves the tool by `L t` to 0.1 %. Over 50 assemblies with a random
backlash, the number that passes without windup is the number with a backlash below the limit that
follows from the formula, exactly.

## Limits

The budget splits the model, not the machine: a mechanism that the model does not have (tooth
contact, heat in the parts, bending of the links) does not appear. What is left over is not measured
either. See [engineering limitations](engineering-limitations.md).
