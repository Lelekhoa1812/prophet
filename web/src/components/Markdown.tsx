import { createContext, isValidElement, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ComponentPropsWithoutRef, type ReactElement, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeSanitize, { defaultSchema, type Options as SanitizeOptions } from "rehype-sanitize";
import { Check, Copy } from "lucide-react";
import "katex/dist/katex.min.css";
import { useTheme } from "../lib/theme";
import { citedRows } from "../lib/citedTable";
import { api, type ResearchSpan } from "../lib/api";
import { linkSpans, spanFromHref } from "../lib/spanTokens";
import { copyStatusLabel, shouldLoadSpan, type CopyStatus } from "../lib/markdownState";
import { imageSource } from "../lib/remoteImage";

// Answers are written as Markdown by the composer. This renders it as a document: bold, italic, links, lists, tables,
// footnote references, fenced snippets with a copy button, LaTeX maths ($inline$ and $$display$$), and Mermaid
// diagrams when the answer contains one.
// Nothing the model writes becomes live HTML: raw HTML is not parsed, the output is sanitised, links open with
// rel="noopener noreferrer", and Mermaid runs in its strict security level.
// Maths runs after sanitising. KaTeX builds its own markup from the TeX source and escapes the text it is given, so its
// output is not sanitised; the sanitiser only lets through the class names remark-math uses to mark maths.

const sanitizeSchema: SanitizeOptions = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    code: [...(defaultSchema.attributes?.code ?? []), ["className", "math-inline", "math-display"]],
  },
};

// Answers stored before the composer existed arrive as one long line. Where the structure is still visible, put the
// line breaks back so lists and paragraphs read as they were meant to. Text that already has line breaks is left alone.
export function repairFlat(text: string): string {
  const t = text.replace(/\r\n/g, "\n");
  if (t.includes("\n") || t.length < 160) return t;
  let out = t.replace(/ {2,}(?=(?:[-*•]|\d+[.)])\s)/g, "\n");
  out = out.replace(/ {2,}(?=#{1,4}\s)/g, "\n\n");
  out = out.replace(/ {2,}/g, "\n\n");
  return out;
}

// A dollar sign followed by a digit is almost always money ("$5 and $10"), not the start of a maths span, so it is escaped
// before the maths plugin sees it. Code spans and fenced blocks are left as they are.
export function escapeCurrency(text: string): string {
  return text
    .split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/)
    .map((part, i) => (i % 2 ? part : part.replace(/(^|[^\\$])\$(?=\d)/g, (_, before: string) => `${before}\\$`)))
    .join("");
}

