/**
 * The panels build their markup as strings from bundle text: station and route
 * names, headsigns, categories, run numbers, colours. All of it goes through
 * esc(), so a name with a `<` or a `"` in it prints as itself rather than
 * becoming markup.
 */

/** Text made safe for HTML, in an element or in a double-quoted attribute. */
export function esc(text: string): string {
  return text.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
}
