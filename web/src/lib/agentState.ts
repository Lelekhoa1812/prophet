// No relative imports: node's test runner loads this file directly, and the typecheck refuses a ".ts" import path.
function readable(name: string): string {
  const s = name.replace(/[_-]+/g, " ").trim();      // the same words as format.humanise
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : name;
}

export type AgentTone = "ember" | "ok" | "bad" | "sand";

// Plain words for the states a task, a code run or a sub-agent can be in. A sub-agent's status comes from three places: open
// (store.OPEN_AGENT), its own lane result (goal.py), and the mission's end copied onto it (store.AGENT_CLOSE). tests/agent-state.test.ts
// lists them all, so a new one cannot reach the screen as a raw key.
export const AGENT_STATE: Record<string, { label: string; tone: AgentTone }> = {
  running: { label: "Working", tone: "ember" },
  created: { label: "Starting", tone: "ember" },
  started: { label: "Running", tone: "ember" },
  done: { label: "Done", tone: "ok" },
  met: { label: "Done", tone: "ok" },
  completed: { label: "Done", tone: "ok" },
  partial: { label: "Partly done", tone: "ember" },
  completed_with_gaps: { label: "Done, with gaps", tone: "sand" },
  superseded: { label: "Replaced by a retry", tone: "sand" },
  not_met: { label: "Not finished", tone: "sand" },
  // A lane that used up its share of calls or time (goal.py "the lane reached its ... allowance"); it showed as "Budget".
  budget: { label: "Ran out of its allowance", tone: "sand" },
  failed: { label: "Failed", tone: "bad" },
  stalled: { label: "Stuck", tone: "bad" },
  // Copied from the mission when its outcome is unknown; the same words the mission itself shows (lib/utils.ts).
  outcome_unknown: { label: "Paused for review", tone: "bad" },
  stopped: { label: "Stopped", tone: "sand" },
  cancelled: { label: "Stopped", tone: "sand" },
  checkpoint: { label: "Paused", tone: "ember" },
  waiting_user: { label: "Needs your answer", tone: "ember" },
};

export function stateOf(status: string): { label: string; tone: AgentTone } {
  return AGENT_STATE[status] ?? { label: readable(status), tone: "sand" };
}