const SAFE_URL = /^(https?:|mailto:|#|\/)/i;

// A citation is a link whose text is a number ("[[2]](https://...)" renders as "[2]"). Its source's title and date are in the
// answer's own Sources list ("2. [Title](https://...), 2026-12-09"), so a hover or focus card can show them without a fetch.
type SourceInfo = { title: string; date: string | null };
const SourcesContext = createContext<Map<string, SourceInfo>>(new Map());
const CITATION_TEXT = /^\[?\d{1,3}\]?$/;

export function sourceTitles(text: string): Map<string, SourceInfo> {
  const out = new Map<string, SourceInfo>();
  for (const m of text.matchAll(/\[([^\]\n]+)\]\((https?:[^)\s]+)\)(?:,\s*(\d{4}-\d{2}-\d{2}))?/g)) {
    const title = m[1].trim();
    if (CITATION_TEXT.test(title) || out.has(m[2])) continue;
    out.set(m[2], { title, date: m[3] ?? null });
  }
  return out;
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function Citation({ url, children }: { url: string; children: ReactNode }) {
  const info = useContext(SourcesContext).get(url);
  const tip = useId();
  const n = textOf(children).replace(/[[\]]/g, "");
  const host = hostOf(url);
  const card = useRef<HTMLSpanElement>(null);
  const [shift, setShift] = useState(0);
  // Keep the card inside the answer column: a citation near either edge would otherwise push half of it out of view.
  const place = () =>
    window.requestAnimationFrame(() => {
      const el = card.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const b = (el.closest("main") ?? document.documentElement).getBoundingClientRect();
      const delta = r.left < b.left + 8 ? b.left + 8 - r.left : r.right > b.right - 8 ? b.right - 8 - r.right : 0;
      if (delta) setShift((s) => s + delta);
    });
  return (
    <span className="group/cite relative inline-block" onMouseEnter={place} onFocus={place}>
      <a
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        aria-describedby={tip}
        className="rounded px-0.5 text-[0.85em] font-semibold text-ember-strong no-underline hover:bg-ember/15 focus-visible:outline-2 focus-visible:outline-ember"
      >
        [{n}]
      </a>
      <span
        id={tip}
        ref={card}
        role="tooltip"
        style={{ transform: `translateX(calc(-50% + ${shift}px))` }}
        className={
          "pointer-events-none invisible absolute bottom-full left-1/2 z-30 mb-1.5 grid w-72 max-w-[80vw] gap-0.5 " +
          "rounded-md border border-sand-2/30 bg-night-2 p-2.5 text-left text-caption leading-snug opacity-0 shadow-lg transition-opacity " +
          "group-hover/cite:visible group-hover/cite:opacity-100 group-focus-within/cite:visible group-focus-within/cite:opacity-100"
        }
      >
        <span className="font-semibold text-sand-0 [overflow-wrap:anywhere]">{info?.title ?? `Source ${n}`}</span>
        <span className="text-sand-2">
          {host}
          {info?.date ? ` · ${info.date}` : ""}
        </span>
      </span>
    </span>
  );
}

const TEXT = "[overflow-wrap:anywhere]";

// The result is announced through a live region beside the button, because the button's own label is its name and does not
// change. A refused copy says so rather than showing nothing.
function CopyButton({ text, label }: { text: string; label: string }) {
  const [status, setStatus] = useState<CopyStatus>("idle");
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const show = (next: CopyStatus) => {
    setStatus(next);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setStatus("idle"), 1600);
  };
  return (
    <>
      <button
        type="button"
        aria-label={label}
        onClick={() => {
          if (!navigator.clipboard) {
            show("failed");
            return;
          }
          navigator.clipboard.writeText(text).then(
            () => show("done"),
            () => show("failed"),
          );
        }}
        className="inline-flex min-h-10 items-center gap-1.5 rounded-md px-2 text-sm text-sand-1 transition-colors hover:bg-night-3 hover:text-sand-0 sm:min-h-8"
      >
        {status === "done" ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}
        <span>{copyStatusLabel(status)}</span>
      </button>
      <span role="status" className="sr-only">
        {status === "idle" ? "" : copyStatusLabel(status)}
      </span>
    </>
  );
}

function CodeBlock({ code, lang }: { code: string; lang: string }) {
  return (
    <figure className="m-0 overflow-hidden rounded-xl border border-sand-2/20 bg-night-1">
      <figcaption className="flex items-center justify-between gap-3 border-b border-sand-2/15 bg-night-2 py-0.5 pr-1 pl-3 text-sm text-sand-1">
        <span>{lang || "text"}</span>
        <CopyButton text={code} label={`Copy ${lang || "text"} snippet`} />
      </figcaption>
      <pre className="m-0 max-h-96 overflow-auto p-4 text-caption leading-snug text-sand-0">
        <code>{code}</code>
      </pre>
    </figure>
  );
}

let mermaidReady: Promise<typeof import("mermaid").default> | null = null;
function loadMermaid() {
  mermaidReady ??= import("mermaid").then((m) => m.default);
  return mermaidReady;
}

function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

