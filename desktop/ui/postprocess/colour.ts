import type {Lab} from './types';

const lin = (c:number) => {const v = c / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;};
/** OKLab of a #rrggbb colour; matches the worker, so ranges here agree with the preview. */
export function oklab(hex:string):Lab {
  const [r, g, b] = [1, 3, 5].map(i => lin(parseInt(hex.slice(i, i + 2), 16)));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s];
}
export const deltaE = (a:Lab, b:Lab) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) * 100;
export const percent = (share:number) => share >= 0.001 ? `${(share * 100).toFixed(1)}%` : '<0.1%';
