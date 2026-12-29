import { useCallback, useEffect, useId, useRef, useState, type RefObject } from "react";
import { NO_FORECAST_TEXT, panelChartInput, type PanelSeries } from "../lib/panelSeries";
import { Check, ClipboardCopy, Download, File, FileImage, FileSpreadsheet, FileText } from "lucide-react";
import { artifactUrl, type ArtifactFile, type ArtifactRun } from "../lib/api";
import { clipNote, fileVersions, HTML_PREVIEW_LIMIT, previewKind, TEXT_PREVIEW_LIMIT, type PreviewKind } from "../lib/artifactPreview";
import { focusReturnTarget } from "../lib/modalFocus";
import { INERT_LINKS_NOTE, previewDocument } from "../lib/previewLinks";
import { bandLabel, bandSource, capitalise, chartAltText, chartLayout, forecastReading, historyNote, provenanceCaption, textWidth } from "../lib/forecastChart";
import { CSV_HEADINGS, RANGE_NAME, forecastCsv, forecastRows } from "../lib/forecastTable";
import { formatNumber, shortHash } from "../lib/format";
import { formatBytes } from "../lib/utils";
import { Markdown } from "./Markdown";
import { Card, IconButton } from "./ui";

// The width of an element in px, kept current as it resizes. Zero until it is first measured.
function useMeasuredWidth(ref: RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

type Fc = NonNullable<ArtifactRun["forecast"]>;

// The shaded band: the sand tone at 60 per cent over the card. It reaches 3 to 1 against the card in both themes (checked by
// tests/forecast-table.test.ts). The ember forecast line keeps a dark halo beneath it so it stays visible on the band.
const bandFill = "fill-sand-1/60";

// A panel run's series, one interactive chart at a time: a picker names each entity, and the chart is the same one a single
// forecast gets (its table and CSV included).
function PanelChartPicker({ series }: { series: PanelSeries[] }) {
  const [picked, setPicked] = useState(0);
  const pickId = useId();
  const index = Math.min(picked, series.length - 1);
  const input = panelChartInput(series[index]);
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={pickId} className="text-caption text-sand-1">Series in this panel</label>
        <select id={pickId} value={index} onChange={(e) => setPicked(Number(e.target.value))}
          className="max-w-64 rounded-md border border-sand-2/30 bg-night-1 px-2 py-1 text-caption text-sand-0">
          {series.map((s, i) => (
            <option key={`${i}:${s.name}`} value={i}>{s.name || `Series ${i + 1}`}</option>
          ))}
        </select>
      </div>
      {input ? <ForecastChart history={input.history} fc={input.fc} /> : <p className="text-caption text-sand-2">{NO_FORECAST_TEXT}</p>}
    </div>
  );
}

