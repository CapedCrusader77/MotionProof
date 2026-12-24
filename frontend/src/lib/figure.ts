// Take a figure out of the app: SVG and PNG for a report, CSV for a spreadsheet. Always in the
// light colours, with the typeface inside, so that it looks the same wherever it is pasted.
import fontUrl from "@fontsource-variable/sofia-sans/files/sofia-sans-latin-wght-normal.woff2?url";

const KEEP = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-linejoin", "stroke-linecap", "opacity",
  "font-size", "font-weight", "text-anchor", "font-variant-numeric"];

export interface Table { columns: string[]; rows: (string | number | null)[][] }

export function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a); a.click(); a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 5000);
}
export const fileName = (s: string) => s.replace(/[^\p{L}\p{N}]+/gu, "_").replace(/^_|_$/g, "").slice(0, 80) || "figure";

let font: Promise<string> | null = null;
const fontData = () => (font ??= fetch(fontUrl).then((r) => r.arrayBuffer()).then((b) => {
  let s = ""; new Uint8Array(b).forEach((c) => { s += String.fromCharCode(c); });
  return `@font-face{font-family:"Sofia Sans";font-weight:1 1000;src:url(data:font/woff2;base64,${btoa(s)}) format("woff2")}`;
}).catch(() => { font = null; return ""; }));

/** The figure as a file of its own: colours resolved, controls removed, a white ground behind it. */
async function standalone(svg: SVGSVGElement): Promise<{ text: string; width: number; height: number }> {
  const { width, height } = svg.getBoundingClientRect();
  const pad = 12;
  const host = document.createElement("div");
  host.className = "plot"; host.dataset.theme = "light";
  host.style.cssText = `position:absolute;left:-20000px;top:0;width:${width}px`;
  const copy = svg.cloneNode(true) as SVGSVGElement;
  copy.querySelectorAll("[data-live]").forEach((e) => e.remove());
  host.appendChild(copy); document.body.appendChild(host);
  copy.querySelectorAll<SVGElement>("*").forEach((el) => {
    const cs = getComputedStyle(el);
    const style = KEEP.map((k) => `${k}:${cs.getPropertyValue(k)}`).join(";");
    el.setAttribute("style", el.tagName === "text" || el.tagName === "tspan" ? `${style};font-family:"Sofia Sans",sans-serif` : style);
    el.removeAttribute("class");
  });
  host.remove();
  const W = Math.ceil(width) + 2 * pad, H = Math.ceil(height) + 2 * pad;
  copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  copy.setAttribute("viewBox", `${-pad} ${-pad} ${W} ${H}`);
  copy.setAttribute("width", String(W)); copy.setAttribute("height", String(H));
  copy.removeAttribute("class"); copy.removeAttribute("style"); copy.removeAttribute("tabindex");
  const css = document.createElementNS("http://www.w3.org/2000/svg", "style");
  css.textContent = await fontData();
  const ground = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  for (const [k, v] of Object.entries({ x: -pad, y: -pad, width: W, height: H, fill: "#ffffff" })) ground.setAttribute(k, String(v));
  copy.prepend(css, ground);
  return { text: new XMLSerializer().serializeToString(copy), width: W, height: H };
}

export async function saveSvg(svg: SVGSVGElement, name: string) {
  save(new Blob([(await standalone(svg)).text], { type: "image/svg+xml" }), `${fileName(name)}.svg`);
}
export async function savePng(svg: SVGSVGElement, name: string, scale = 3) {
  const { text, width, height } = await standalone(svg);
  const url = URL.createObjectURL(new Blob([text], { type: "image/svg+xml" }));
  try {
    const img = new Image();
    await new Promise<void>((ok, no) => { img.onload = () => ok(); img.onerror = () => no(new Error("the figure could not be drawn")); img.src = url; });
    await img.decode().catch(() => undefined);
    const c = Object.assign(document.createElement("canvas"), { width: width * scale, height: height * scale });
    c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
    const blob = await new Promise<Blob | null>((ok) => c.toBlob(ok, "image/png"));
    if (blob) save(blob, `${fileName(name)}.png`);
  } finally { URL.revokeObjectURL(url); }
}
const cell = (v: string | number | null) => (v === null ? "" : typeof v === "number" ? String(v) : /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
export const toCsv = (t: Table) => [t.columns, ...t.rows].map((r) => r.map(cell).join(",")).join("\n") + "\n";
export const saveCsv = (t: Table, name: string) => save(new Blob([toCsv(t)], { type: "text/csv" }), `${fileName(name)}.csv`);
