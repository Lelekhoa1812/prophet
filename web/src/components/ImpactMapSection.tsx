import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { ImpactMap } from "./ImpactMap";
import type { ImpactMapData } from "./ImpactMapModel";

// The impact map of a finished mission. A mission that recorded no factors shows nothing: the map belongs to questions that turn on
// outside forces, and an empty heading under every other answer would only be noise. A failed read is said, and can be tried again.
export function ImpactMapSection({ missionId }: { missionId: string }) {
  const [impact, setImpact] = useState<ImpactMapData | null>(null);
  const [failed, setFailed] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    let live = true;
    setFailed(false);
    api.impactMap(missionId).then(
      (data) => live && setImpact(data),
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [missionId, tries]);
  if (failed)
    return (
      <p className="text-caption text-sand-1">
        Couldn&apos;t load the impact map.{" "}
        <button type="button" onClick={() => setTries((n) => n + 1)} className="underline hover:text-ember">
          Try again
        </button>
      </p>
    );
  return impact && !impact.empty ? <ImpactMap impact={impact} /> : null;
}
