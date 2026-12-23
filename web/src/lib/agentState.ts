import { hasStatus, statusInfo, type Tone } from "./utils.ts";

function readable(name: string): string {
  const s = name.replace(/[_-]+/g, " ").trim();      // the same words as format.humanise
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : name;
}

// Plain words for the states a task, a code run or a sub-agent can be in. The words come from the one status map in utils.ts,
// shared with missions. A sub-agent's status comes from three places: open (store.OPEN_AGENT), its own lane result (goal.py),
// and the mission's end copied onto it (store.AGENT_CLOSE). tests/agent-state.test.ts lists them all, so a new one cannot reach
// the screen as a raw key.

export type AgentTone = Tone;

export function stateOf(status: string): { label: string; tone: AgentTone } {
  if (hasStatus(status)) return statusInfo(status);
  return { label: readable(status), tone: "sand" };
}
