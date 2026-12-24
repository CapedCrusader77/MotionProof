import { useMemo, useState } from "react";
import { defaultTask } from "../components/TaskEditor";
import { drivenJoints, type Joint } from "../lib/joints";
import type { ModelDetail, Task } from "../lib/types";

/** The task being edited for a model: a reversal of its first driven joint until the user changes
 *  it, and again when a model with other joints is opened (its joints do not exist there). */
export function useTask(model: ModelDetail | null | undefined): { joints: Joint[]; task: Task | null; setTask: (t: Task) => void } {
  const joints = useMemo(() => drivenJoints(model), [model]);
  const signature = joints.map((j) => `${j.name}:${j.slides}`).join("|");
  const [edited, setEdited] = useState<{ signature: string; task: Task } | null>(null);
  const fresh = useMemo(() => (joints.length ? defaultTask("reversal", joints) : null), [signature]); // eslint-disable-line react-hooks/exhaustive-deps
  return { joints, task: edited?.signature === signature ? edited.task : fresh, setTask: (task) => setEdited({ signature, task }) };
}
