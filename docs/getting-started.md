# Getting started

1. `uv sync`, then `uv run motionproof doctor` to check the environment.
2. `uv run motionproof serve --home workspace` and open http://127.0.0.1:8000. There is
   no sign-in on your own computer: you work in the workspace of the first account (a fresh
   workspace gets one automatically). `--require-sign-in` asks for an account again.
3. A **Demo** project is made on the first start: the reference design and a finished
   64-scenario experiment, computed on your machine (once; it does not come back if you delete
   it). It is synthetic and labelled as such everywhere. Or create your
   own project and import a model (CAD import).
   For a STEP file, *Build the moving model* asks what moves and builds the rest from the solids;
   *Use the example hinge* tries it without a file ([from STEP to motion](step-to-motion.md)).
   For a robot, drop the whole folder of its URDF or MJCF file ([import](cad-import.md)); *Drive all
   free joints* on the Mechanical model screen gives it drives to start with. *Use the example robot
   arm* loads one.
4. Assembly workbench: inspect components, move joints, read the readiness report.
5. Features and datums, then Tolerances: register what your drawings specify.
6. Virtual assemblies: generate variants and see fits, backlash and deviations per variant.
7. Mechanical model: enter motor and gearbox data; run a task on the nominal assembly. Edits
   run as what-ifs before you save them, and the previous run stays on the charts: try
   **Position sensor → Motor + output encoder** on the demo's reversal and watch the lost
   motion fall, or **Drive type → Stepper** to see its load angle. The **Frequency response**
   task draws a Bode plot of the drive.
8. Experiment builder: sampling, task, constraints; launch and watch the live monitor.
9. Robustness, Sensitivity, Worst case, Tolerance optimisation, Design comparison.
10. Reports: download PDF, Markdown, JSON or CSV; replay any scenario.

The same workflow is available from the command line (`docs/cli-reference.md`).
