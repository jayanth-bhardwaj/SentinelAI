import { useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowUpRight,
  BookOpen,
  BrainCircuit,
  Check,
  ChevronDown,
  ChevronRight,
  Send,
  Sparkles,
  Undo2,
} from "lucide-react";
import type { Project } from "./guides";
import { type Metric, units, type Reading } from "./inspect";
import { api, stamp } from "./data";
import { providerName } from "./Connectors";
import { ModelHistory, type Learning } from "./ModelHistory";
import "./intelligence.css";

type Verdict = "expected" | "confirmed" | "unreviewed";
type Finding = {
  reading: number;
  at: number;
  origin: string;
  metric: Metric;
  value: number;
  median: number;
  scale: number;
  version: number | null;
  score: number | null;
  training: number;
  from: number;
  through: number;
  baseline_flagged: boolean;
  reason: "forest" | "baseline" | null;
  review?: Verdict;
};
type Series = {
  origin: string;
  metric: Metric;
  count: number;
  tested: number;
  flagged: number;
  latest: Finding | null;
};
type Analysis = {
  model: string;
  learning: Learning;
  minimum: number;
  readings: number;
  undated: number;
  series: Series[];
  findings: Finding[];
};
type Row = Reading & { id: number; origin: string };
export type Prompt = {
  question: string;
  metric?: Metric;
  reading?: number;
  incident?: number;
};
type Answer = {
  incident?: number;
  headline: string;
  facts: string[];
  next: string;
  limit: string;
  engine: string;
  sources: {
    reading: number;
    origin: string;
    at: number | null;
    detail: string;
  }[];
};
const origin = (name: string) =>
  providerName(name) + (name.endsWith("-log") ? " snapshot" : "");
const labels = (p: Project) => ({
  latency_ms: "Response time",
  cpu_pct: "CPU",
  memory_pct: "Memory",
  db_pct: "DB connections",
  disk_pct: "Disk usage",
  net_rx_bytes_s: "Network in",
  net_tx_bytes_s: "Network out",
  value: p.metric_name,
});
const format = (v: number, k: Metric) =>
  v.toLocaleString("en-US", { maximumSignificantDigits: 6 }) + units[k];
const keyOf = (s: Series | Finding) => s.origin + "-" + s.metric;

function Trend({
  rows,
  series,
  findings,
}: {
  rows: Row[];
  series: Series;
  findings: Finding[];
}) {
  const data = rows
    .filter(
      (r) =>
        r.origin === series.origin &&
        r[series.metric] != null &&
        r.timestamp != null,
    )
    .sort((a, b) => a.timestamp! - b.timestamp! || a.id - b.id);
  const values = data.map((r) => r[series.metric]!);
  const range = series.latest ? [...values, series.latest.median] : values;
  const low = Math.min(...range),
    high = Math.max(...range);
  const y = (v: number) =>
    high === low ? 40 : 70 - (60 * (v - low)) / (high - low);
  const x = (i: number) => 8 + (464 * i) / Math.max(1, data.length - 1);
  const flagged = new Set(
    findings.filter((f) => keyOf(f) === keyOf(series)).map((f) => f.reading),
  );
  return (
    <svg
      className="ml-plot"
      viewBox="0 0 480 80"
      role="img"
      aria-label="Measurements in chronological order with flagged points and the latest baseline"
    >
      {series.latest && (
        <path
          d={"M8 " + y(series.latest.median) + " H472"}
          stroke="#869bb6"
          strokeDasharray="5 5"
        />
      )}
      <polyline
        fill="none"
        stroke="#43e0bc"
        strokeWidth="2"
        points={values.map((v, i) => x(i) + "," + y(v)).join(" ")}
      />
      {data.map((r, i) =>
        flagged.has(r.id) || i === data.length - 1 ? (
          <circle
            key={r.id}
            cx={x(i)}
            cy={y(values[i])}
            r="4"
            stroke="#111924"
            fill={flagged.has(r.id) ? "#ffb565" : "#43e0bc"}
          >
            <title>
              {stamp(r.timestamp!)} · {format(values[i], series.metric)}
            </title>
          </circle>
        ) : null,
      )}
    </svg>
  );
}

