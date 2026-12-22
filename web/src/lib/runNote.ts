// The note to save before Continue. The note saved on an earlier attempt is not saved again when Continue is retried.
// Returns the trimmed text to save, or null when there is nothing new to save. Pure, so it can be tested.
export function noteToSave(note: string, saved: string | null): string | null {
  const text = note.trim();
  if (!text || text === saved) return null;
  return text;
}