// Diagram colours are read from the active theme, so a mode change redraws the picture.
function mermaidConfig() {
  const light = document.documentElement.dataset.theme === "light";
  const night1 = token("--color-night-1");
  const night2 = token("--color-night-2");
  const night3 = token("--color-night-3");
  const sand0 = token("--color-sand-0");
  const sand1 = token("--color-sand-1");
  const sand2 = token("--color-sand-2");
  const ember = token("--color-ember");
  const soft = token("--color-ember-soft");
  return {
    startOnLoad: false,
    securityLevel: "strict" as const,
    theme: "base" as const,
    fontFamily: '"IBM Plex Sans", system-ui, sans-serif',
    themeVariables: {
      darkMode: !light,
      background: night1,
      primaryColor: night3,
      secondaryColor: night2,
      tertiaryColor: night1,
      primaryTextColor: sand0,
      secondaryTextColor: sand0,
      tertiaryTextColor: sand0,
      primaryBorderColor: sand2,
      secondaryBorderColor: sand2,
      tertiaryBorderColor: sand2,
      lineColor: sand1,
      textColor: sand0,
      mainBkg: night3,
      nodeBorder: sand2,
      clusterBkg: night2,
      clusterBorder: sand2,
      titleColor: sand0,
      edgeLabelBackground: night1,
      nodeTextColor: sand0,
      actorBkg: night3,
      actorBorder: sand2,
      actorTextColor: sand0,
      actorLineColor: sand1,
      signalColor: sand1,
      signalTextColor: sand0,
      labelBoxBkgColor: night1,
      labelBoxBorderColor: sand2,
      labelTextColor: sand0,
      loopTextColor: sand0,
      noteBkgColor: soft,
      noteTextColor: sand0,
      noteBorderColor: ember,
      activationBkgColor: night2,
      activationBorderColor: sand2,
      sequenceNumberColor: sand0,
      sectionBkgColor: night3,
      altSectionBkgColor: night2,
      gridColor: sand2,
      taskBkgColor: night3,
      taskBorderColor: sand2,
      taskTextColor: sand0,
      taskTextOutsideColor: sand1,
      activeTaskBkgColor: soft,
      activeTaskBorderColor: ember,
      todayLineColor: ember,
    },
  };
}

function Diagram({ code }: { code: string }) {
  const theme = useTheme();
  const id = "mmd" + useId().replace(/[^a-zA-Z0-9]/g, "");
  const [svg, setSvg] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    setSvg(null);
    setFailed(false);
    const renderId = `${id}${theme}`;
    loadMermaid()
      .then((m) => {
        m.initialize(mermaidConfig());
        return m.render(renderId, code);
      })
      .then((r) => live && setSvg(r.svg))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
      document.getElementById("d" + renderId)?.remove();
    };
  }, [code, id, theme]);
  if (failed)
    return (
      <div className="grid gap-2">
        <p className="m-0 text-sm text-sand-1">This diagram could not be drawn. Its source is shown instead.</p>
        <CodeBlock code={code} lang="mermaid" />
      </div>
    );
  if (!svg)
    return (
      <div role="status" className="rounded-xl border border-sand-2/20 bg-night-1 p-4 text-sand-1">
        Drawing the diagram…
      </div>
    );
  return (
    <figure className="m-0 overflow-x-auto rounded-xl border border-sand-2/20 bg-night-1 p-4" aria-label="Diagram">
      {/* render-safety: ignore Mermaid builds this SVG itself in securityLevel strict, which escapes labels, drops click handlers and runs DOMPurify over the result */}
      <div className="mx-auto w-fit [&_svg]:h-auto [&_svg]:max-w-full" dangerouslySetInnerHTML={{ __html: svg }} />
    </figure>
  );
}

function textOf(node: ReactNode): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement(node)) return textOf((node.props as { children?: ReactNode }).children);
  return "";
}

const NUMERIC = /^[\s\-+−~≈$€£¥]*[\d][\d,.\s]*(?:%|[a-zA-Z]{0,3})?\s*$/;