// The forecast, drawn from the numbers in the run: the series so far in sand, the forecast in ember, and the shaded band
// between the 10th and 90th percentile of the model's outcomes. It is drawn at the width it has on screen, so its labels
// keep their size on a phone. The figcaption says in words what the band is and where it came from, so the drawing itself
// is hidden from screen readers.
export function ForecastChart({ history, fc }: { history: number[]; fc: Fc }) {
  const box = useRef<HTMLDivElement>(null);
  const width = useMeasuredWidth(box);
  // The figures as a table beside the chart, and as CSV. The chart itself is hidden from screen readers, so this is the same data.
  const [showTable, setShowTable] = useState(false);
  const [copy, setCopy] = useState<"idle" | "done" | "failed">("idle");
  const tableId = useId();
  const point = fc.point ?? [];
  const lo10 = fc.q10 ?? [];
  const hi90 = fc.q90 ?? [];
  const n = Math.min(point.length, lo10.length, hi90.length);
  if (n < 1) return null;
  const hist = history.slice(-Math.max(n * 3, 24));
  const total = hist.length + n;
  const all = [...hist, ...point.slice(0, n), ...lo10.slice(0, n), ...hi90.slice(0, n)];
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const span = hi - lo || 1;
  const ticks = [lo, lo + span / 3, lo + (2 * span) / 3, hi];
  const { W, H, fontSize, padL, padR, padT, padB } = chartLayout(width, ticks.map(formatNumber));
  const x = (i: number) => padL + (i / Math.max(total - 1, 1)) * (W - padL - padR);
  const y = (v: number) => padT + (1 - (v - lo) / span) * (H - padT - padB);
  const path = (vals: number[], offset: number) =>
    vals.map((v, i) => `${i === 0 ? "M" : "L"}${x(offset + i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const off = hist.length;
  const bridge = hist.length > 0 ? [hist[hist.length - 1]] : [];
  const band =
    `M${x(off).toFixed(1)},${y(hi90[0]).toFixed(1)} ` +
    hi90.slice(0, n).map((v, i) => `L${x(off + i).toFixed(1)},${y(v).toFixed(1)}`).join(" ") +
    " " +
    lo10.slice(0, n).map((_, i) => { const j = n - 1 - i; return `L${x(off + j).toFixed(1)},${y(lo10[j]).toFixed(1)}`; }).join(" ") +
    " Z";
  // The "Forecast starts" label sits to the left of its line when there is no room to its right.
  const startLabel = hist.length ? "Forecast starts" : "Forecast";
  const flip = hist.length > 0 && x(off) + textWidth(startLabel, fontSize) + 12 > W - padR;
  const reading = forecastReading(point, lo10, hi90, fc.config, formatNumber);
  const source = bandSource(fc.config);
  const thinHistory = historyNote(fc);
  const seriesSource = provenanceCaption(fc.provenance_label);
  const bandName = capitalise(bandLabel(fc.config));
  const plotMid = (padT + H - padB) / 2;
  const rows = forecastRows(point, lo10, hi90, fc.periods ?? null);
  const copyCsv = () => {
    if (!navigator.clipboard) return setCopy("failed");
    navigator.clipboard.writeText(forecastCsv(rows)).then(
      () => setCopy("done"),
      () => setCopy("failed"),
    );
  };

  return (
    <figure className="grid gap-3">
      <div ref={box} className="w-full">
        <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true" className="block h-auto w-full" style={{ fontFamily: "inherit" }}>
          {ticks.map((t, i) => (
            <g key={i}>
              <line x1={padL} x2={W - padR} y1={y(t)} y2={y(t)} className="stroke-night-3" strokeWidth="1" />
              <text x={padL - 8} y={y(t) + fontSize / 3} textAnchor="end" fontSize={fontSize} className="fill-sand-1">
                {formatNumber(t)}
              </text>
            </g>
          ))}
          <text x={14} y={plotMid} transform={`rotate(-90 14 ${plotMid})`} textAnchor="middle" fontSize={fontSize} className="fill-sand-2">
            Value
          </text>
          <text x={(padL + W - padR) / 2} y={H - 6} textAnchor="middle" fontSize={fontSize} className="fill-sand-2">
            Period
          </text>
          {hist.length > 0 && <line x1={x(off)} x2={x(off)} y1={padT} y2={H - padB} className="stroke-sand-2" strokeDasharray="3 4" />}
          <path d={band} className={bandFill} />
          {hist.length > 1 && <path d={path(hist, 0)} className="fill-none stroke-sand-1" strokeWidth="1.75" strokeLinejoin="round" />}
          <path d={path([...bridge, ...point.slice(0, n)], bridge.length ? off - 1 : off)} className="fill-none stroke-night-0" strokeWidth="5" strokeLinejoin="round" aria-hidden="true" />
          <path d={path([...bridge, ...point.slice(0, n)], bridge.length ? off - 1 : off)} className="fill-none stroke-ember" strokeWidth="2.5" strokeLinejoin="round" />
          <text
            x={flip ? x(off) - 6 : x(off) + (hist.length ? 6 : 0)}
            y={H - 24}
            textAnchor={flip ? "end" : "start"}
            fontSize={fontSize}
            className="fill-sand-1"
          >
            {startLabel}
          </text>
        </svg>
      </div>
      <figcaption className="grid gap-2 text-caption text-sand-1">
        <span className="flex flex-wrap gap-x-5 gap-y-1">
          {hist.length > 0 && (
            <span><span aria-hidden="true" className="mr-1.5 inline-block h-0.5 w-5 bg-sand-1 align-middle" />{seriesSource}</span>
          )}
          <span><span aria-hidden="true" className="mr-1.5 inline-block h-0.5 w-5 bg-ember align-middle" />Forecast</span>
          <span><span aria-hidden="true" className="mr-1.5 inline-block h-2.5 w-5 bg-sand-1/60 align-middle" />{bandName} (10th to 90th percentile)</span>
        </span>
        <span className="text-sand-0">{reading}</span>
        <span className="text-sand-2">Band source: {source}.</span>
        {thinHistory ? <span className="text-sand-2">{thinHistory}</span> : null}
      </figcaption>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <button
          type="button"
          aria-expanded={showTable}
          aria-controls={tableId}
          onClick={() => setShowTable((v) => !v)}
          className="inline-flex min-h-10 items-center rounded-md border border-sand-2/40 px-3 text-sm text-sand-0 hover:border-ember focus-visible:outline-2 focus-visible:outline-ember"
        >
          {showTable ? "Hide the table" : "Show figures as a table"}
        </button>
        {showTable && (
          <>
            <IconButton
              label={copy === "done" ? "Copied as CSV" : copy === "failed" ? "Couldn't copy. Try again." : "Copy as CSV"}
              tone={copy === "failed" ? "danger" : "neutral"}
              onClick={copyCsv}
              icon={copy === "done" ? <Check aria-hidden="true" className="size-5 text-ok" /> : <ClipboardCopy aria-hidden="true" className="size-5" />}
            />
            <span role="status" className="sr-only">
              {copy === "done" ? "Copied as CSV" : copy === "failed" ? "Couldn't copy. Try again." : ""}
            </span>
          </>
        )}
      </div>
      {showTable && (
        <div id={tableId} className="overflow-x-auto">
          <table className="w-full border-collapse text-caption text-sand-0 tabular-nums">
            <caption className="pb-2 text-left text-caption text-sand-1">
              Forecast by period, with the {bandName.toLowerCase()} ({RANGE_NAME}).
            </caption>
            <thead>
              <tr className="border-b border-sand-2/30 text-left text-sand-2">
                <th scope="col" className="py-1.5 pr-3 font-semibold">{CSV_HEADINGS[0]}</th>
                <th scope="col" className="py-1.5 px-3 text-right font-semibold">{CSV_HEADINGS[1]}</th>
                <th scope="col" className="py-1.5 px-3 text-right font-semibold">Low</th>
                <th scope="col" className="py-1.5 pl-3 text-right font-semibold">High</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} className="border-b border-sand-2/15">
                  <th scope="row" className="py-1.5 pr-3 text-left font-normal [overflow-wrap:anywhere]">{r.period}</th>
                  <td className="py-1.5 px-3 text-right">{formatNumber(r.forecast)}</td>
                  <td className="py-1.5 px-3 text-right">{formatNumber(r.low)}</td>
                  <td className="py-1.5 pl-3 text-right">{formatNumber(r.high)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <span role="status" className="sr-only">
        {showTable && copy === "done" ? "Copied as CSV" : showTable && copy === "failed" ? "Couldn't copy the table" : ""}
      </span>
    </figure>
  );
}

const KIND: Record<string, { label: string; Icon: typeof File }> = {
  png: { label: "Chart", Icon: FileImage },
  svg: { label: "Chart (vector)", Icon: FileImage },
  jpg: { label: "Image", Icon: FileImage },
  jpeg: { label: "Image", Icon: FileImage },
  gif: { label: "Image", Icon: FileImage },
  webp: { label: "Image", Icon: FileImage },
  xlsx: { label: "Workbook", Icon: FileSpreadsheet },
  csv: { label: "Data", Icon: FileSpreadsheet },
  docx: { label: "Report", Icon: FileText },
  pdf: { label: "PDF report", Icon: FileText },
};

// An HTML file's preview. The content policy is inside the framed page (lib/previewLinks.ts), so nothing remote loads until the
// person presses the button; pressing it changes the policy, and the frame reloads with pictures and fonts from https sites.
function HtmlPreview({ name, text, note }: { name: string; text: string; note: string | null }) {
  const [remote, setRemote] = useState(false);
  return (
    <div className="grid gap-2">
      {note && <p className="text-caption text-sand-2">{note}</p>}
      <p className="text-caption text-sand-2">{INERT_LINKS_NOTE}</p>
      {!remote ? (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-sand-2/25 bg-night-0/40 p-3">
          <p className="min-w-0 flex-1 text-caption text-sand-1">
            Pictures, styles and fonts from other sites are not loaded. They are held back until you load them.
          </p>
          <button
            type="button"
            onClick={() => setRemote(true)}
            className="inline-flex min-h-10 items-center rounded-md border border-sand-2/40 px-3 text-sm text-sand-0 hover:border-ember"
          >
            Load pictures and fonts
          </button>
        </div>
      ) : (
        <p className="text-caption text-sand-1">Pictures, styles and fonts from other sites are loaded for this preview.</p>
      )}
      <iframe
        title={`Preview of ${name}`}
        srcDoc={previewDocument(text, { remote })}
        sandbox=""
        className="h-96 w-full rounded-lg border border-sand-2/25 bg-white"
      />
    </div>
  );
}

// A preview of a Markdown or text file, fetched when it is opened. The text is shown as text; Markdown goes through the
// console's sanitising renderer, so nothing in the file runs.
function FilePreview({ runId, file, type }: { runId: string; file: ArtifactFile; type: Exclude<PreviewKind, "none"> }) {
  const [state, setState] = useState<{ status: "loading" } | { status: "ready"; text: string } | { status: "error" }>({
    status: "loading",
  });
  const limit = type === "html" ? HTML_PREVIEW_LIMIT : TEXT_PREVIEW_LIMIT;
  useEffect(() => {
    let live = true;
    setState({ status: "loading" });
    fetch(artifactUrl(runId, file.path), { cache: "no-store" })
      .then((res) => {
        if (!res.ok) throw new Error(`status ${res.status}`);
        return res.blob();
      })
      .then((blob) => blob.slice(0, limit).text())
      .then((text) => {
        if (live) setState({ status: "ready", text });
      })
      .catch(() => {
        if (live) setState({ status: "error" });
      });
    return () => {
      live = false;
    };
  }, [runId, file.path, limit]);
  const note = clipNote(file.bytes, limit);
  if (state.status === "loading") return <p className="text-sm text-sand-2">Loading preview…</p>;
  if (state.status === "error") {
    return <p className="text-sm text-sand-2">Could not load the preview. Download the file instead.</p>;
  }
  if (type === "html") {
    // The page is given as its text, in a frame with an empty sandbox: no scripts run, and it has no access to the console or
    // the person's session. Its links are switched off, so a click cannot load another page inside the frame. Pictures, styles
    // and fonts from other sites wait for the person to press the button, as the console's own pictures do (Markdown.tsx).
    return <HtmlPreview name={file.path.replace(/^out\//, "")} text={state.text} note={note} />;
  }
  return (
    <div className="grid gap-2">
      {note && <p className="text-caption text-sand-2">{note}</p>}
      <div className="max-h-[32rem] overflow-auto rounded-lg border border-sand-2/25 bg-night-0/40 p-3">
        {type === "markdown" ? (
          <Markdown text={state.text} />
        ) : (
          <pre className="whitespace-pre-wrap break-words font-mono text-meta text-sand-0">{state.text}</pre>
        )}
      </div>
    </div>
  );
}

function FileRow({ runId, file, onPreview }: { runId: string; file: ArtifactFile; onPreview: (run: string, f: ArtifactFile) => void }) {
  const name = file.path.replace(/^out\//, "");
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  const kind = KIND[ext] ?? { label: "File", Icon: File };
  const previewType = previewKind(file.path);
  return (
    <li>
      <a
        href={artifactUrl(runId, file.path)}
        download={name.split("/").pop()}
        title={`Download ${name}`}
        className="group flex min-h-14 items-center gap-3 rounded-lg border border-sand-2/25 bg-night-0/40 px-3 py-2 hover:border-sand-1 hover:bg-night-2"
      >
        <kind.Icon aria-hidden="true" className="size-6 shrink-0 text-sand-1" />
        <span className="grid min-w-0 flex-1">
          <span className="truncate text-base text-sand-0">{name}</span>
          <span className="text-caption text-sand-2 [overflow-wrap:anywhere]">
            {kind.label} · {ext.toUpperCase()} · {formatBytes(file.bytes)}
            {file.sha256 && (
              <>
                {" · "}
                <span className="font-mono text-meta" title={`sha256 ${file.sha256}`}>
                  sha256 {shortHash(file.sha256)}
                </span>
              </>
            )}
          </span>
        </span>
        <Download aria-label="Download" className="size-5 shrink-0 text-sand-1 group-hover:text-ember" />
      </a>
      {previewType !== "none" && (
        <button
          type="button"
          onClick={() => onPreview(runId, file)}
          aria-label={`Preview ${name}`}
          className="mt-2 justify-self-start text-sm text-sand-1 underline hover:text-ember"
        >
          Preview
        </button>
      )}
    </li>
  );
}

// The side panel that shows one file's preview. It sits over the right edge, closes with its button or Escape, and returns the
// reader to the row they opened it from. The page behind it stays where it was.
function FilePanel({
  runId,
  file,
  versions,
  onSelect,
  onClose,
}: {
  runId: string;
  file: ArtifactFile;
  versions: { runId: string; file: ArtifactFile }[];
  onSelect: (runId: string, file: ArtifactFile) => void;
  onClose: () => void;
}) {
  const name = file.path.replace(/^out\//, "");
  const type = previewKind(file.path);
  const [tab, setTab] = useState<"preview" | "code">("preview");
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  if (type === "none") return null;
  return (
    <aside
      role="dialog"
      aria-modal="false"
      aria-label={`Preview of ${name}`}
      className="fixed inset-y-0 right-0 z-40 grid w-full max-w-xl content-start gap-4 overflow-y-auto border-l border-sand-2/25 bg-night-1 p-5 shadow-2xl"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 className="min-w-0 truncate text-lg font-bold text-sand-0">{name}</h2>
        <div className="flex shrink-0 items-center gap-3">
          <a
            href={artifactUrl(runId, file.path)}
            download={name.split("/").pop()}
            className="text-sm text-sand-1 underline hover:text-ember"
          >
            Download
          </a>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            className="rounded-md border border-sand-2/30 px-2.5 py-1 text-sm text-sand-1 hover:text-sand-0"
          >
            Close
          </button>
        </div>
      </div>
      {versions.length > 1 && (
        <label className="flex items-center gap-2 text-sm text-sand-1">
          Version
          <select
            value={versions.findIndex((v) => v.runId === runId)}
            onChange={(e) => {
              const v = versions[Number(e.target.value)];
              onSelect(v.runId, v.file);
            }}
            className="min-w-0 max-w-56 rounded-md border border-sand-2/30 bg-night-0 px-2 py-1 text-sand-0"
          >
            {versions.map((v, i) => (
              <option key={v.runId} value={i}>
                {`Version ${i + 1} · run ${v.runId.slice(0, 8)}`}
              </option>
            ))}
          </select>
        </label>
      )}
      <div role="tablist" aria-label="View" className="flex gap-2">
        {(["preview", "code"] as const).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={`rounded-md border px-2.5 py-1 text-sm capitalize ${
              tab === t ? "border-sand-0/60 text-sand-0" : "border-sand-2/30 text-sand-1 hover:text-sand-0"
            }`}
          >
            {t === "preview" ? "Preview" : "Code"}
          </button>
        ))}
      </div>
      {tab === "preview" ? (
        <FilePreview runId={runId} file={file} type={type} />
      ) : (
        <CodeView runId={runId} file={file} type={type} />
      )}
    </aside>
  );
}

// The file's source text, with a copy button. The same byte limits as the preview apply.
function CodeView({ runId, file, type }: { runId: string; file: ArtifactFile; type: Exclude<PreviewKind, "none"> }) {
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [copied, setCopied] = useState<"idle" | "done" | "failed">("idle");
  const [copyError, setCopyError] = useState("");
  const limit = type === "html" ? HTML_PREVIEW_LIMIT : TEXT_PREVIEW_LIMIT;
  useEffect(() => {
    let live = true;
    setText(null);
    setFailed(false);
    fetch(artifactUrl(runId, file.path), { cache: "no-store" })
      .then((res) => {
        if (!res.ok) throw new Error(`status ${res.status}`);
        return res.blob();
      })
      .then((blob) => blob.slice(0, limit).text())
      .then((t) => {
        if (live) setText(t);
      })
      .catch(() => {
        if (live) setFailed(true);
      });
    return () => {
      live = false;
    };
  }, [runId, file.path, limit]);
  if (failed) return <p className="text-sm text-sand-2">Could not load the source. Download the file instead.</p>;
  if (text === null) return <p className="text-sm text-sand-2">Loading source…</p>;
  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between gap-3">
        <span className="text-caption text-sand-2">{clipNote(file.bytes, limit) ?? "Source"}</span>
        <button
          type="button"
          onClick={() => {
            if (!navigator.clipboard) {
              setCopyError("The clipboard is not available in this browser.");
              setCopied("failed");
              return;
            }
            navigator.clipboard.writeText(text).then(
              () => setCopied("done"),
              (err: unknown) => {
                setCopyError(err instanceof Error ? `${err.name}: ${err.message}` : String(err));
                setCopied("failed");
              },
            );
          }}
          className="rounded-md border border-sand-2/30 px-2.5 py-1 text-sm text-sand-1 hover:text-sand-0"
          title={copied === "failed" ? copyError : undefined}
        >
          {copied === "done" ? "Copied" : copied === "failed" ? "Copy failed" : "Copy source"}
        </button>
        <span role="status" className="sr-only">
          {copied === "done" ? "Copied" : copied === "failed" ? "Copy failed" : ""}
        </span>
      </div>
      <pre className="max-h-[32rem] overflow-auto whitespace-pre rounded-lg border border-sand-2/25 bg-night-0/40 p-3 font-mono text-meta text-sand-0">
        {text}
      </pre>
    </div>
  );
}

const IMAGE_EXT = new Set(["png", "jpg", "jpeg", "gif", "webp", "svg"]);

export function isImagePath(path: string): boolean {
  const dot = path.lastIndexOf(".");
  if (dot <= 0 || dot === path.length - 1) return false;
  return IMAGE_EXT.has(path.slice(dot + 1).toLowerCase());
}

// One picture per chart. A chart saved as both .png and .svg (same folder, same name) is one image: the PNG is shown and the
// vector file stays in the file list to download. Different names are different charts and all show.
const IMAGE_RANK: Record<string, number> = { png: 0, webp: 1, jpg: 2, jpeg: 2, gif: 3, svg: 4 };
const imageStem = (path: string) => path.replace(/\.[^./]+$/, "").toLowerCase();
const imageRank = (path: string) => IMAGE_RANK[path.slice(path.lastIndexOf(".") + 1).toLowerCase()] ?? 9;

export function imagesToShow(files: ArtifactFile[]): ArtifactFile[] {
  const best = new Map<string, ArtifactFile>();
  for (const f of files) {
    if (!isImagePath(f.path)) continue;
    const key = imageStem(f.path);
    const have = best.get(key);
    if (!have || imageRank(f.path) < imageRank(have.path)) best.set(key, f);
  }
  return files.filter((f) => best.get(imageStem(f.path)) === f);
}

// An image is shown on a white page. A click opens the full-size file.
// Copies a picture to the clipboard as PNG. The picture is drawn to a canvas first, so any format the browser can show
// (PNG, JPEG, WebP, GIF's first frame, SVG) goes out as PNG, which the clipboard accepts.
async function copyImage(src: string): Promise<void> {
  const img = new Image();
  img.src = src;
  await img.decode();
  const canvas = document.createElement("canvas");
  canvas.width = img.naturalWidth;
  canvas.height = img.naturalHeight;
  canvas.getContext("2d")?.drawImage(img, 0, 0);
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
  if (!blob) throw new Error("no image");
  await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
}

// `alt` says what the picture shows. Without it, the picture is labelled by its name.
export function ImagePreview({ src, name, alt }: { src: string; name: string; alt?: string }) {
  const [copied, setCopied] = useState<"idle" | "done" | "failed">("idle");
  const [copyError, setCopyError] = useState("");
  const canCopy = typeof ClipboardItem !== "undefined" && typeof navigator.clipboard?.write === "function";
  return (
    <figure className="m-0 grid gap-2">
      <a href={src} target="_blank" rel="noopener noreferrer" title={`Open ${name}`} className="block overflow-hidden rounded-xl border border-sand-2/50 bg-white shadow-[var(--shadow-composer)]">
        {/* ui-lint: ignore img-missing-dimensions the size comes from the saved file and is not known before it loads; width is fixed by the figure */}
        <img src={src} alt={alt ?? `Image ${name}`} loading="lazy" className="block h-auto w-full" />
      </a>
      <div className="flex items-center justify-between gap-3">
        <figcaption className="text-caption text-sand-2">{name}</figcaption>
        {canCopy && (
          <button
            type="button"
            onClick={() => {
              copyImage(src).then(
                () => setCopied("done"),
                (err: unknown) => {
                  setCopyError(err instanceof Error ? `${err.name}: ${err.message}` : String(err));
                  setCopied("failed");
                },
              );
            }}
            className="shrink-0 text-caption text-sand-1 underline hover:text-ember"
            title={copied === "failed" ? copyError : undefined}
          >
            {copied === "done" ? "Copied image" : copied === "failed" ? "Copy failed" : "Copy image"}
          </button>
        )}
        <span role="status" className="sr-only">
          {copied === "done" ? "Copied image" : copied === "failed" ? "Copy failed" : ""}
        </span>
      </div>
    </figure>
  );
}

// A chart picture is described from the run's forecast numbers when the run has one picture to match them. Otherwise its
// alt text names the chart.
function ChartFigure({ runId, file, forecast }: { runId: string; file: ArtifactFile; forecast: Fc | null }) {
  const name = file.path.replace(/^out\//, "");
  return <ImagePreview src={artifactUrl(runId, file.path)} name={name} alt={chartAltText(name, forecast, formatNumber)} />;
}

export function Results({ runs }: { runs: ArtifactRun[] }) {
  const [panel, setPanel] = useState<{ runId: string; file: ArtifactFile } | null>(null);
  // The control that opened the preview gets focus back when the preview closes.
  const opener = useRef<HTMLElement | null>(null);
  const openPanel = (runId: string, file: ArtifactFile) => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPanel({ runId, file });
  };
  const closePanel = useCallback(() => {
    setPanel(null);
    focusReturnTarget(opener.current)?.focus();
  }, []);
  if (runs.length === 0) return null;
  return (
    <div className="grid gap-4">
      {panel && (
        <FilePanel
          key={`${panel.runId}:${panel.file.path}`}
          runId={panel.runId}
          file={panel.file}
          versions={fileVersions(runs, panel.file.path)}
          onSelect={(runId, file) => setPanel({ runId, file })}
          onClose={closePanel}
        />
      )}
      {runs.map((run) => {
        const pictures = imagesToShow(run.files);
        return (
          <Card key={run.run_id} className="grid gap-5 p-4 sm:p-5">
            {run.forecast?.point && run.forecast.q10 && run.forecast.q90 && (
              <ForecastChart history={run.history ?? []} fc={run.forecast} />
            )}
            {run.panel_series && run.panel_series.length > 0 && <PanelChartPicker series={run.panel_series} />}
            {pictures.map((f) => (
              <ChartFigure key={f.path} runId={run.run_id} file={f} forecast={pictures.length === 1 ? run.forecast : null} />
            ))}
            <div className="grid gap-2">
              <h3 className="text-lg font-bold text-sand-0">Files</h3>
              <ul className="grid gap-2 grid-cols-[repeat(auto-fill,minmax(min(17rem,100%),1fr))]">
                {run.files.map((f) => (
                  <FileRow key={f.path} runId={run.run_id} file={f} onPreview={openPanel} />
                ))}
              </ul>
            </div>
          </Card>
        );
      })}
    </div>
  );
}
