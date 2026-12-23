// Keeps only the answer to the newest request. A response that arrives after a newer request started, or after the view
// moved to another item (cancel), is stale and must not be written to the screen.
export type LatestGate = {
  begin: () => number;
  isCurrent: (token: number) => boolean;
  cancel: () => void;
};

export function latestGate(): LatestGate {
  let current = 0;
  return {
    begin: () => ++current,
    isCurrent: (token) => token === current,
    cancel: () => {
      current += 1;
    },
  };
}
