import { ArrowLeft, CheckCircle2, Circle, CircleAlert, CircleMinus, Lightbulb, ListChecks, Mail, MessagesSquare, PanelRightClose, Wrench } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useAgentSession, type AgentMessage, type ReportCard, type SessionEntry } from "../lib/activity";
import { humanise } from "../lib/format";
import { cn } from "../lib/utils";
import { agentName, agentNumber, stateOf, StateDot } from "./ActivityPanel";
import { IconButton, Spinner } from "./ui";

// ``n`` is the entry's place in this agent's own session. The ledger index (e.step) of a parallel lane is a branch number
// such as 401902, which means nothing to a reader.
function Entry({ e, n }: { e: SessionEntry; n: number }) {
  if (e.role === "plan") {
    return (
      <li className="flex gap-2">
        <Lightbulb aria-hidden="true" className="mt-1 size-4 shrink-0 text-ember" />
        <div className="min-w-0 flex-1">
          <p className="text-micro font-semibold text-sand-2">
            Step {n} · {e.action === "call_tool" && e.tool ? `calls ${humanise(e.tool)}` : humanise(e.action ?? "plan")}
          </p>
          {e.rationale && <p className="text-caption whitespace-pre-wrap text-sand-0 [overflow-wrap:anywhere]">{e.rationale}</p>}
          {e.args && (
            <details className="mt-0.5">
              <summary className="cursor-pointer text-micro text-sand-2 hover:text-sand-0">Arguments</summary>
              <pre className="mt-1 max-h-60 overflow-auto rounded-md bg-night-0 p-2 font-mono text-micro whitespace-pre-wrap text-sand-1 [overflow-wrap:anywhere]">{e.args}</pre>
            </details>
          )}
        </div>
      </li>
    );
  }
  if (e.role === "result") {
    return (
      <li className="flex gap-2">
        {e.ok ? <Wrench aria-hidden="true" className="mt-1 size-4 shrink-0 text-sand-2" /> : <CircleAlert aria-hidden="true" className="mt-1 size-4 shrink-0 text-bad" />}
        <details className="min-w-0 flex-1">
          <summary className="cursor-pointer text-micro font-semibold text-sand-2 hover:text-sand-0">
            {e.ok ? "Result" : "Error"} from {humanise(e.tool ?? "tool")}
          </summary>
          <pre className="mt-1 max-h-80 overflow-auto rounded-md bg-night-0 p-2 font-mono text-micro whitespace-pre-wrap text-sand-1 [overflow-wrap:anywhere]">{e.text}</pre>
        </details>
      </li>
    );
  }
  if (e.role === "evaluation") {
    const s = stateOf(e.verdict ?? "");
    return (
      <li className="flex gap-2">
        <CheckCircle2 aria-hidden="true" className={cn("mt-1 size-4 shrink-0", s.tone === "ok" ? "text-ok" : "text-sand-2")} />
        <div className="min-w-0 flex-1">
          <p className="text-micro font-semibold text-sand-2">Check · {s.label}</p>
          <p className="text-caption whitespace-pre-wrap text-sand-1 [overflow-wrap:anywhere]">{e.text}</p>
        </div>
      </li>
    );
  }
  return (
    <li className="flex gap-2">
      <MessagesSquare aria-hidden="true" className="mt-1 size-4 shrink-0 text-sand-2" />
      <details className="min-w-0 flex-1">
        <summary className="cursor-pointer text-micro font-semibold text-sand-2 hover:text-sand-0">Messages from the other lanes</summary>
        <pre className="mt-1 max-h-60 overflow-auto rounded-md bg-night-0 p-2 font-mono text-micro whitespace-pre-wrap text-sand-1 [overflow-wrap:anywhere]">{e.text}</pre>
      </details>
    </li>
  );
}

const OUTCOME_LABEL: Record<string, string> = {
  completed: "Every criterion met",
  completed_with_limits: "Met, with criteria shown unavailable",
  incomplete: "Some criteria still open",
  failed: "Failed",
};

