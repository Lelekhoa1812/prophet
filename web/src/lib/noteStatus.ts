// What a sent note says about itself, and whether the person may still change it. Pure, so it can be tested.
// A note the planner has read is part of a prompt that was sent, so it is fixed (the API refuses a change, 409).
export type SentNoteState = { delivered: number | null };

export function noteEditable(note: SentNoteState, working: boolean, checkpoint: boolean): boolean {
  return note.delivered === null && (working || checkpoint);
}

export function noteStatusLine(note: SentNoteState, working: boolean, checkpoint: boolean): string {
  if (note.delivered) return "Note read by Prophet";
  if (working) return "Note: Prophet reads it at its next step";
  if (checkpoint) return "Note: Prophet reads it when the run continues";
  return "Note: the run ended before reading it";
}
