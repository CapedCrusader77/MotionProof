// The same experiment on the model as it is now: what one does after changing a tolerance or a drive.
import { api } from "./api";
import { useApp } from "../stores/app";

/** "Reversal" -> "Reversal, run 2" -> "Reversal, run 3", skipping names that are taken. */
export function nextName(name: string, taken: string[]): string {
  const m = /^(.*), run (\d+)$/.exec(name), stem = m ? m[1] : name;
  let n = m ? Number(m[2]) + 1 : 2;
  while (taken.includes(`${stem}, run ${n}`)) n++;
  return `${stem}, run ${n}`;
}

/** Same task, requirements and seed, so that every assembly can be compared with itself afterwards. */
export async function rerun(id: string): Promise<void> {
  const s = useApp.getState();
  try {
    const e = await api.experiment(id);
    const [model, all] = await Promise.all([api.model(e.model_id), api.experiments(e.project_id)]);
    if (model.fingerprint === e.manifest.model.fingerprint) { s.notify("info", "The model has not changed since this run, so it would give the same results."); return; }
    const next = await api.createExperiment(e.model_id, { ...e.manifest.config, name: nextName(e.name, all.map((x) => x.name)) });
    await api.runExperiment(next.id);
    s.setProject(e.project_id); s.setModel(e.model_id); s.setExperiment(next.id); s.go("monitor");
    s.notify("info", "Runs with the model as it is now. Before and after compares the two.");
  } catch (e) { s.notify("error", (e as Error).message); }
}
