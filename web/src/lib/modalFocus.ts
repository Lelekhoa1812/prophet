// Pure rules for the keyboard behaviour of modal dialogs. The hook in useModalFocus.ts applies them.

// Elements a Tab key can reach inside a dialog.
export const FOCUSABLE = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(", ");

// The index of the control that Tab (or Shift+Tab) moves to, wrapping at both ends. Focus that is not on a control inside
// the dialog (-1) comes back in at the nearest end. Returns -1 when the dialog has no controls.
export function nextTabIndex(current: number, count: number, backwards: boolean): number {
  if (count <= 0) return -1;
  if (current < 0 || current >= count) return backwards ? count - 1 : 0;
  if (backwards) return current === 0 ? count - 1 : current - 1;
  return current === count - 1 ? 0 : current + 1;
}

// Focus goes back to the control that opened the dialog only while that control is still on the page.
export function focusReturnTarget<T extends { isConnected: boolean }>(opener: T | null): T | null {
  return opener && opener.isConnected ? opener : null;
}
