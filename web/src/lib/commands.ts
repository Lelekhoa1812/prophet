export function sideTask(text: string): string | null {
  const match = /^\s*\/btw(?:\s+([\s\S]*))?$/i.exec(text);
  return match ? (match[1] ?? "").trim() : null;
}

export function composerSubmission(shown: string, busy: boolean, blocked: boolean, working: boolean, allowSide: boolean) {
  const task = allowSide ? sideTask(shown) : null;
  const side = task !== null;
  return { side, canSend: shown.length >= 3 && shown.length <= 2000 && !busy &&
    (side ? task.length > 0 : !blocked && !working) };
}

// The leading "/agents" or "/btw" the server reads as a command (runtime/commands.py), as [start, end) offsets in the
// text. Only the very start of the message counts, and the word must end there ("/btwx" and "ask /btw" are plain text).
export function leadingCommand(text: string): [number, number] | null {
  const match = /^(\s*)(\/(?:agents|btw))(?=$|\s)/i.exec(text);
  return match ? [match[1].length, match[1].length + match[2].length] : null;
}
