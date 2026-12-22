// What the lead decided to research, and whom it sent. Read from the mission's stored steps; nothing here asks the model.
type Obj = Record<string, any>;

export type PlanFactor = { name: string; lens: string; order: string; mechanism: string; look_for: string };
export type ResearchPlan = { decision: string; factors: PlanFactor[]; set_aside: { name: string; why: string }[] };

const text = (v: unknown): string => (typeof v === "string" ? v.trim() : "");
const rows = (v: unknown): Obj[] => (Array.isArray(v) ? v.filter((r) => r && typeof r === "object") : []);

// The pieces of work one step handed out, by name where the lead gave one. The lead may write them in tasks, lanes or task.
export function handedOut(plan: Obj): string[] {
  for (const key of ["lanes", "tasks"]) {
    const named = rows(plan[key]).map((r) => text(r.name) || text(r.task)).filter(Boolean);
    if (named.length > 0) return named;
  }
  return [text(plan.task)].filter(Boolean);
}

export function handOverTitle(plan: Obj): string {
  const n = handedOut(plan).length;
  return n > 1 ? `Sent out ${n} researchers` : "Asked a specialist";
}

export function workingLine(plan: Obj): string {
  const n = handedOut(plan).length;
  return n > 1 ? `${n} researchers are working on separate parts` : "A specialist is working on one part";
}

export function researchPlanOf(steps: { name: string; output: unknown }[]): ResearchPlan | null {
  const out = steps.find((s) => s.name === "research_plan")?.output as Obj | null | undefined;
  const factors = rows(out?.factors)
    .map((f) => ({ name: text(f.name), lens: text(f.lens), order: text(f.order), mechanism: text(f.mechanism), look_for: text(f.look_for) }))
    .filter((f) => f.name);
  if (factors.length === 0) return null;
  return {
    decision: text(out?.decision),
    factors,
    set_aside: rows(out?.set_aside).map((s) => ({ name: text(s.name), why: text(s.why) })).filter((s) => s.name),
  };
}

export function planSummary(plan: ResearchPlan): string {
  const aside = plan.set_aside.length ? `, ${plan.set_aside.length} set aside` : "";
  return `Research plan: ${plan.factors.length} ${plan.factors.length === 1 ? "factor" : "factors"}${aside}`;
}

const REACH: Record<string, string> = { direct: "direct", second_order: "indirect", knock_on: "knock-on" };
export const reachWord = (order: string): string => REACH[order] ?? order.replace(/_/g, " ");
