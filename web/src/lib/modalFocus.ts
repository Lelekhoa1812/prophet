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

// Where Tab (or Shift+Tab) must be sent to stay inside the dialog, or -1 when the browser's own move is already right. Only the
// two ends wrap. In between the browser decides, because it knows which controls a closed section hides and which tabs of a tab
// list are reached with the arrow keys; moving focus by hand stopped for good at the first hidden control (2026-12-22).
export function wrapIndex(current: number, count: number, backwards: boolean): number {
  if (count <= 0) return -1;
  if (current < 0 || current >= count) return backwards ? count - 1 : 0;
  if (backwards) return current === 0 ? count - 1 : -1;
  return current === count - 1 ? 0 : -1;
}

// A control Tab can land on: in the tab order and drawn (a control inside a closed section has no box).
export function reachable(el: { tabIndex: number; getClientRects(): { length: number } }): boolean {
  return el.tabIndex >= 0 && el.getClientRects().length > 0;
}

// Focus goes back to the control that opened the dialog only while that control is still on the page.
export function focusReturnTarget<T extends { isConnected: boolean }>(opener: T | null): T | null {
  return opener && opener.isConnected ? opener : null;
}