// A column whose cells are nearly all numbers is right-aligned, header included, unless the author set an alignment.
function Table({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLTableElement>(null);
  useLayoutEffect(() => {
    const table = ref.current;
    if (!table) return;
    const rows = [...table.querySelectorAll("tr")].map((r) => [...r.children] as HTMLElement[]);
    const width = Math.max(0, ...rows.map((r) => r.length));
    for (let c = 0; c < width; c++) {
      const body = rows.slice(1).map((r) => r[c]).filter((el): el is HTMLElement => !!el && !!el.textContent?.trim());
      if (!body.length || body.some((el) => el.style.textAlign)) continue;
      const numeric = body.filter((el) => NUMERIC.test(el.textContent ?? "")).length / body.length >= 0.8;
      for (const r of rows) if (numeric && r[c]) r[c].style.textAlign = "right";
    }
  });
  return (
    <div className="overflow-x-auto rounded-xl border border-sand-2/20" tabIndex={0} role="region" aria-label="Table">
      <table ref={ref} className="w-full min-w-max border-collapse text-left text-caption">
        {children}
      </table>
    </div>
  );
}

// A citation span (roadmap item 8) opens the stored passage it names. The text is read on the first open, and a span the
// server cannot check says why instead of showing a passage.
// A cited table: the rows that hold the sentence's figures, with those cells marked. Built from spans, because the chip sits inside a
// paragraph, where a table element is not allowed; the roles give a screen reader the same table.
function CitedTable({ data, sentence }: { data: ResearchSpan; sentence: string }) {
  const { rows, found } = citedRows(data.rows ?? [], sentence);
  const cell = "table-cell border-b border-sand-2/20 px-2 py-1 align-top";
  return (
    <span className="grid gap-2 text-caption">
      <span className="text-sand-2">
        {data.title || hostOf(data.url ?? "")}.{" "}
        {found
          ? "Rows that hold a figure from this sentence, with the figure marked."
          : "No cell matches a figure in this sentence, so these are the table's first rows."}
      </span>
      <span className="block max-h-72 overflow-auto" tabIndex={0} role="region" aria-label="Rows of the cited table">
        <span role="table" aria-label={data.locator} className="table w-full border-collapse text-sand-1">
          <span role="row" className="table-row text-sand-2">
            {(data.columns ?? []).map((c, i) => (
              <span role="columnheader" key={i} className={`${cell} font-semibold`}>{c}</span>
            ))}
          </span>
          {rows.map((r) => (
            <span role="row" key={r.index} className="table-row">
              {r.cells.map((c, i) => (
                <span role="cell" key={i} className={cell}>
                  {r.marked[i] ? <mark className="rounded bg-ember/25 px-0.5 font-semibold text-sand-0">{c}</mark> : c}
                </span>
              ))}
            </span>
          ))}
        </span>
      </span>
    </span>
  );
}

function SpanChip({ token, children }: { token: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<ResearchSpan | null>(null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(false);
  const panel = useId();
  const chip = useRef<HTMLButtonElement>(null);
  const [sentence, setSentence] = useState("");
  const load = async () => {
    setFailed(false);
    setLoading(true);
    try {
      setData(await api.researchSpan(token));
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  };
  const toggle = () => {
    const next = !open;
    if (next) setSentence(chip.current?.closest("p, li, td, blockquote")?.textContent ?? "");
    setOpen(next);
    if (shouldLoadSpan(next, data !== null, loading)) void load();
  };
  let body: ReactNode;
  if (failed)
    body = (
      <>
        Couldn&apos;t read the cited passage.{" "}
        <button type="button" onClick={() => void load()} className="underline hover:text-ember">
          Try again
        </button>
      </>
    );
  else if (!data) body = "Reading the cited passage…";
  else if (!data.ok) body = `Not checked: ${data.note ?? "the span could not be read"}.`;
  else if (data.kind === "table" && data.rows?.length) body = <CitedTable data={data} sentence={sentence} />;
  else if (data.kind === "table")
    body = `Table ${data.locator ?? ""}, rows 0 to ${data.row_count ?? "?"}${data.url ? `, on ${hostOf(data.url)}` : ""}.`;
  else
    body = (
      <>
        <span className="block text-caption text-sand-2">{data.title || hostOf(data.url ?? "")}</span>
        <span className="block whitespace-pre-wrap text-caption text-sand-2">{data.before}</span>
        <mark className="rounded bg-ember/25 px-0.5 text-sand-0">{data.text}</mark>
        <span className="block whitespace-pre-wrap text-caption text-sand-2">{data.after}</span>
      </>
    );
  // The state of the passage is announced: the live region is always in place, so each change of its text is heard.
  const said = !open ? "" : failed ? "Couldn't read the cited passage." : loading || !data ? "Reading the cited passage." : "Cited passage shown.";
  return (
    <span className="inline">
      <span role="status" className="sr-only">
        {said}
      </span>
      <button
        ref={chip}
        type="button"
        onClick={toggle}
        aria-expanded={open}
        aria-controls={panel}
        className="rounded border border-sand-2/40 px-1 text-caption text-ember-strong hover:border-ember"
      >
        {children}
      </button>
      {open && (
        <span id={panel} role="region" aria-label="Cited passage" className="my-2 block rounded-md border border-sand-2/40 bg-sand-0/5 p-3 text-sand-1">
          {body}
        </span>
      )}
    </span>
  );
}

// A picture named in the model's output does not load by itself: a web address waits behind a "Load image" button, so
// the page the model named is not requested until the person asks. This console's own pictures and data: pictures load.
function MarkdownImage({ src, alt }: { src?: string; alt?: string }) {
  const [loadRequested, setLoadRequested] = useState(false);
  const source = imageSource(src ?? "");
  if (source.kind === "local" || source.kind === "data") {
    // ui-lint: ignore img-missing-dimensions a local picture's size is unknown until it loads; max-w-full keeps it in the column
    return <img src={source.src} alt={alt ?? ""} loading="lazy" className="max-w-full rounded-md" />;
  }
  if (source.kind === "remote") {
    if (loadRequested) {
      // ui-lint: ignore img-missing-dimensions a remote picture's size is unknown until it loads; max-w-full keeps it in the column
      return <img src={source.src} alt={alt ?? ""} loading="lazy" referrerPolicy="no-referrer" className="max-w-full rounded-md" />;
    }
    return (
      <span className="grid max-w-full gap-1.5 rounded-md border border-sand-2/30 bg-night-1 p-3 text-caption text-sand-1">
        <span className="[overflow-wrap:anywhere]">
          Picture from <span className="text-sand-0">{source.host}</span>
          {alt ? <>: {alt}</> : null}. Not loaded yet.
        </span>
        <span className="font-mono text-sand-2 [overflow-wrap:anywhere]">{source.src}</span>
        <button
          type="button"
          onClick={() => setLoadRequested(true)}
          className="inline-flex min-h-10 w-fit items-center rounded-md border border-sand-2/40 px-3 text-sand-0 hover:border-ember"
        >
          Load image
        </button>
      </span>
    );
  }
  return <span className="text-sand-1">{alt ? alt : "Picture not shown"}</span>;
}

const components: Components = {
  img: MarkdownImage,
  a({ href, children }) {
    const span = spanFromHref(href ?? "");
    if (span) return <SpanChip token={span}>{children}</SpanChip>;
    const url = href ?? "";
    if (!SAFE_URL.test(url)) return <span>{children}</span>;
    const external = /^https?:/i.test(url);
    if (external && CITATION_TEXT.test(textOf(children).trim())) return <Citation url={url}>{children}</Citation>;
    return (
      <a
        href={url}
        {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
        className="text-ember-strong underline decoration-ember/50 underline-offset-2 hover:decoration-ember-strong"
      >
        {children}
      </a>
    );
  },
  pre({ children }) {
    const child = (Array.isArray(children) ? children[0] : children) as ReactElement<{ className?: string; children?: ReactNode }> | undefined;
    const props = child && isValidElement(child) ? child.props : undefined;
    const code = textOf(props?.children).replace(/\n$/, "");
    const lang = /language-([\w+-]+)/.exec(props?.className ?? "")?.[1] ?? "";
    if (lang === "mermaid") return <Diagram code={code} />;
    return <CodeBlock code={code} lang={lang} />;
  },
  code({ children, className }) {
    return <code className={`rounded bg-night-2 px-1.5 py-0.5 text-[0.95em] text-sand-0 ${className ?? ""}`}>{children}</code>;
  },
  h1: ({ children }) => <h2 className="mt-2 mb-0 text-xl font-bold text-sand-0">{children}</h2>,
  h2: ({ children, className }) =>
    className?.includes("sr-only") ? (
      <h3 className="sr-only">{children}</h3>
    ) : (
      <h3 className="mt-2 mb-0 text-lg font-bold text-sand-0">{children}</h3>
    ),
  h3: ({ children }) => <h4 className="mt-1 mb-0 text-base font-bold text-sand-0">{children}</h4>,
  h4: ({ children }) => <h5 className="mt-1 mb-0 text-base font-bold text-sand-1">{children}</h5>,
  p: ({ children }) => <p className={`m-0 ${TEXT}`}>{children}</p>,
  strong: ({ children }) => <strong className="font-bold text-sand-0">{children}</strong>,
  em: ({ children }) => <em className="italic">{children}</em>,
  del: ({ children }) => <del className="text-sand-2">{children}</del>,
  ul: ({ children, className }) => (
    <ul className={`m-0 grid list-disc gap-1.5 pl-6 marker:text-sand-2 ${className?.includes("contains-task-list") ? "list-none pl-1" : ""}`}>{children}</ul>
  ),
  ol: ({ children }) => <ol className="m-0 grid list-decimal gap-1.5 pl-6 marker:text-sand-2">{children}</ol>,
  li: ({ children }) => <li className={`${TEXT} [&>ol]:mt-1.5 [&>p]:inline [&>ul]:mt-1.5`}>{children}</li>,
  blockquote: ({ children }) => (
    <blockquote className="m-0 grid gap-2 border-l-2 border-ember/60 pl-4 text-sand-1">{children}</blockquote>
  ),
  hr: () => <hr className="my-1 border-0 border-t border-sand-2/25" />,
  input: (props: ComponentPropsWithoutRef<"input">) => <input {...props} disabled className="mr-2 accent-[var(--color-ember)]" />,
  table: ({ children }) => <Table>{children}</Table>,
  thead: ({ children }) => <thead className="bg-night-1 text-sand-0">{children}</thead>,
  tr: ({ children }) => <tr className="border-t border-sand-2/15 first:border-t-0">{children}</tr>,
  th: ({ children, style }) => (
    <th scope="col" style={style} className="px-3 py-2 font-bold">
      {children}
    </th>
  ),
  td: ({ children, style }) => (
    <td style={style} className="px-3 py-2 align-top tabular-nums">
      {children}
    </td>
  ),
  section({ children, className }) {
    if (className?.includes("footnotes"))
      return <section className="mt-1 grid gap-1 border-t border-sand-2/25 pt-3 text-caption text-sand-1">{children}</section>;
    return <section>{children}</section>;
  },
  sup: ({ children }) => <sup className="text-[0.75em] leading-none">{children}</sup>,
};

export function Markdown({ text, className = "" }: { text: string; className?: string }) {
  const source = useMemo(() => linkSpans(escapeCurrency(repairFlat(text))), [text]);
  const sources = useMemo(() => sourceTitles(source), [source]);
  return (
    <SourcesContext.Provider value={sources}>
    <div className={`grid gap-3.5 text-sand-0 [&_.katex-display]:overflow-x-auto [&_.katex-display]:py-1 ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeSanitize, sanitizeSchema], rehypeKatex]}
        components={components}
      >
        {source}
      </ReactMarkdown>
    </div>
    </SourcesContext.Provider>
  );
}
