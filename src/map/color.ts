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
