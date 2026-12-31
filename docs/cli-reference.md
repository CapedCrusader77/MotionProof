# CLI reference

Exit codes: 0 success; 1 negative engineering result (failures found, not reproduced, model
blocked); 2 usage or input error. `--home` selects the workspace.

| Command | Purpose |
|---|---|
| `motionproof doctor` | Check dependencies and run a reference simulation |
| `motionproof inspect FILE [--json]` | Inspect a CAD or model file without importing |
| `motionproof reference create DIR` | Write the synthetic reference model |
| `motionproof reference hinge FILE.step` | Write a small synthetic STEP assembly to try the import with |
| `motionproof reference slide FILE.step` | The same for a linear axis: a ram in two bushings |
| `motionproof reference arm FILE.urdf` | Write the URDF file of a synthetic six-axis arm |
| `motionproof model import FILE DIR [--name --mesh-units]` | Import a CAD or model file into a new model directory |
| `motionproof model pairs MODEL [--json]` | Shafts that sit in bores of other parts of a STEP import: candidate joints |
| `motionproof model mechanism MODEL MECHANISM.yaml` | Build the dynamics of a STEP import from its moving parts, joints and materials ([from STEP to motion](step-to-motion.md)) |
| `motionproof model validate MODEL.yaml` | Readiness report |
| `motionproof model simulate MODEL.yaml TASK.json [--json] [--drives PATCH.yaml]` | Run one task (any type, frequency response included) on the nominal design; metrics and, for a stepped sine, a Bode table. `--drives` merges a patch into the drives for this run only (a what-if) |
| `motionproof model loads MODEL TASK [--joint J ...] [--json]` | What a task asks of every joint, and how much of it the drives can give ([drive sizing](drive-sizing.md)) |
| `motionproof model budget MODEL TASK [--metric M] [--json]` | What the error is made of: the result without each mechanism ([error budget](error-budget.md)) |
| `motionproof model drives MODEL [JOINT ...] [--save]` | Suggest a drive for joints that have none: invented values, marked as assumed |
| `motionproof tolerance inspect MODEL.yaml` | Tolerances, fit classes, capability, findings |
| `motionproof tolerance export MODEL.yaml [-o FILE]` | All tolerances as a table (CSV) for a spreadsheet |
| `motionproof tolerance import MODEL.yaml FILE [--dry-run]` | Read such a table back; every change is listed, and with a problem nothing is written ([how](tolerance-modelling.md#out-to-a-spreadsheet-and-back)) |
| `motionproof assembly generate-variants MODEL.yaml [--samples N --seed S -o FILE]` | Variants and derived quantities |
| `motionproof assembly regenerate MODEL -o DIR [--set ID=VALUE ...] [--sample N --seed S] [--magnify K]` | Change the solids of a STEP import to one variant's dimensions, measure them, write STEP and STL |
| `motionproof experiment run EXPERIMENT.yaml` | Create and run an experiment |
| `motionproof experiment resume EXP [--workers N]` | Continue an experiment that was stopped, from its last stored scenario |
| `motionproof experiment inspect EXP` | Configuration and summary |
| `motionproof experiment replay EXP [SCENARIO]` | Replay one or all scenarios |
| `motionproof experiment analyse EXP METRIC` | Rank-correlation sensitivity |
| `motionproof experiment compare EXP S1 S2` | Compare two scenarios |
| `motionproof model heat MODEL TASK --pause S --hold --ambient C --hours H` | How warm the motors get when a task is repeated ([winding temperature](dynamic-simulation.md#winding-temperature-over-time)) |
| `motionproof tolerance iso "20 H7" "20 p6"` | Limits of ISO 286 classes, and the fit of a hole with a shaft |
| `motionproof project list`, `project export ID [FILE]`, `project import FILE` | Projects, and a project as one file ([project files](project-files.md)) |
| `motionproof model history MDL_ID [--restore N]` | The edits of a model and what each changed; go back to before one of them |
| `motionproof experiment list` | All experiments of the workspace with their pass rates and notes |
| `motionproof experiment describe ID --name N --note TEXT` | Rename an experiment or write a note on it; the stored manifest stays as it is |
| `motionproof experiment delete ID [--yes]` | Delete an experiment with its results and analyses |
| `motionproof experiment extend ID SAMPLES` (or `--within POINTS`) | More assemblies, as a new experiment that keeps those already simulated ([batch forecast](batch-forecast.md#more-assemblies-for-an-experiment)) |
| `motionproof experiment batch ID SIZE --good N` | How many machines of a batch will miss a requirement, and how many to build ([batch forecast](batch-forecast.md)) |
| `motionproof experiment promise ID --share 99` | The value that a share of all machines will keep ([what you could promise](batch-forecast.md#what-you-could-promise)) |
| `motionproof experiment tighter ID [--scale TOL=0.5]` | The pass rate with closer zones, from the stored assemblies; without `--scale` what each zone would gain alone ([closer tolerances](closer-tolerances.md)) |
| `motionproof experiment judge ID --limit NAME=VALUE --require "METRIC<=VALUE" --drop NAME` | The same assemblies against other requirements ([other requirements](closer-tolerances.md#other-requirements)) |
| `motionproof experiment versus BEFORE AFTER` | Two experiments side by side: the change of the pass rates with intervals, and what was changed ([comparing experiments](comparing-experiments.md)) |
| `motionproof experiment budget EXP [--samples N]` | How many assemblies would pass without each mechanism |
| `motionproof experiment gates EXP [--gate ID:LOW:HIGH ...] [--accept SHARE] [--check N]` | The pass rate behind inspection gates, or without `--gate` the ones that help most; `--check` simulates fresh assemblies made of accepted parts ([inspection gates](inspection-gates.md)) |
| `motionproof experiment export EXP SCENARIO FILE` | Self-contained scenario JSON with trace |
| `motionproof optimise EXP METRIC [--algorithm --budget --seed --minimise]` | Worst-case search |
| `motionproof procure OPTIONS.yaml [--batch SLOT/OPTION=batch.csv] [--samples N] [--out record.json]` | Parts choice: cheapest catalogue combination that meets a motion target in simulation, or none ([parts choice](parts-choice.md)) |
| `motionproof calibration fit DATA.csv -c CONFIG.yaml [--holdout FILE]` | Calibration |
| `motionproof hardware predict RIG.yaml -o PREDICTION.json [--samples --margin]` | Record the predicted lost motion of a rig test before measuring it |
| `motionproof hardware check PREDICTION.json ANALYSIS.json...` | Apply the recorded acceptance rule to measured analyses |
| `motionproof report EXP [-o DIR]` | Report as typeset PDF, Markdown and JSON, and the scenarios as CSV |
| `motionproof serve [--port --home]` | API and web application |

An experiment file is the experiment configuration plus a `model:` path; see
`examples/experiment_reversal_1000.yaml`.