const CRITERION: Record<string, { label: string; icon: ReactNode }> = {
  met: { label: "Met", icon: <CheckCircle2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ok" /> },
  unavailable: { label: "Unavailable", icon: <CircleMinus aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ember" /> },
  not_met: { label: "Not met", icon: <CircleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-bad" /> },
  open: { label: "Open", icon: <Circle aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-sand-2" /> },
};

// The structured report: the outcome, then each done-when criterion with the status its evidence supports.
function ReportChecklist({ report }: { report: ReportCard }) {
  return (
    <div className="rounded-lg border border-sand-2/25 p-2">
      <p className="mb-1 flex items-center gap-1.5 text-micro font-semibold text-sand-2">
        <ListChecks aria-hidden="true" className="size-4" /> Done when · {OUTCOME_LABEL[report.outcome] ?? humanise(report.outcome)}
      </p>
      <ul className="grid gap-1.5">
        {report.criteria.map((c) => {
          const look = CRITERION[c.status] ?? CRITERION.open;
          return (
            <li key={c.id} className="flex gap-2">
              {look.icon}
              <div className="min-w-0 flex-1">
                <p className="text-caption text-sand-0 [overflow-wrap:anywhere]">
                  <span className="font-semibold">{c.id}</span> {c.text}
                </p>
                <p className="text-micro text-sand-2 [overflow-wrap:anywhere]">
                  {look.label}
                  {c.evidence ? ` · ${c.evidence}` : ""}
                  {c.claimed ? ` · claimed ${humanise(c.claimed)} without evidence from its own steps` : ""}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function who(id: string): string {
  if (id === "main") return "Lead";
  if (id.startsWith("side:")) return "Side request";
  return `Sub-agent ${id.replace(/^a/, "")}`;
}

function Messages({ items, self }: { items: AgentMessage[]; self: string }) {
  return (
    <div>
      <p className="mb-2 flex items-center gap-1.5 text-micro font-semibold text-sand-2">
        <Mail aria-hidden="true" className="size-4" /> Messages ({items.length})
      </p>
      <ol className="grid gap-2">
        {items.map((m) => (
          <li key={m.seq} className="rounded-md bg-night-0 p-2">
            <p className="text-micro font-semibold text-sand-2">
              {m.from === self ? `To ${who(m.to)}` : `From ${who(m.from)}`}
              {m.kind && m.kind !== "message" ? ` · ${humanise(m.kind)}` : ""}
            </p>
            <p className="text-caption whitespace-pre-wrap text-sand-1 [overflow-wrap:anywhere]">{m.text}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

// One sub-agent in full: its brief, the report it returned, and its session in order (each plan, tool result, message read
// from the board, and check).
export function AgentSessionView({ missionId, agentId, onBack, onClose }: { missionId: string; agentId: string; onBack: () => void; onClose: () => void }) {
  const { session, error } = useAgentSession(missionId, agentId);
  const [fullTask, setFullTask] = useState(false);
  const title = session ? agentName(session) : `Sub-agent ${agentId.replace(/^a/, "")}`;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-1 border-b border-sand-2/20 px-2 py-2">
        <IconButton label="Back to activity" icon={<ArrowLeft aria-hidden="true" className="size-5" />} onClick={onBack} />
        <h2 className="min-w-0 flex-1 truncate text-caption font-semibold text-sand-0">{title}</h2>
        <IconButton label="Hide activity" icon={<PanelRightClose aria-hidden="true" className="size-5" />} onClick={onClose} />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {error && <p role="alert" className="text-caption text-bad">{error}</p>}
        {!session && !error && <p className="flex items-center gap-2 text-caption text-sand-2"><Spinner className="size-4" /> Loading</p>}
        {session && (
          <div className="grid gap-4">
            <div className="flex items-start gap-2">
              <StateDot status={session.status} />
              <p className="text-micro text-sand-2">
                {stateOf(session.status).label} · {agentNumber(session)} · {humanise(session.agent_type)}
                {session.lane && " · research lane"}
              </p>
            </div>
            <div>
              <p className="mb-1 text-micro font-semibold text-sand-2">Task</p>
              <p className={cn("text-caption whitespace-pre-wrap text-sand-0 [overflow-wrap:anywhere]", !fullTask && "line-clamp-6")}>
                {session.task || "No brief was recorded."}
              </p>
              {session.task.length > 360 && (
                <button type="button" onClick={() => setFullTask((v) => !v)} className="mt-1 text-micro text-sand-2 underline-offset-2 hover:text-sand-0 hover:underline">
                  {fullTask ? "Show less" : "Show the whole brief"}
                </button>
              )}
              {session.deliverable && (
                <>
                  <p className="mt-2 mb-1 text-micro font-semibold text-sand-2">Asked to return</p>
                  <p className="text-caption whitespace-pre-wrap text-sand-1 [overflow-wrap:anywhere]">{session.deliverable}</p>
                </>
              )}
            </div>
            {session.report && session.report.criteria.length > 0 && <ReportChecklist report={session.report} />}
            {(session.answer || session.findings.length > 0) && (
              <div className="rounded-lg border border-sand-2/25 p-2">
                <p className="mb-1 text-micro font-semibold text-sand-2">Report</p>
                {session.answer && <p className="text-caption whitespace-pre-wrap text-sand-0 [overflow-wrap:anywhere]">{session.answer}</p>}
                {session.findings.length > 0 && (
                  <ul className="mt-1 list-disc pl-5 text-caption text-sand-1">
                    {session.findings.map((f, k) => <li key={k}>{f}</li>)}
                  </ul>
                )}
              </div>
            )}
            {session.messages && session.messages.length > 0 && <Messages items={session.messages} self={session.agent_id} />}
            <div>
              <p className="mb-2 text-micro font-semibold text-sand-2">Session ({session.entries.length} entries)</p>
              {session.entries.length === 0 ? (
                <p className="text-micro text-sand-2">No steps yet.</p>
              ) : (
                <ol className="grid gap-3">
                  {session.entries.map((e, k) => <Entry key={`${e.step}-${k}`} e={e} n={session.entries.slice(0, k + 1).filter((x) => x.role === "plan").length} />)}
                </ol>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
