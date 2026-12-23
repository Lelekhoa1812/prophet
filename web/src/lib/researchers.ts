// The researchers a run started, one line each, read from its stored events (agent.started, written when each one starts).
// The mission response carries no status for a researcher, so the line says what it was asked to do, not whether it is done.
export type Researcher = { id: string; name: string; task: string };

const LONGEST = 140;

export function researchersOf(events: { kind: string; payload: Record<string, unknown> }[]): Researcher[] {
  const seen = new Map<string, Researcher>();
  for (const e of events) {
    if (e.kind !== "agent.started") continue;
    const id = typeof e.payload.agent_id === "string" ? e.payload.agent_id : "";
    if (!id || seen.has(id)) continue;
    const name = typeof e.payload.name === "string" ? e.payload.name.trim() : "";
    const task = typeof e.payload.task === "string" ? e.payload.task.replace(/\s+/g, " ").trim() : "";
    const cut = task.length > LONGEST ? `${task.slice(0, LONGEST).trimEnd()}…` : task;
    seen.set(id, { id, name: name || "Researcher", task: cut || "No brief recorded." });
  }
  return [...seen.values()];
}