export function Analytics({
  project,
  rows,
  canWrite,
  ask,
  inspect,
}: {
  project: Project;
  rows: Row[];
  canWrite: boolean;
  ask: (prompt: Prompt) => void;
  inspect: (id: number) => void;
}) {
  const [report, set] = useState<Analysis>(),
    [error, fail] = useState(""),
    [reload, refresh] = useState(0),
    [selected, select] = useState(""),
    [limit, more] = useState(10),
    [busy, wait] = useState(false);
  const endpoint = "projects/" + project.id + "/analytics";
  const latest = rows[0]?.id;
  useEffect(() => {
    let current = true;
    api<Analysis>(endpoint)
      .then((r) => {
        if (current) {
          set(r);
          fail("");
        }
      })
      .catch((e) => {
        if (current) fail(e.message);
      });
    return () => {
      current = false;
    };
  }, [endpoint, latest, reload]);
  useEffect(() => {
    const due = report?.learning?.due;
    if (!due && !report?.learning?.training) return;
    const timer = setTimeout(
      () => refresh((n) => n + 1),
      due
        ? Math.max(20000, Math.min(320000, due * 1000 - Date.now() + 17000))
        : 5000,
    );
    return () => clearTimeout(timer);
  }, [report]);
  async function review(f: Finding, verdict: Verdict) {
    wait(true);
    fail("");
    try {
      await api(endpoint + "/" + f.reading, { metric: f.metric, verdict });
      refresh((n) => n + 1);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  const filtered =
    report?.findings.filter((f) => !selected || keyOf(f) === selected) || [];
  const pending = report?.findings.filter(
    (f) => f.review === "unreviewed",
  ).length;
  return (
    <section className="intelligence">
      <div className="between">
        <h2 className="flex">
          <BrainCircuit size={19} /> ML Analytics
        </h2>
        <button
          className="link"
          onClick={() => ask({ question: "Which readings look unusual?" })}
        >
          <Sparkles size={15} />
          Ask Copilot
        </button>
      </div>
      {error && (
        <p role="alert">
          {error}{" "}
          <button className="link" onClick={() => refresh((n) => n + 1)}>
            Retry
          </button>
        </p>
      )}
      {!report && !error && (
        <p role="status">
          Comparing earlier readings with recent observations…
        </p>
      )}
      {report && (
        <>
          <p>
            {report.model} · {report.readings} recent readings ·{" "}
            {report.undated} undated readings excluded
          </p>
          <div className="realcards">
            {[
              [
                "Measurements scored",
                report.series.reduce((n, s) => n + s.tested, 0),
              ],
              ["Flagged measurements", report.findings.length],
              ["Awaiting review", pending],
            ].map(([name, n]) => (
              <div className="card" key={name}>
                <span>{name}</span>
                <strong>{n}</strong>
              </div>
            ))}
          </div>
          {!report.series.length ? (
            <article className="card pad empty">
              <Activity />
              <h2>Waiting for numeric history</h2>
              <p>
                Send dated latency, CPU, memory, disk, database connection
                usage, network or custom values. Each source needs{" "}
                {report.minimum} earlier measurements before the first
                comparison. Status codes and error levels use incident rules.
              </p>
            </article>
          ) : (
            <div className="series-grid">
              {report.series.map((s) => (
                <article className="card pad" key={keyOf(s)}>
                  <div className="between">
                    <h2>{labels(project)[s.metric]}</h2>
                    <small>{origin(s.origin)}</small>
                  </div>
                  <Trend series={s} rows={rows} findings={report.findings} />
                  {s.latest ? (
                    <>
                      <p>
                        Latest <b>{format(s.latest.value, s.metric)}</b> ·
                        Median <b>{format(s.latest.median, s.metric)}</b>
                      </p>
                      <small>
                        {s.latest.training} earlier samples · {s.flagged}{" "}
                        flagged of {s.tested} scored
                      </small>
                    </>
                  ) : (
                    <>
                      <p>Learning · {s.count} dated samples</p>
                      <small>
                        {s.count < report.minimum
                          ? report.minimum -
                            s.count +
                            " more needed for a baseline. "
                          : ""}
                        Scoring starts with a later timestamp.
                      </small>
                    </>
                  )}
                </article>
              ))}
            </div>
          )}
          <ModelHistory
            data={report.learning}
            project={project}
            canWrite={canWrite}
            refresh={() => refresh((n) => n + 1)}
          />
          <details className="model-notes">
            <summary>How to read the scores</summary>
            <p>
              The dashed line is the latest training median. Orange points mark
              changes. Saved models score later arrivals with later timestamps.
              Earlier history uses rolling windows of 24–128 prior samples in
              blocks of 64. Tied timestamps stay together.
            </p>
            <p>
              Higher Isolation Forest scores indicate more unusual values. A
              score of 0.60 or higher also needs a shift of at least three
              robust scale units. Shifts of six units trigger a baseline finding
              even on a flat series. Scores are uncalibrated and cannot
              establish an attack or outage.
            </p>
            <p>
              Review labels are saved against the reading. Marking a change
              expected removes it from Copilot’s default anomaly summary. Future
              training excludes confirmed anomalies. Expected values remain
              eligible. Incident rules are independent.
            </p>
          </details>
          <div className="between">
            <h2>Findings · {filtered.length}</h2>
            {report.series.length > 1 && (
              <select
                aria-label="Filter findings"
                value={selected}
                onChange={(e) => {
                  select(e.target.value);
                  more(10);
                }}
              >
                <option value="">All measurements</option>
                {report.series.map((s) => (
                  <option key={keyOf(s)} value={keyOf(s)}>
                    {origin(s.origin)} · {labels(project)[s.metric]}
                  </option>
                ))}
              </select>
            )}
          </div>
          {!filtered.length && (
            <p>No flagged measurements in this selection.</p>
          )}
          {filtered.slice(0, limit).map((f) => (
            <article className="card pad finding" key={f.reading + f.metric}>
              <div className="between">
                <h2>
                  {labels(project)[f.metric]} · {format(f.value, f.metric)}
                </h2>
                <span className={"review-" + f.review}>
                  {f.review === "expected"
                    ? "Expected"
                    : f.review === "confirmed"
                      ? "Confirmed"
                      : "Needs review"}
                </span>
              </div>
              <p>
                {origin(f.origin)} · {stamp(f.at)} ·{" "}
                {f.reason === "forest"
                  ? f.baseline_flagged
                    ? "Isolation Forest and baseline"
                    : "Isolation Forest only"
                  : "Baseline shift"}
              </p>
              <div className="ml-stats">
                <span>
                  Training median <b>{format(f.median, f.metric)}</b>
                </span>
                <span>
                  Forest score <b>{f.score?.toFixed(3) ?? "Flat baseline"}</b>
                </span>
                <span>
                  Scale distance{" "}
                  <b>
                    {(Math.abs(f.value - f.median) / f.scale).toLocaleString(
                      "en-US",
                      { maximumFractionDigits: 1 },
                    )}
                    ×
                  </b>
                </span>
              </div>
              <small>
                {f.version ? "Model #" + f.version + " · " : "Rolling · "}
                {f.training} earlier samples · {stamp(f.from)} –{" "}
                {stamp(f.through)}
              </small>
              <div className="ml-actions">
                <button className="link" onClick={() => inspect(f.reading)}>
                  Reading #{f.reading} <ArrowUpRight size={14} />
                </button>
                <button
                  className="link"
                  onClick={() =>
                    ask({
                      question:
                        "Explain this " + labels(project)[f.metric] + " change",
                      reading: f.reading,
                      metric: f.metric,
                    })
                  }
                >
                  <Sparkles size={14} />
                  Investigate
                </button>
                {canWrite &&
                  (f.review === "unreviewed" ? (
                    <>
                      <button
                        className="outline"
                        disabled={busy}
                        onClick={() => review(f, "confirmed")}
                      >
                        <Check size={14} />
                        Confirm anomaly
                      </button>
                      <button
                        className="outline"
                        disabled={busy}
                        onClick={() => review(f, "expected")}
                      >
                        Mark expected
                      </button>
                    </>
                  ) : (
                    <button
                      className="outline"
                      disabled={busy}
                      onClick={() => review(f, "unreviewed")}
                    >
                      <Undo2 size={14} />
                      Undo review
                    </button>
                  ))}
              </div>
            </article>
          ))}
          {filtered.length > limit && (
            <button className="link" onClick={() => more((n) => n + 10)}>
              More findings
              <ChevronDown size={15} />
            </button>
          )}
        </>
      )}
    </section>
  );
}

export function Copilot({
  project,
  initial,
  inspect,
  incident,
}: {
  project: Project;
  initial?: Prompt;
  inspect: (id: number) => void;
  incident: (id: number) => void;
}) {
  const [text, type] = useState(""),
    [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [messages, set] = useState<{ question: Prompt; answer: Answer }[]>([]);
  const end = useRef<HTMLDivElement>(null);
  async function send(q: Prompt) {
    if (!q.question.trim() || busy) return;
    wait(true);
    fail("");
    try {
      const answer = await api<Answer>(
        "projects/" + project.id + "/copilot",
        q,
      );
      set((old) => [...old.slice(-7), { question: q, answer }]);
      type("");
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    if (initial) {
      const id = setTimeout(() => void send(initial), 0);
      return () => clearTimeout(id);
    }
  }, []);
  useEffect(() => {
    if (messages.length > 1) end.current?.scrollIntoView({ block: "nearest" });
  }, [messages]);
  return (
    <section className="intelligence copilot">
      <div className="between">
        <h2 className="flex">
          <Sparkles size={19} /> AI Copilot
        </h2>
        <small>Read-only · Server-side analysis</small>
      </div>
      <p>
        Ask about {project.name}. Each question uses the latest saved project
        data. Keep credentials and personal details out of questions.
      </p>
      {!messages.length && !busy && (
        <article className="card pad copilot-welcome">
          <BrainCircuit size={30} />
          <h2>What should we investigate?</h2>
          <p>
            Compare measurements with their baseline, review failures or trace
            an incident through recovery.
          </p>
        </article>
      )}
      {messages.map(({ question: q, answer: a }, index) => (
        <article className="card pad answer" key={index}>
          <p className="question">{q.question}</p>
          <h2>{a.headline}</h2>
          {a.facts.map((fact, n) => (
            <p key={n}>{fact}</p>
          ))}
          <div className="advice">
            <strong>Suggested check</strong>
            <p>{a.next}</p>
          </div>
          <p>{a.limit}</p>
          {a.sources.length > 0 && (
            <h3 className="flex">
              <BookOpen size={15} />
              Evidence
            </h3>
          )}
          {a.sources.map((s) => (
            <button
              className="citation"
              key={s.reading}
              onClick={() => inspect(s.reading)}
            >
              <div>
                <b>
                  Reading #{s.reading} · {origin(s.origin)}
                </b>
                <small>
                  {s.at != null ? stamp(s.at) : "Undated"} · {s.detail}
                </small>
              </div>
              <ChevronRight size={16} />
            </button>
          ))}
          {a.incident && (
            <button className="link" onClick={() => incident(a.incident!)}>
              Incident #{a.incident} <ArrowUpRight size={14} />
            </button>
          )}
          <small>{a.engine} · Evidence from this project only</small>
        </article>
      ))}
      {busy && <p role="status">Reviewing project evidence…</p>}
      {error && <p role="alert">{error}</p>}
      <div ref={end} />
      <div className="ml-actions">
        {[
          "Summarize project health",
          "What looks unusual?",
          "Explain the latest incident",
          "Which checks failed?",
        ].map((question) => (
          <button
            className="outline"
            disabled={busy}
            key={question}
            onClick={() => send({ question })}
          >
            {question}
          </button>
        ))}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send({ question: text });
        }}
      >
        <input
          aria-label="Ask Copilot"
          placeholder="Ask about a metric or incident number"
          maxLength={500}
          autoComplete="off"
          value={text}
          disabled={busy}
          onChange={(e) => type(e.target.value)}
        />
        <button
          className="primary"
          aria-label="Send question"
          disabled={!text.trim() || busy}
        >
          <Send size={16} />
        </button>
      </form>
    </section>
  );
}
