# API reference

Base path `/api/v1`. Interactive documentation: `/docs` on the running server. Errors are JSON
`{"error": "message"}` with status 401, 403, 404, 409, 413, 422 or 429.

Every route except `GET /health` and the `/auth/*` routes needs a session: sign in with
`POST /auth/login` (`{"email", "password"}`) and send the returned `mp_session` cookie. Each
account works in its own workspace and sees only its own jobs.

| Area | Endpoints |
|---|---|
| Accounts | `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `GET /account` (with the number of active sessions), `POST /account/name` (`{name}`), `POST /account/sessions/end-others`, `POST /account/password` (`{current, new}`), `POST /account/delete` (`{password}`) |
| Administration (first account) | `GET /admin/users`, `POST /admin/users/{id}/password` (`{new}`), `DELETE /admin/users/{id}` |
| System | `GET /health` (public, status only), `GET /system` (versions, workspace, jobs, AI), `GET /jobs/{id}`, `POST /jobs/{id}/cancel` |
| Projects | `POST /projects`, `GET /projects`, `GET /projects/{id}`, `PATCH /projects/{id}` (name, description), `GET /projects/{id}/archive` and `POST /projects/import` ([project files](project-files.md)), `DELETE /projects/{id}?confirm={id}` |
| Models | `POST /models/import` (multipart), `POST /models/reference`, `GET /models`, `GET /models/{id}`, `PATCH /models/{id}` (name, note), `DELETE /models/{id}?confirm={id}`, `GET /models/{id}/history`, `POST /models/{id}/history/{n}/restore`, `PUT /models/{id}/spec`, `POST /models/{id}/validate`, `GET /models/{id}/components`, `GET /models/{id}/meshes/{component}`, `POST /models/{id}/pose`, `GET /models/{id}/shaft-bore-pairs`, `POST /models/{id}/mechanism`, `GET /models/{id}/as-made/{key}/{file}`, `GET /reference/hinge.step`, `GET /reference/arm.urdf` |
| Features | `GET`/`POST /models/{id}/features`, `DELETE /models/{id}/features/{feature}`, `GET /models/{id}/feature-suggestions` |
| Tolerances | `GET`/`POST /tolerances?model_id=`, `GET`/`POST /tolerances/table?model_id=` (all of them as CSV, and reading such a table back: `{text, apply}`; without `apply` it only says what would change), `PUT`/`DELETE /tolerances/{id}?model_id=`, `POST /tolerances/joints?model_id=` (the same tolerance for the drives of several joints) |
| Assemblies | `POST /assemblies/generate-variants`, `POST /assemblies/validate`, `POST /assemblies/as-made` (the changed solids of one variant of a STEP import: `values`, `magnify`, `step`) |
| Mechanics | `POST /mechanics/configure`, `POST /tasks/heat` (winding temperature when a task is repeated), `POST /tasks` (one synchronous run; optional `drives` runs other drive trains without saving them, a what-if), `POST /tasks/loads` (same body: what the task asks of every joint), `POST /tasks/budget` (same body, as a job: the result without each mechanism, [error budget](error-budget.md)), `POST /mechanics/suggest` (drives to start with; nothing is saved) |
| Experiments | `POST /experiments`, `GET /experiments`, `GET /experiments/{id}`, `PATCH /experiments/{id}` (name, note), `DELETE /experiments/{id}?confirm={id}`, `POST .../extend` (more assemblies, keeping those there are), `GET .../batch?size=&good=` (forecast for a batch), `POST .../tighter` and `GET .../tighter/rank?factor=` (closer tolerances from stored assemblies), `POST .../judge` (other requirements), `GET .../promise?share=` (what a share of all machines will keep), `POST .../run`, `GET .../progress`, `POST .../cancel`, `GET .../results`, `GET .../analysis?metric=`, `GET .../population?metric=&values=` (results and dimensions of all assemblies as columns), `POST .../gates` (the pass rate behind inspection gates and with matched parts), `GET .../gates/suggest`, `GET .../matches/suggest`, `GET .../versus/{before}` (this experiment against an earlier one), `POST .../replay`, `POST .../optimise`, `GET .../analyses/{name}` |
| Calibration | `POST /measurements/import`, `GET /measurements?project_id=`, `POST /calibration`, `GET /calibration/{model_id}` |
| Reports | `GET /reports/{experiment_id}?format=json|markdown|csv|pdf`, `GET /reports/{experiment_id}/sheets` (key and number of the sheets), `GET /reports/{experiment_id}/sheets/{key}/{number}` (one sheet as PNG) |
| Optional AI | `POST /ai/explain` |

`POST .../optimise` takes `kind`: `worst_case`, `minimise`, `allocation`, `sobol`,
`one_at_a_time`, `comparison`, `budget` (every mechanism taken out in turn), `gates` (fresh
assemblies made of accepted parts: `gates` is a list of `{tolerance, low, high}`) or `procurement`
(parts choice: `procurement` holds the options configuration of [parts choice](parts-choice.md),
`batches` maps `"slot/option"` to batch CSV text). Long work runs as a background job on one worker; poll
`/jobs/{id}` or the experiment's `/progress`.
