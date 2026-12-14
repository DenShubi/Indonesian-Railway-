/**
 * The icon set, exported from the design file's components (Lucide, outline,
 * 1.5 px stroke on a 16 px box). Each is drawn in currentColor, so an icon
 * takes the colour of the text around it.
 */

const PATHS = {
  train:
    '<path transform="translate(2.667 2)" d="M0 5.333L10.667 5.333M2.667 8L2.673 8M8 8L8.007 8M2.667 10.667L1.333 12.667M8 10.667L9.333 12.667M2.667 0L8 0C9.467 0 10.667 1.2 10.667 2.667L10.667 8C10.667 9.467 9.467 10.667 8 10.667L2.667 10.667C1.2 10.667 0 9.467 0 8L0 2.667C0 1.2 1.2 0 2.667 0Z"/>',
  pause: '<path transform="translate(4.667 2.667)" d="M0 0L2 0L2 10.667L0 10.667L0 0ZM4.667 0L6.667 0L6.667 10.667L4.667 10.667L4.667 0Z"/>',
  play: '<path transform="translate(4.667 2.667)" d="M0 0L8 5.333L0 10.667L0 0Z"/>',
  eye:
    '<path transform="translate(1.333 3.333)" d="M0 4.667C0 4.667 2 0 6.667 0C11.333 0 13.333 4.667 13.333 4.667C13.333 4.667 11.333 9.333 6.667 9.333C2 9.333 0 4.667 0 4.667ZM6.667 2.667C5.562 2.667 4.667 3.562 4.667 4.667C4.667 5.771 5.562 6.667 6.667 6.667C7.771 6.667 8.667 5.771 8.667 4.667C8.667 3.562 7.771 2.667 6.667 2.667Z"/>',
  eyeOff:
    '<path transform="translate(1.333 2)" d="M0.667 0L12.667 12M5.733 1.4C6 1.333 6.333 1.333 6.667 1.333C11.333 1.333 13.333 6 13.333 6C13.067 6.667 12.667 7.267 12.2 7.8M3.067 2.4C1.067 3.733 0 6 0 6C0 6 2 10.667 6.667 10.667C8 10.667 9.2 10.267 10.267 9.6M5.267 4.6C4.669 5.396 4.749 6.51 5.452 7.214C6.156 7.918 7.27 7.997 8.067 7.4"/>',
  rotate:
    '<path transform="translate(2 2)" d="M0 6C-0.003 8.832 1.975 11.28 4.744 11.872C7.512 12.465 10.319 11.042 11.476 8.457C12.633 5.873 11.826 2.832 9.54 1.161C7.254 -0.51 4.111 -0.354 2 1.533L0 3.333M0 0L0 3.333L3.333 3.333"/>',
  locate:
    '<path transform="translate(1.333 1.333)" d="M6.667 0L6.667 2M6.667 11.333L6.667 13.333M0 6.667L2 6.667M11.333 6.667L13.333 6.667M6.667 2C4.089 2 2 4.089 2 6.667C2 9.244 4.089 11.333 6.667 11.333C9.244 11.333 11.333 9.244 11.333 6.667C11.333 4.089 9.244 2 6.667 2ZM6.667 4.667C5.562 4.667 4.667 5.562 4.667 6.667C4.667 7.771 5.562 8.667 6.667 8.667C7.771 8.667 8.667 7.771 8.667 6.667C8.667 5.562 7.771 4.667 6.667 4.667Z"/>',
  moon: '<path transform="translate(2 2)" d="M6 0C4.343 1.657 4.343 4.343 6 6C7.657 7.657 10.343 7.657 12 6C12 9.314 9.314 12 6 12C2.686 12 0 9.314 0 6C0 2.686 2.686 0 6 0Z"/>',
  sun:
    '<path transform="translate(1.333 1.333)" d="M6.667 0L6.667 1.333M6.667 12L6.667 13.333M1.933 1.933L2.867 2.867M10.467 10.467L11.4 11.4M0 6.667L1.333 6.667M12 6.667L13.333 6.667M2.867 10.467L1.933 11.4M11.4 1.933L10.467 2.867M6.667 4C5.194 4 4 5.194 4 6.667C4 8.139 5.194 9.333 6.667 9.333C8.139 9.333 9.333 8.139 9.333 6.667C9.333 5.194 8.139 4 6.667 4Z"/>',
  maximize:
    '<path transform="translate(2 2)" d="M3.333 0L1.333 0C0.6 0 0 0.6 0 1.333L0 3.333M12 3.333L12 1.333C12 0.6 11.4 0 10.667 0L8.667 0M0 8.667L0 10.667C0 11.4 0.6 12 1.333 12L3.333 12M8.667 12L10.667 12C11.4 12 12 11.4 12 10.667L12 8.667"/>',
  panelLeft:
    '<path transform="translate(2 2)" d="M4 0L4 12M1.333 0L10.667 0C11.4 0 12 0.6 12 1.333L12 10.667C12 11.4 11.4 12 10.667 12L1.333 12C0.6 12 0 11.4 0 10.667L0 1.333C0 0.6 0.6 0 1.333 0Z"/>',
  layers:
    '<path transform="translate(1.333 1.333)" d="M0 10L6.667 13.333L13.333 10M0 6.667L6.667 10L13.333 6.667M6.667 0L0 3.333L6.667 6.667L13.333 3.333L6.667 0Z"/>',
  mapPin:
    '<path transform="translate(2.667 1.333)" d="M10.667 5.333C10.667 9.333 5.333 13.333 5.333 13.333C5.333 13.333 0 9.333 0 5.333C0 2.388 2.388 0 5.333 0C8.279 0 10.667 2.388 10.667 5.333ZM5.333 3.333C4.229 3.333 3.333 4.229 3.333 5.333C3.333 6.438 4.229 7.333 5.333 7.333C6.438 7.333 7.333 6.438 7.333 5.333C7.333 4.229 6.438 3.333 5.333 3.333Z"/>',
  search:
    '<path transform="translate(2 2)" d="M12 12L9.133 9.133M5.333 0C2.388 0 0 2.388 0 5.333C0 8.279 2.388 10.667 5.333 10.667C8.279 10.667 10.667 8.279 10.667 5.333C10.667 2.388 8.279 0 5.333 0Z"/>',
  menu: '<path transform="translate(2.667 4)" d="M0 0L10.667 0M0 4L10.667 4M0 8L10.667 8"/>',
  info:
    '<path transform="translate(1.333 1.333)" d="M6.667 9.333L6.667 6M6.667 4L6.667 4.007M6.667 0C2.985 0 0 2.985 0 6.667C0 10.349 2.985 13.333 6.667 13.333C10.349 13.333 13.333 10.349 13.333 6.667C13.333 2.985 10.349 0 6.667 0Z"/>',
  chevronDown: '<path d="M4 6L8 10L12 6"/>',
  chevronRight: '<path d="M6 4L10 8L6 12"/>',
  x: '<path d="M4 4L12 12M12 4L4 12"/>',
  plus: '<path d="M8 3.333L8 12.667M3.333 8L12.667 8"/>',
  minus: '<path d="M3.333 8L12.667 8"/>',
} as const;

export type IconName = keyof typeof PATHS;

/** An icon as inline SVG, hidden from assistive technology: its button carries the label. */
export function icon(name: IconName, size = 16): string {
  return (
    `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" ` +
    `stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" ` +
    `aria-hidden="true" focusable="false">${PATHS[name]}</svg>`
  );
}

/** Fill every `[data-icon]` placeholder under `root` with its icon. */
export function hydrateIcons(root: ParentNode = document): void {
  for (const el of root.querySelectorAll<HTMLElement>('[data-icon]')) {
    const name = el.dataset['icon'] as IconName;
    if (name in PATHS && !el.querySelector('svg')) el.insertAdjacentHTML('afterbegin', icon(name));
  }
}
