// Where the main column scrolls after it changes, or null to leave it. The start page is read from its top; a run is followed at
// its newest line unless the person has scrolled up.
export function followTop({ onStartPage, stick, scrollHeight }: { onStartPage: boolean; stick: boolean; scrollHeight: number }): number | null {
  if (onStartPage) return 0;
  return stick ? scrollHeight : null;
}
