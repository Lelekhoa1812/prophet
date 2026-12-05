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
