/**
 * Colour arithmetic for the map layers: WCAG contrast, and the darker shade of
 * a colour that a casing needs. scripts/make_bundle.py holds the palette to the
 * same contrast rule; this is the runtime's half of it.
 */

/** A #rrggbb colour's channels in linear light, 0-1. */
function linear(hex: string): [number, number, number] {
  return [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
}

function encode(v: number): string {
  const c = Math.min(1, Math.max(0, v));
  const s = c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055;
  return Math.round(s * 255).toString(16).padStart(2, '0');
}

/** WCAG 2.1 relative luminance. */
export function luminance(hex: string): number {
  const [r, g, b] = linear(hex);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG 2.1 contrast ratio, 1 to 21. */
export function contrast(a: string, b: string): number {
  const [lo, hi] = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (hi + 0.05) / (lo + 0.05);
}

/**
 * `hex` darkened in linear light, every channel by one factor so the hue and
 * saturation stay, until it stands `ratio`:1 against the lighter `ground`.
 */
export function darkenTo(hex: string, ground: string, ratio: number): string {
  const target = (luminance(ground) + 0.05) / ratio - 0.05;
  const factor = Math.min(1, target / luminance(hex));
  return '#' + linear(hex).map((v) => encode(v * factor)).join('');
}

/* ---------- OKLab, for lifting a colour's lightness without moving its hue ---------- */

function toOklab([r, g, b]: [number, number, number]): [number, number, number] {
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

function fromOklab([L, a, b]: [number, number, number]): [number, number, number] {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
}

const inGamut = (rgb: number[]) => rgb.every((v) => v >= -1e-4 && v <= 1 + 1e-4);

/**
 * `hex` raised to OKLCH lightness `minL` where it is darker, hue kept and
 * chroma trimmed only as far as sRGB needs: the line colours as the dark map
 * draws them, bright on a near-black ground. A colour already that light is
 * returned as it is.
 */
export function brighten(hex: string, minL = 0.74): string {
  const [L, a, b] = toOklab(linear(hex));
  if (L >= minL) return hex.toLowerCase();
  let scale = 1;
  let rgb = fromOklab([minL, a, b]);
  while (!inGamut(rgb) && scale > 0) {
    scale -= 0.02;
    rgb = fromOklab([minL, a * scale, b * scale]);
  }
  return '#' + rgb.map(encode).join('');
}
