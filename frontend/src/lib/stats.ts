// The statistics the screens work out themselves while something is dragged. The same formulas as
// motionproof/statistics/robustness.py; the backend's numbers are the ones that are stored.

const Z95 = 1.959963984540054;

/** Wilson score interval of k successes in n independent draws. */
export function wilson(k: number, n: number, z = Z95): [number, number] {
  if (n <= 0) return [0, 1];
  const p = k / n, d = 1 + (z * z) / n, c = (p + (z * z) / (2 * n)) / d;
  const h = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d;
  return [k === 0 ? 0 : Math.max(0, c - h), k === n ? 1 : Math.min(1, c + h)];
}

/** The fewest independent draws whose interval is `within` to both sides, at this share. */
export function assembliesFor(p: number, within: number): number {
  const half = (n: number) => { const [a, b] = wilson(Math.round(p * n), n); return (b - a) / 2; };
  let lo = 0, hi = 1_000_000;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (half(mid) <= within) hi = mid; else lo = mid; }
  return hi;
}

/** Rank correlation (Spearman), equal values sharing the mean of their ranks. */
export function spearman(a: number[], b: number[]): number {
  const ranks = (v: number[]) => { const o = v.map((_, i) => i).sort((i, j) => v[i] - v[j]), r = new Array<number>(v.length); for (let i = 0; i < o.length;) { let j = i; while (j < o.length && v[o[j]] === v[o[i]]) j++; for (let k = i; k < j; k++) r[o[k]] = (i + j - 1) / 2; i = j; } return r; };
  const x = ranks(a), y = ranks(b), n = x.length, m = (n - 1) / 2;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) { sxy += (x[i] - m) * (y[i] - m); sxx += (x[i] - m) ** 2; syy += (y[i] - m) ** 2; }
  return sxx > 0 && syy > 0 ? sxy / Math.sqrt(sxx * syy) : 0;
}

/** Quantile by linear interpolation, as numpy does it. The values must be sorted. */
export function quantile(sorted: number[], q: number): number {
  if (!sorted.length) return NaN;
  const at = (sorted.length - 1) * q, i = Math.floor(at);
  return sorted[i] + (at - i) * ((sorted[i + 1] ?? sorted[i]) - sorted[i]);
}
