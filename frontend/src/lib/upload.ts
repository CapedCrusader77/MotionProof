// Files chosen or dropped for an import, with their paths inside the folder they came from.

export interface Picked { path: string; file: File }

const PATH = (f: File): string => (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name;
export const fromInput = (list: FileList): Picked[] => Array.from(list, (file) => ({ path: PATH(file), file }));

async function walk(entry: FileSystemEntry, out: Picked[]): Promise<void> {
  if (entry.name.startsWith(".")) return;
  if (entry.isFile) {
    const file = await new Promise<File>((ok, bad) => (entry as FileSystemFileEntry).file(ok, bad));
    out.push({ path: entry.fullPath.replace(/^\//, ""), file });
    return;
  }
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  for (;;) { // a reader hands out about a hundred entries at a time
    const some = await new Promise<FileSystemEntry[]>((ok, bad) => reader.readEntries(ok, bad));
    if (some.length === 0) return;
    for (const e of some) await walk(e, out);
  }
}

/** Files and folders dropped on the page. */
export async function fromDrop(data: DataTransfer): Promise<Picked[]> {
  // the entries must be taken before the first await: the browser empties the list afterwards
  const entries = Array.from(data.items ?? []).map((i) => i.webkitGetAsEntry?.()).filter((e): e is FileSystemEntry => !!e);
  if (entries.length === 0) return fromInput(data.files);
  const out: Picked[] = [];
  for (const e of entries) await walk(e, out);
  return out;
}

export const suffix = (path: string): string => { const i = path.lastIndexOf("."); return i < 0 ? "" : path.slice(i).toLowerCase(); };
const ROBOT = [".urdf", ".xml", ".mjcf"];
const MESH = [".stl", ".obj", ".msh"];

/** The model files among ``files``, the likeliest first. A folder of a robot holds many files: only an
 * XML file with a <robot> or <mujoco> element is a model, and one with joints comes before a scene. */
export async function modelFiles(files: Picked[], formats: string[]): Promise<string[]> {
  const robots: { path: string; rank: number }[] = [];
  for (const { path, file } of files) {
    if (!ROBOT.includes(suffix(path))) continue;
    const text = file.size < 20e6 ? await file.text() : "";
    if (!/<(robot|mujoco)[\s>]/.test(text)) continue;
    robots.push({ path, rank: (text.includes("<joint") ? 0 : 1000) + path.split("/").length * 10 + (suffix(path) === ".urdf" ? 0 : 1) });
  }
  if (robots.length) return robots.sort((a, b) => a.rank - b.rank || a.path.localeCompare(b.path)).map((r) => r.path);
  const other = files.filter((f) => formats.includes(suffix(f.path)) && !ROBOT.includes(suffix(f.path)));
  return other.length ? other.map((f) => f.path) : files.slice(0, 1).map((f) => f.path);
}

/** What to send with ``main``: a robot file may need meshes and included files, other formats stand alone. */
export const companions = (files: Picked[], main: string): Picked[] =>
  files.filter((f) => f.path === main || (ROBOT.includes(suffix(main)) && [...ROBOT, ...MESH].includes(suffix(f.path))));
