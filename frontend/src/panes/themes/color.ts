// Smooth red (weakest) → slate (mid) → green (strongest) for one column.
// A flat column, where min equals max, stays neutral.

const RED: readonly [number, number, number] = [244, 63, 94];
const SLATE: readonly [number, number, number] = [148, 163, 184];
const GREEN: readonly [number, number, number] = [52, 211, 153];

export function returnColor(value: number, min: number, max: number): string {
  if (max === min) return "rgb(203 213 225)";
  const t = Math.min(1, Math.max(0, (value - min) / (max - min)));
  const [from, to, u] = t < 0.5 ? [RED, SLATE, t / 0.5] : [SLATE, GREEN, (t - 0.5) / 0.5];
  const rgb = from.map((channel, i) => Math.round(channel + (to[i] - channel) * u));
  return `rgb(${rgb[0]} ${rgb[1]} ${rgb[2]})`;
}
