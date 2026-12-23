// The one-line summary of what a notebook may share. Pure, so the wording can be tested.
// paid_search: whether the notebook may use the owner's paid search keys. A missing value counts as off.
export type SharingInput = {
  web_research: boolean;
  paid_search?: boolean | null;
  providers: string[] | null;
  available: { name: string; label: string }[];
};

export function sharingSummary(s: SharingInput): string {
  const allowed = s.providers ?? s.available.map((p) => p.name);
  const labels = s.available.filter((p) => allowed.includes(p.name)).map((p) => p.label);
  const providerText =
    s.providers === null
      ? "every configured model provider may receive its data"
      : labels.length > 0
        ? `only ${labels.join(", ")} may receive its data`
        : "no model provider may receive its data";
  const web = s.web_research ? "web research is on" : "web research is off";
  const paid = s.paid_search === true ? "paid search is on" : "paid search is off";
  return `${web}; ${paid}; ${providerText}.`;
}
