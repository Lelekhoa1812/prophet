import { Check, ChevronLeft, ChevronRight, MessageCircleQuestion, Pencil } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { api, type OpenQuestion } from "../lib/api";
import { errorMessage } from "../lib/format";
import { cn } from "../lib/utils";
import { Button, Card, IconButton, Spinner } from "./ui";

type Answers = Record<string, string | string[]>;

const OTHER = "\u0000other";
export const SKIPPED = "Skipped: use your best judgement";

// How long a picked option stays on screen before the card moves on by itself. Long enough to see the choice land.
const ADVANCE_MS = 260;

// Questions from the agent, one at a time in a single card, the way Claude asks them: a progress rail and "2 of 4" with
// back and forward arrows, numbered options (press 1 to 9), a choice by mouse or touch moves on by itself, and a last
// step to review every answer before sending. A single question skips the rail and the review. Single choice uses native
// radios and multiple choice native checkboxes (visually hidden, so arrow keys, focus and screen readers keep working).
// Every question can be skipped; the agent is told to use its own judgement.
//
// The agent may have several open asks at once. They are all one stepper here, never a stack of cards: each question
// keeps its own id, and Send answers posts one answer per ask.
export function QuestionCard({ questions, onAnswered }: { questions: OpenQuestion[]; onAnswered: () => void }) {
  // The answer key is unique across asks (two asks may both use the header "Scope"); the header is only for display.
  const specs = questions.flatMap((q) => (q.payload.questions ?? []).map((spec) => ({ ...spec, qid: q.id, key: `${q.id}|${spec.header}` })));
  const sentIds = useRef<Set<string>>(new Set()); // asks already posted, so a retry after a failure does not post them twice
  const total = specs.length;
  const [answers, setAnswers] = useState<Answers>({});
  const [custom, setCustom] = useState<Record<string, string>>({});
  const [step, setStep] = useState(0); // 0..total-1 is a question; total is the review (only when there are 2 or more)
  const [dir, setDir] = useState<1 | -1>(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stepRef = useRef(0); // the step as of the last move, readable from a timer
  const moved = useRef(false); // true once the person has changed step: only then does focus follow the card
  const headingRef = useRef<HTMLDivElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const hasReview = total > 1;
  const lastStep = hasReview ? total : total - 1;
  const onReview = hasReview && step === total;

  const resolved = (header: string, multi: boolean): string | string[] | null => {
    const a = answers[header];
    if (multi) {
      if (!Array.isArray(a) || a.length === 0) return null;
      const out = a.map((x) => (x === OTHER ? (custom[header] ?? "").trim() : x)).filter(Boolean);
      return out.length > 0 ? out : null;
    }
    if (typeof a !== "string" || !a) return null;
    if (a === OTHER) return (custom[header] ?? "").trim() || null;
    return a;
  };
  const isAnswered = (i: number) => resolved(specs[i].key, specs[i].multiSelect) !== null;
  const answeredCount = specs.filter((_, i) => isAnswered(i)).length;
  const complete = total > 0 && answeredCount === total;
  // The furthest step that can be opened: the first question without an answer, or the review when all have one.
  const firstOpen = specs.findIndex((_, i) => !isAnswered(i));
  const reach = firstOpen === -1 ? lastStep : Math.min(firstOpen, lastStep);

  const cancelAdvance = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  };
  useEffect(() => cancelAdvance, []);

  const show = (next: number) => {
    moved.current = true;
    setDir(next > stepRef.current ? 1 : -1);
    stepRef.current = next;
    setStep(next);
    setError(null);
  };
  // Manual moves are held to the furthest step that is open (reach); the automatic ones below have just set the answer.
  const go = (n: number) => {
    cancelAdvance();
    const next = Math.max(0, Math.min(n, reach, lastStep));
    if (next !== step) show(next);
  };

  // After a step change the card's heading takes focus, so a screen reader reads the new question and Tab lands on its
  // options. Not on first render: a card that appears while the agent works must not pull the page away.
  useEffect(() => {
    if (moved.current) headingRef.current?.focus({ preventScroll: true });
  }, [step]);

  const setSingle = (header: string, label: string) => setAnswers((p) => ({ ...p, [header]: label }));
  // A real option replaces a skip, so the skip marker never travels with an answer.
  const toggleMulti = (header: string, label: string) =>
    setAnswers((p) => {
      const cur = Array.isArray(p[header]) ? (p[header] as string[]).filter((x) => x !== SKIPPED) : [];
      return { ...p, [header]: cur.includes(label) ? cur.filter((x) => x !== label) : [...cur, label] };
    });

  // A pointer choice on a single-choice question moves on after a beat. A keyboard arrow also "clicks" a radio (detail 0),
  // so it never advances: the person is still looking through the options and presses Enter when they decide.
  const advanceSoon = (from: number) => {
    if (!hasReview && from >= total - 1) return; // one question: stay, so "Send answers" is the single, deliberate act
    cancelAdvance();
    timer.current = setTimeout(() => show(Math.min(from + 1, lastStep)), ADVANCE_MS);
  };

  const pick = (si: number, optIndex: number, viaPointer: boolean) => {
    const spec = specs[si];
    const opts = spec.options;
    const label = optIndex < opts.length ? opts[optIndex].label : OTHER;
    if (spec.multiSelect) return toggleMulti(spec.key, label);
    setSingle(spec.key, label);
    if (viaPointer && label !== OTHER) advanceSoon(si);
  };

  const skip = (si: number) => {
    const spec = specs[si];
    if (spec.header === "Approval" || spec.header === "Plan") return; // Approve is the choice; Skip would read as best judgement.
    setAnswers((p) => ({ ...p, [spec.key]: spec.multiSelect ? [SKIPPED] : SKIPPED }));
    if (si < lastStep) {
      cancelAdvance();
      show(si + 1);
    }
  };

  const send = async () => {
    if (!complete || busy) return;
    setBusy(true);
    setError(null);
    try {
      for (const q of questions) {
        if (sentIds.current.has(q.id)) continue;
        const out: Answers = {};
        for (const sp of specs.filter((x) => x.qid === q.id)) out[sp.header] = resolved(sp.key, sp.multiSelect) as string | string[];
        await api.answer(q.id, out);
        sentIds.current.add(q.id);
      }
      onAnswered();
    } catch (err) {
      setError(errorMessage(err, "Couldn't send your answer. Try again."));
    } finally {
      setBusy(false);
    }
  };

  // Enter (or the primary button) is the one gesture: next question, then review, then send.
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (busy) return;
    if (step < lastStep) {
      if (isAnswered(step)) go(step + 1);
      return;
    }
    void send();
  };

  // Number keys choose the matching option, like the numbers on the rows. Ignored while typing in the free-text field.
  const onKeyDown = (e: KeyboardEvent<HTMLFormElement>) => {
    // Enter moves on from the heading, a radio, a checkbox or the text field. Buttons keep their own Enter.
    if (e.key === "Enter" && (e.target === headingRef.current || e.target instanceof HTMLInputElement)) {
      e.preventDefault();
      submit();
      return;
    }
    if (onReview || e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target as HTMLElement;
    if (t instanceof HTMLInputElement && t.type === "text") return;
    const n = Number(e.key);
    if (!Number.isInteger(n) || n < 1 || n > specs[step].options.length + 1) return;
    e.preventDefault();
    pick(step, n - 1, true);
  };

  if (total === 0) return null;
  const spec = specs[Math.min(step, total - 1)];
  const nextLabel = step < lastStep ? (hasReview && step === total - 1 ? "Review" : "Next") : "Send answers";
  const canAdvance = onReview ? complete : isAnswered(step);
  const sel = answers[spec.key];
  const skipped = sel === SKIPPED || (Array.isArray(sel) && sel[0] === SKIPPED);
  const display = (i: number): string[] => {
    const r = resolved(specs[i].key, specs[i].multiSelect);
    if (r === null) return [];
    return Array.isArray(r) ? r : [r];
  };

  return (
    <Card className="border-ember/40" role="group" aria-label="Questions from Prophet">
      <form onSubmit={submit} onKeyDown={onKeyDown} className="grid gap-4 p-4 sm:gap-5 sm:p-5">
        {/* Top row: what this card is, and where you are in it. */}
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <MessageCircleQuestion aria-hidden="true" className="size-5 shrink-0 text-ember" />
            <span className="truncate rounded-full bg-ember-soft px-3 py-0.5 text-caption font-semibold text-ember-strong">
              {onReview ? "Review" : spec.header}
            </span>
          </div>
          {hasReview && (
            <div className="flex shrink-0 items-center gap-1.5">
              <IconButton
                label="Previous question"
                icon={<ChevronLeft aria-hidden="true" className="size-4" />}
                onClick={() => go(step - 1)}
                disabled={step === 0}
                className="size-9 border border-sand-2/40 hover:border-sand-1"
              />
              <span className="min-w-14 text-center text-caption text-sand-1 tabular-nums">
                {`${onReview ? total : step + 1} of ${total}`}
              </span>
              <IconButton
                label={step === total - 1 ? "Review answers" : "Next question"}
                icon={<ChevronRight aria-hidden="true" className="size-4" />}
                onClick={() => go(step + 1)}
                disabled={onReview || step >= reach}
                className="size-9 border border-sand-2/40 hover:border-sand-1"
              />
            </div>
          )}
        </div>

        {hasReview && (
          <ol aria-label="Progress" className="-mt-1 flex gap-1.5">
            {specs.map((s, i) => (
              <li key={`${s.header}-${i}`} className="min-w-0 flex-1">
                <button
                  type="button"
                  onClick={() => go(i)}
                  disabled={i > reach}
                  aria-current={i === step ? "step" : undefined}
                  aria-label={`Question ${i + 1}: ${s.header}, ${isAnswered(i) ? "answered" : "not answered"}`}
                  className="group/seg flex h-5 w-full items-center disabled:cursor-not-allowed"
                >
                  <span
                    className={cn(
                      "h-1 w-full rounded-full transition-colors duration-200 group-hover/seg:group-enabled/seg:bg-ember-strong",
                      i === step ? "bg-ember" : isAnswered(i) ? "bg-ember/55" : "bg-sand-2/30",
                    )}
                  />
                </button>
              </li>
            ))}
          </ol>
        )}

        {/* One step at a time. A fresh key replays the short slide in the direction of travel. */}
        <div key={step} className={cn("grid gap-4", moved.current && (dir === 1 ? "step-in-fwd" : "step-in-back"))}>
          <div ref={headingRef} tabIndex={-1} className="grid gap-1 outline-none focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ember">
            {onReview ? (
              <>
                <h3 className="text-lead font-bold text-sand-0 text-balance">Review your answers</h3>
                <p className="text-caption text-sand-1">Prophet carries on as soon as you send them.</p>
              </>
            ) : (
              <>
                <h3 className="text-lead font-bold text-sand-0 text-balance whitespace-pre-wrap [overflow-wrap:anywhere]">{spec.question}</h3>
                <p className="text-caption text-sand-2">{spec.multiSelect ? "Select all that apply" : "Select one"}</p>
              </>
            )}
          </div>

          {onReview ? (
            <dl className="grid divide-y divide-sand-2/20 rounded-lg border border-sand-2/25 bg-night-0/40">
              {specs.map((s, i) => {
                const values = display(i);
                const wasSkipped = values[0] === SKIPPED;
                return (
                  <div key={`${s.header}-${i}`} className="flex items-start justify-between gap-3 px-3.5 py-3">
                    <div className="grid min-w-0 gap-0.5">
                      <dt className="text-caption text-sand-1 text-balance whitespace-pre-wrap [overflow-wrap:anywhere]">{s.question}</dt>
                      <dd className={cn("text-base [overflow-wrap:anywhere]", wasSkipped ? "text-sand-1 italic" : "text-sand-0")}>
                        {wasSkipped ? "Skipped, Prophet will use its best judgement" : values.join(", ")}
                      </dd>
                    </div>
                    <button
                      type="button"
                      onClick={() => go(i)}
                      aria-label={`Change your answer to: ${s.question}`}
                      className="-mr-1.5 inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-md px-2 text-caption text-sand-1 transition-colors hover:bg-night-2 hover:text-sand-0"
                    >
                      <Pencil aria-hidden="true" className="size-3.5" />
                      Change
                    </button>
                  </div>
                );
              })}
            </dl>
          ) : (
            <fieldset className="grid min-w-0 gap-2">
              <legend className="sr-only">{spec.question}</legend>
              {[...spec.options, { label: OTHER, description: "" }].map((opt, oi) => {
                const isOtherOpt = opt.label === OTHER;
                const checked = spec.multiSelect ? Array.isArray(sel) && sel.includes(opt.label) : sel === opt.label;
                return (
                  <label
                    key={`${step}-${oi}`}
                    // The pointer path only: a keyboard arrow on a radio also bubbles a click here, with detail 0.
                    onClick={(e) => {
                      if (e.detail > 0 && !spec.multiSelect && !isOtherOpt && !(e.target instanceof HTMLInputElement)) {
                        advanceSoon(step);
                      }
                    }}
                    className={cn(
                      // relative: the radio is sr-only (absolute). Without a positioned label it sits at the corner of the
                      // page layout, and focusing it on click scrolls the whole app away from the card.
                      "group relative flex min-h-12 cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors",
                      "border-sand-2/30 bg-night-0/40 hover:border-sand-1",
                      "has-checked:border-ember has-checked:bg-ember-soft",
                      "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ember",
                    )}
                  >
                    <input
                      type={spec.multiSelect ? "checkbox" : "radio"}
                      name={`${spec.qid}-${step}`}
                      checked={checked}
                      onChange={() => pick(step, oi, false)}
                      className="sr-only"
                    />
                    <span
                      aria-hidden="true"
                      className={cn(
                        "mt-px grid size-7 shrink-0 place-items-center rounded-md border border-sand-2/60 text-micro font-semibold text-sand-1 tabular-nums transition-colors",
                        "group-has-checked:border-ember group-has-checked:bg-ember group-has-checked:text-night-0",
                      )}
                    >
                      <span className="group-has-checked:hidden">{oi + 1}</span>
                      <Check className="hidden size-4 group-has-checked:block" strokeWidth={3} />
                    </span>
                    <span className="grid min-w-0 flex-1 gap-0.5 pt-0.5">
                      <span className="text-base font-medium text-sand-0">{isOtherOpt ? "Something else" : opt.label}</span>
                      {opt.description && <span className="text-caption text-sand-1">{opt.description}</span>}
                      {isOtherOpt && checked && (
                        <input
                          type="text"
                          autoFocus
                          value={custom[spec.key] ?? ""}
                          onChange={(e) => setCustom((p) => ({ ...p, [spec.key]: e.target.value }))}
                          aria-label={`Your answer to: ${spec.question}`}
                          placeholder="Type your answer"
                          className="mt-1.5 w-full rounded-md border border-sand-2/50 bg-night-0 px-2.5 py-1.5 text-base text-sand-0 placeholder:text-sand-2 focus:border-ember focus:outline-none"
                        />
                      )}
                    </span>
                  </label>
                );
              })}
              {skipped && <p className="text-caption text-sand-1">Skipped. Prophet will use its best judgement.</p>}
            </fieldset>
          )}
        </div>

        <p className="sr-only" role="status" aria-live="polite">
          {onReview ? "Review your answers" : hasReview ? `Question ${step + 1} of ${total}` : ""}
        </p>

        {error && (
          <p role="alert" className="text-base text-bad">
            {error}
          </p>
        )}

        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
          <div className="flex items-center gap-1">
            {hasReview && step > 0 && (
              <Button variant="ghost" onClick={() => go(step - 1)} className="-ml-2 px-2.5">
                <ChevronLeft aria-hidden="true" className="size-4" />
                Back
              </Button>
            )}
            {!onReview && spec.header !== "Approval" && spec.header !== "Plan" && (
              <Button variant="ghost" onClick={() => skip(step)} aria-label={`Skip this question: ${spec.question}`}>
                Skip
              </Button>
            )}
          </div>
          <div className="flex items-center gap-3">
            {!hasReview && !canAdvance && <span className="hidden text-caption text-sand-2 sm:inline">{spec.header === "Approval" ? "Approve or reject to continue" : spec.header === "Plan" ? "Approve or change the plan to continue" : "Answer or skip to continue"}</span>}
            <Button type="submit" disabled={!canAdvance || busy}>
              {busy && <Spinner />}
              {busy ? "Sending" : nextLabel}
              {!busy && step < lastStep && <ChevronRight aria-hidden="true" className="size-4" />}
            </Button>
          </div>
        </div>
      </form>
    </Card>
  );
}
