# Features

| Area | What you get |
|---|---|
| **Import** | STEP, STL, OBJ; URDF and MJCF robots as whole folders, with `package://` paths, includes and mimic joints; cylinder detection on STEP solids; exact B-rep fit measurement |
| **From STEP to motion** | state which parts of a STEP assembly move: shafts that sit in bores are found, and joint axes, masses and inertias come from the solids; tolerances then change the real parts, which move the joint; any virtual assembly exports as STEP ([details](step-to-motion.md)) |
| **Tolerances** | six distributions, Gaussian-copula correlation, five sampling designs, Cp/Cpk, stack-ups; out to a spreadsheet and back with a preview of every change ([details](tolerance-modelling.md#out-to-a-spreadsheet-and-back)) |
| **Drive sizing** | what a task asks of every joint by inverse dynamics, the share of the motor's torque and speed that takes, the gear ratios that would do, a drive to start with ([details](drive-sizing.md)) |
| **Linear axes** | joints that slide on a screw, belt or rack, from STEP, URDF or MJCF: lead and periodic error, nut play, guide friction and play, linear scale, screw growth with temperature ([details](linear-axes.md)) |
| **Dynamics** | MuJoCo multibody plus motor torque-speed limit, gearbox backlash, stiffness, efficiency and friction; optional breakaway (Stribeck) friction, open-loop stepper with step loss, output encoder (dual loop), encoder resolution, end stops, back-EMF limit with current, copper loss and winding temperature rise ([details](dynamic-simulation.md#optional-drive-physics)) |
| **Winding temperature** | how warm the motor gets when a task is repeated for hours, when it passes its limit, and which pause prevents that ([details](dynamic-simulation.md#winding-temperature-over-time)) |
| **What-if** | edit a drive on the Mechanical model screen and run it without saving; the previous run stays on the charts for comparison; `MechanicalModel.with_drives` in Python |
| **Tasks** | point-to-point, reversal (lost motion), static hold, repeated cycles, workspace sweep, frequency response (stepped sine: bandwidth, resonance, Bode plot) |
| **Experiments** | immutable manifests, checkpoint and resume, bit-exact replay of any scenario |
| **Analysis** | Wilson and Clopper-Pearson intervals, Spearman/regression/Sobol sensitivity with a flag for errors that hurt in both directions, worst-case search, root cause by counterfactual rerun |
| **Error budget** | what the error is made of: backlash, windup, friction, axis, transmission or zero point, each taken out in turn, for one machine or a whole experiment ([details](error-budget.md)) |
| **Batch forecast** | how many of the machines you are going to build will miss a requirement, and how many to build for a number of good ones ([details](batch-forecast.md)) |
| **Promise** | the value a share of all machines will keep, distribution-free, for a data sheet ([details](batch-forecast.md#what-you-could-promise)) |
| **History** | every saved change of a model with what it changed; undo, or go back to before any of them |
| **Project files** | a project with everything in it as one file, to keep or to open in another workspace ([details](project-files.md)) |
| **ISO classes** | limits from a class as on the drawing (`8 g6`, `22 H7`), mean and spread from Cp and Cpk ([details](tolerance-modelling.md)) |
| **Explore** | any two dimensions or results against each other, with a map of where assemblies pass |
| **Closer tolerances** | the pass rate with closer zones, at once, from the assemblies already simulated; what every zone would gain alone ([details](closer-tolerances.md)) |
| **Other requirements** | a finished run held against other limits without simulating again ([details](closer-tolerances.md#other-requirements)) |
| **Growing an experiment** | says how many assemblies a wanted precision takes and simulates only those that are missing |
| **Before and after** | one experiment against another: the change of every pass rate with its interval, the assemblies that changed sides, and a list of what differs between the two ([details](comparing-experiments.md)) |
| **Playback** | a stored assembly moves in 3D next to the nominal machine, its deviation drawn larger, in step with the charts of the run |
| **Inspection gates** | what the pass rate becomes when a dimension is inspected and only a narrower band accepted; finds the gate that helps most and checks it with fresh assemblies; the gauge may have an error ([details](inspection-gates.md)) |
| **Matched parts** | selective assembly: two parts sorted into classes and mated class by class; finds the pairs where that helps ([details](inspection-gates.md#matched-parts)) |
| **Optimisation** | Engineering Challenge: least-cost tolerances under a verified reliability bound, with a yield (scrap) cost model; [parts choice](parts-choice.md): cheapest catalogue combination (bearing grade, gearbox supplier, output encoder, motor, ...) that meets a motion target, or none |
| **As-built** | point-cloud import, cleaning, ICP or datum registration, deviation maps, feature fits |
| **Manufacturing** | hierarchical process variation (batch, setup, tool, part), drift, variance components, measured-dimension import |
| **Reliability** | workspace maps, lifetime degradation, adaptive Gaussian-process sampling, multi-fidelity checks |
| **Hardware** | JSON-lines rig protocol, safety monitor, ESP32 firmware sketch, encoder analysis without the model |
| **Accounts** | sign-in with salted scrypt hashes and HttpOnly sessions; every account gets its own workspace and private jobs |
| **AI (optional)** | explanations of an experiment's results from a local Ollama model or, with a server-side API key, Anthropic or an OpenAI-compatible API; daily limit per account; see [AI assistant](ai-assistant.md) |
| **Interfaces** | web app (35 screens), REST API (124 routes), CLI (77 commands), Python SDK, reports as typeset PDF, Markdown, JSON and CSV |
