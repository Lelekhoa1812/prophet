import { useEffect, useState } from "react";
import { api, type SideMission, type ToolInfo } from "../lib/api";
import { errorMessage, isGone } from "../lib/format";
import { isWorking } from "../lib/utils";
import { NotebookTurn } from "./NotebookTurn";
import { Spinner } from "./ui";

export function SideRequests({ rootId, refreshKey, tools, onEdit }: {
  rootId: string; refreshKey: number; tools: Record<string, ToolInfo>; onEdit: (goal: string) => void;
}) {
  const [items, setItems] = useState<SideMission[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      try {
        const rows = await api.sideMissions(rootId);
        if (cancelled) return;
        setItems(rows);
        setError(null);
        if (rows.some((s) => isWorking(s.status) || ["waiting_user", "checkpoint", "interrupted"].includes(s.status))) {
          timer = setTimeout(poll, 2000);
        }
      } catch (err) {
        if (cancelled) return;
        setError(errorMessage(err, "Couldn't refresh side requests."));
        if (!isGone(err)) timer = setTimeout(poll, 4000);
      }
    }
    void poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [rootId, refreshKey, nonce]);

  async function retry(goal: string) {
    try {
      await api.createSide(rootId, goal, crypto.randomUUID());
      setNonce((n) => n + 1);
    } catch (err) { setError(errorMessage(err, "Couldn't retry this side request.")); }
  }

  if (!items.length && !error) return null;
  return <section aria-label="Side requests" className="mt-6 grid gap-4 border-l border-sand-2/25 pl-4">
    {error && <p role="alert" className="text-caption text-bad">{error}</p>}
    {items.map((item) => <details key={item.id} open className="grid gap-3 rounded-lg border border-sand-2/15 p-4">
      <summary className="cursor-pointer text-caption text-sand-1">
        {isWorking(item.status) && <Spinner />} Side request · {item.status.replaceAll("_", " ")}
      </summary>
      <div className="mt-4">
        <NotebookTurn key={`${item.id}:${item.status}`} missionId={item.id} tools={tools} onRetry={(goal) => void retry(goal)} onEdit={onEdit} />
      </div>
      {isWorking(item.status) && <button type="button" className="mt-3 text-caption text-sand-1 underline"
        onClick={() => void api.cancel(item.id).then(() => setNonce((n) => n + 1)).catch((err) => setError(errorMessage(err, "Couldn't stop this side request.")))}>
        Stop side request
      </button>}
    </details>)}
  </section>;
}
