import { useEffect, useState } from "react";
import { api, type ArtifactRun, type ToolInfo } from "../lib/api";
import { useMission } from "../lib/useMission";
import type { Checkpoint } from "./MessageActions";
import { Turn } from "./Turn";
import type { SelectableModel } from "../lib/useModels";
import { Spinner } from "./ui";

// One question in a notebook. It is a mission: the same live view as a one-off forecast, loaded by its id.
export function NotebookTurn({
  missionId,
  tools,
  onRetry,
  onEdit,
  checkpoint,
  onFollowUp,
  showFollowUps = true,
  models,
  onRerun,
  onNotebookChange,
}: {
  missionId: string;
  tools: Record<string, ToolInfo>;
  onRetry: (goal: string) => void;
  onEdit: (goal: string) => void;
  checkpoint?: Checkpoint;
  onFollowUp?: (text: string) => void;
  showFollowUps?: boolean;
  models?: SelectableModel[];
  onRerun?: (modelId: string | null, quick: boolean) => void;
  onNotebookChange?: () => void;
}) {
  const { mission, error, refresh } = useMission(missionId);
  const answered = () => {
    refresh();
    onNotebookChange?.();
  };
  const [runs, setRuns] = useState<ArtifactRun[]>([]);
  const eventCount = mission?.events.length ?? 0;

  useEffect(() => {
    let cancelled = false;
    api
      .artifacts(missionId)
      .then((list) => !cancelled && setRuns(list))
      .catch(() => !cancelled && setRuns([]));
    return () => {
      cancelled = true;
    };
  }, [missionId, mission?.status, eventCount]);

  if (!mission) {
    return (
      <p role="status" className="flex items-center gap-2 text-base text-sand-1">
        {error ? <span className="text-bad">{error}</span> : <><Spinner /> Loading this question</>}
      </p>
    );
  }
  return (
    <>
      {error && (
        <p role="status" className="mb-2 text-caption text-bad">
          {error}
        </p>
      )}
      <Turn mission={mission} tools={tools} runs={runs} onAnswered={answered} onRetry={onRetry} onEdit={onEdit} checkpoint={checkpoint}
        onFollowUp={onFollowUp} showFollowUps={showFollowUps}
        models={models} onRerun={onRerun ? (id) => onRerun(id, mission.budget?.mode === "quick") : undefined} />
    </>
  );
}
