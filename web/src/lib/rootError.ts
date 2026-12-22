// What the root error boundary shows when the whole console fails to render: plain words and a way forward. The detail
// goes to the browser console, not to the person.
export const ROOT_FALLBACK = {
  heading: "Prophet couldn't open this page.",
  action: "Reload the page to try again.",
};

export function rootErrorDetail(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
