# Getting started

1. `uv sync`, then `uv run motionproof doctor` to check the environment.
2. `uv run motionproof serve --home workspace` and open http://127.0.0.1:8000. There is
   no sign-in on your own computer: you work in the workspace of the first account (a fresh
   workspace gets one automatically). `--require-sign-in` asks for an account again.
3. A **Demo** project is made on the first start and opens by itself: the reference design and an
   experiment with 64 assemblies, computed on your machine (once; it does not come back if you
   delete it). It is synthetic and labelled as such everywhere. *See what fails* opens its results:
   every dot is one assembly, the limit can be dragged, and a click on a dot plays that assembly
   beside the nominal machine. Or create your own project and import a model (CAD import).
   For a STEP file, *Build the moving model* asks what moves and builds the rest from the solids;
   *Use the example hinge* tries it without a file ([from STEP to motion](step-to-motion.md)).
   For a robot, drop the whole folder of its URDF or MJCF file ([import](cad-import.md)); *Drive all
   free joints* on the Mechanical model screen gives it drives to start with. *Use the example robot
   arm* loads one.
   The stages of the work run across the top, from **Projects** to **Evidence**; each says where the
   study stands. Ctrl+K finds any screen.
4. Assembly: inspect the parts, move the joints, read what the model stands on.
5. Features and datums, then Tolerances: register what your drawings specify.
6. Virtual assemblies: generate some and see the fits, backlash and deviations of each.
7. Mechanical model: enter motor and gearbox data; run a task on the nominal assembly. Edits
   run as what-ifs before you save them, and the previous run stays on the charts: try
   **Position sensor → Motor + output encoder** on the demo's reversal and watch the lost
   motion fall, or **Drive type → Stepper** to see its load angle. The **Frequency response**
   task draws a Bode plot of the drive. **Error budget** then says what the error is made of
   ([how](error-budget.md)).
8. Experiment builder: what the machine does, what it has to achieve, what varies; launch and
   watch the live monitor.
9. Results: Robustness, Sensitivity, Failure investigation, Worst case. Improve: Inspection gates
   ([how](inspection-gates.md)), Tolerance optimisation, Parts choice, Design comparison.
10. Reports: read the sheets, save them as PDF, or take Markdown, JSON or CSV. Any assembly can be
    simulated again.

The same workflow is available from the command line (`docs/cli-reference.md`).
