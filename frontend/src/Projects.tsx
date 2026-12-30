import { LogAnalysis } from "./LogAnalysis";
import { Analytics, Copilot, type Prompt } from "./Intelligence";
import { Connection, ConnectorFields, valid, providerName } from "./Connectors";
import { Sharing, ChangePassword, Administration } from "./Access";
import { Security } from "./Security";
import {
  AlertInbox,
  Incidents,
  useNotifications,
  type Alert,
  type Rules,
  type Incident,
} from "./Incidents";
import {
  WebsitePanel,
  WebsiteFields,
  failure,
  type Website,
  type MonitorAction,
} from "./Website";
import { Advisor } from "./Advisor";
import {
  useEffect,
  useState,
  useRef,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  Bell,
  BellRing,
  X,
  CircleAlert,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronRight,
  Cloud,
  Copy,
  Database,
  Download,
  FileChartColumn,
  FileText,
  FolderKanban,
  GitBranch,
  Globe,
  KeyRound,
  LogOut,
  Menu,
  RefreshCw,
  ScrollText,
  Server,
  Trash2,
  UploadCloud,
  PlugZap,
  ShieldCheck,
} from "lucide-react";
import {
  api,
  ApiError,
  loadWorkspace,
  sessionRejected,
  stamp,
  type Workspace,
} from "./data";
import {
  inspect,
  projectRows,
  metrics,
  signals,
  type Scan,
  type Reading,
  type Field,
} from "./inspect";
import { guides, type Kind, type Project, type Connector } from "./guides";
import { isError, isLiveSource, type Outcome } from "./outcomes";
import "./projects.css";
import { Governance } from "./Governance";
import { Reports } from "./Reports";
import { Dashboard } from "./Dashboard";
import { LayoutDashboard } from "lucide-react";
import { Operations } from "./Operations";

const icons = {
  api: Globe,
  server: Server,
  delivery: GitBranch,
  logs: FileText,
  other: Database,
};
const kinds = Object.keys(guides) as Kind[];
const fields = Object.keys(signals) as Field[];
type Entry = Reading & Outcome & {
  stage?: string;
  id: number;
  received: number;
  origin: string;
  event?: string;
  advisory?: string;
  code?: string;
  route?: string;
  reason?: string;
  timestamp?: number;
};
type History = {
  version?: number;
  oldest?: number | null;
  project: Project;
  readings: Entry[];
  now: number;
  rules: Rules;
  incidents: Incident[];
  notifications: Alert[];
};
const views = [
  "Overview",
  "Operations",
  "Incidents",
  "ML Analytics",
  "AI Copilot",
  "Readings",
  "Connect",
  "Settings",
] as const;
type View =
  (typeof views)[number] | "Inbox" | "Security" | "Dashboard" | "Reports";
const preview = location.hostname.endsWith(".preview.chatgpt.site");
const fmt = (value: number) =>
  value.toLocaleString("en-US", { maximumFractionDigits: 2 });
const hasResult = (r: Reading) => r.status != null || r.level != null;
const names = (r: Reading, p: Project) =>
  fields
    .filter((k) => k !== "timestamp" && r[k] != null)
    .map((k) => (
      <span key={k} className="observation-field">
        {(k === "value" ? p.metric_name : signals[k]) + " · " + r[k]}
      </span>
    ));
function CopyBox({ value }: { value: string }) {
  const [label, set] = useState("Copy");
  return (
    <div className="copybox">
      <code>{value}</code>
      <button
        type="button"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            set("Copied");
          } catch {
            set("Select text to copy");
          }
        }}
      >
        <Copy size={14} />
        {label}
      </button>
    </div>
  );
}

function Importer({
  project,
  onSave,
  close,
  busy,
  error,
  initial,
  initialUrl,
  source,
}: {
  source?: Connector;
  initialUrl: string;
  project?: Project;
  onSave: (
    name: string,
    kind: Kind,
    description: string,
    metric_name: string,
    records: Reading[],
    website?: Website,
    connector?: Connector,
  ) => void;
  close: () => void;
  busy: boolean;
  error: string;
  initial: Kind | "file" | null;
}) {
  const [scan, set] = useState<Scan>(),
    [issue, warn] = useState(""),
    [kind, pick] = useState<Kind>(
      project?.kind || (initial && initial !== "file" ? initial : "logs"),
    );
  const [name, title] = useState(""),
    [label, metric] = useState(project?.metric_name || "Value");
  const [site, editSite] = useState<Website>({
    url: initialUrl,
    authorized: false,
  });
  const [connection, editConnection] = useState(source);
  const fileMode = !!project || initial === "file";
  const configurable = !fileMode && ["delivery", "server"].includes(kind);
  const direct = kind === "api" && !fileMode && !!site.url.trim();
  const suggestedName = direct
    ? site.url
        .trim()
        .replace(/^https?:\/\//i, "")
        .split(/[/?#@]/)[0]
        .slice(0, 80)
    : configurable && connection
      ? connection.target.slice(0, 80)
      : "";
  const { records, invalid } = scan
    ? projectRows(scan)
    : { records: [], invalid: 0 };
  const active = fields.filter((k) => records.some((r) => r[k] !== undefined));
  async function analyze(file: File | undefined) {
    if (!file) return;
    set(undefined);
    warn("");
    try {
      const result = await inspect(file);
      set(result);
      title(file.name.replace(/\.[^.]+$/, "").slice(0, 80));
      if (!project) {
        pick(
          result.mapping.status
            ? "api"
            : result.mapping.db_pct ||
                result.mapping.cpu_pct ||
                result.mapping.memory_pct ||
                result.mapping.disk_pct ||
                result.mapping.net_rx_bytes_s ||
                result.mapping.net_tx_bytes_s
              ? "server"
              : result.mapping.value
                ? "other"
                : "logs",
        );
        metric(result.mapping.value?.slice(0, 48) || "Value");
      }
    } catch (e) {
      warn((e as Error).message);
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSave(
      name.trim() || suggestedName,
      kind,
      String(new FormData(event.currentTarget).get("description") || ""),
      label.trim() || "Value",
      records,
      direct ? site : undefined,
      configurable ? connection : undefined,
    );
  }
  const details = guides[kind];
  return (
    <div className="setup">
      <button className="link" onClick={close}>
        <ArrowLeft size={15} />
        Back
      </button>
      <h1>
        {fileMode
          ? project
            ? "Import into " + project.name
            : "Inspect a file"
          : "New project"}
      </h1>
      {fileMode && (
        <>
          <label
            className="drop"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              analyze(e.dataTransfer.files[0]);
            }}
          >
            <UploadCloud size={26} />
            <strong>
              {scan ? scan.name : "Choose a file or drop it here"}
            </strong>
            <span>CSV, TSV, JSON, JSONL, LOG or TXT · 2 MB · 1,000 rows</span>
            <input
              type="file"
              aria-label="Choose a file"
              onChange={(e) => {
                analyze(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
          <p className="hint">
            <ShieldCheck size={16} />
            The file stays in your browser. Only mapped readings and project
            details are saved.
          </p>
          {issue && <p role="alert">{issue}</p>}
        </>
      )}
      <form onSubmit={submit}>
        {scan && (
          <article className="card pad">
            <h2>What SentinelAI can show</h2>
            <p>
              {records.length.toLocaleString()} of{" "}
              {scan.rows.length.toLocaleString()} rows contain usable
              measurements.
            </p>
            <div className="chips">
              {active.includes("status") && <span>HTTP errors</span>}
              {records.some((row) => row.category) && (
                <span>Issue categories</span>
              )}
              {active.includes("level") && <span>Event outcomes</span>}
              {active.includes("latency_ms") && <span>Response times</span>}
              {active.includes("db_pct") && <span>DB connections</span>}
              {active.includes("cpu_pct") && <span>CPU usage</span>}
              {active.includes("memory_pct") && <span>Memory usage</span>}
              {active.includes("disk_pct") && <span>Disk usage</span>}
              {active.includes("net_rx_bytes_s") && (
                <span>Incoming traffic</span>
              )}
              {active.includes("net_tx_bytes_s") && (
                <span>Outgoing traffic</span>
              )}
              {active.includes("value") && <span>Numeric summary</span>}
              {active.includes("timestamp") && <span>Dated history</span>}
            </div>
            {!records.length && (
              <p className="callout">
                Map a column below. Use Custom number for a numeric field like
                order count or queue size. A timestamp by itself is
                insufficient.
              </p>
            )}
            {records.length > 0 &&
              records.some((r) => r.timestamp === undefined) && (
                <p className="callout">
                  Undated readings count toward summaries only. Use Unix
                  seconds, milliseconds or an ISO date with a timezone for
                  trends.
                </p>
              )}
            {!!invalid && (
              <p role="alert">
                {invalid} invalid field values will be ignored. Check the
                mapping before saving.
              </p>
            )}
            {records.length > 0 && (
              <p>
                {active.includes("status")
                  ? active.includes("latency_ms")
                    ? "Compare slow responses with HTTP errors in Readings."
                    : "Add latency_ms to compare response times with HTTP errors."
                  : active.includes("level")
                    ? "Use the error filter for failed events. Add duration_ms to compare job times."
                    : active.includes("cpu_pct") &&
                        !active.includes("memory_pct")
                      ? "Include memory_pct to track memory alongside CPU."
                      : "Report new readings through the API to follow changes continuously."}
              </p>
            )}
            <h3>Review column mapping</h3>
            <div className="mapping">
              {fields.map((k) => (
                <label key={k}>
                  {signals[k]}
                  <select
                    value={scan.mapping[k] || ""}
                    onChange={(e) => {
                      const next = e.target.value;
                      set({ ...scan, mapping: { ...scan.mapping, [k]: next } });
                      if (k === "value" && !project)
                        metric(next.slice(0, 48) || "Value");
                    }}
                  >
                    <option value="">Skip</option>
                    {scan.columns.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            {!!records.length && (
              <>
                <h3>First mapped reading</h3>
                <code className="sample">{JSON.stringify(records[0])}</code>
              </>
            )}
          </article>
        )}
        {!project && (!fileMode || scan) && (
          <article className="card pad">
            <label>
              What are you monitoring?
              <select
                value={kind}
                onChange={(e) => {
                  pick(e.target.value as Kind);
                  editConnection(undefined);
                }}
              >
                {kinds.map((k) => (
                  <option key={k} value={k}>
                    {guides[k].title}
                  </option>
                ))}
              </select>
            </label>
            <h3>Available insights</h3>
            <p>{details.show}</p>
            <h3>What you need</h3>
            <p>
              {fileMode && kind === "api"
                ? "Map HTTP status and response time from your export. You can add a website later in Connect."
                : details.need}
            </p>
            {configurable && (
              <ConnectorFields
                kind={kind}
                source={connection}
                edit={editConnection}
              />
            )}
            {kind === "api" && !fileMode && (
              <WebsiteFields value={site} onChange={editSite} />
            )}
            <label>
              Project name
              <input
                autoFocus={!fileMode}
                required={!suggestedName}
                maxLength={80}
                value={name}
                onChange={(e) => title(e.target.value)}
                placeholder={suggestedName || "e.g. Checkout service"}
              />
            </label>
            {(kind === "other" || scan?.mapping.value) && (
              <label>
                Custom measurement name and unit
                <input
                  maxLength={48}
                  value={label}
                  onChange={(e) => metric(e.target.value)}
                  placeholder="e.g. Orders per hour"
                />
              </label>
            )}
            <label>
              Description (optional)
              <input
                maxLength={400}
                name="description"
                placeholder="Purpose or environment. Leave out credentials."
              />
            </label>
          </article>
        )}
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button type="button" className="outline" onClick={close}>
            Cancel
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              (!project && !name.trim() && !suggestedName) ||
              (direct && !site.authorized) ||
              (configurable && !!connection && !valid(connection)) ||
              (fileMode && !records.length)
            }
          >
            {busy
              ? direct
                ? "Verifying…"
                : "Saving…"
              : project
                ? "Import readings"
                : scan
                  ? "Create and import"
                  : direct
                    ? "Verify and create project"
                    : "Create project"}
            <ArrowRight size={16} />
          </button>
        </div>
      </form>
    </div>
  );
}
function Readings({ rows, p }: { rows: Entry[]; p: Project }) {
  const [errors, filter] = useState(false);
  const [severity, chooseLevel] = useState("");
  const levels = [
    ...new Set(rows.map((r) => r.level).filter((v): v is string => !!v)),
  ];
  const list = rows.filter(
    (r) => (!errors || isError(r)) && (!severity || r.level === severity),
  );
  return (
    <article className="card readings">
      <div className="between">
        <h2>
          Readings <span className="count">{list.length}</span>
        </h2>
        {levels.length > 0 && (
          <select
            aria-label="Event level"
            value={severity}
            onChange={(e) => {
              chooseLevel(e.target.value);
              filter(false);
            }}
          >
            <option value="">All levels</option>
            {levels.map((level) => (
              <option value={level} key={level}>
                {level} ({rows.filter((r) => r.level === level).length})
              </option>
            ))}
          </select>
        )}
        <button
          className="link"
          onClick={() => {
            chooseLevel("");
            filter(!errors);
          }}
        >
          {errors ? "Show all" : "Errors only"}
        </button>
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Observation time</th>
              <th>Source</th>
              <th>Measurements</th>
            </tr>
          </thead>
          <tbody>
            {list.map((r) => (
              <tr key={r.id}>
                <td>
                  {r.timestamp != null ? stamp(r.timestamp) : "Undated"}{" "}
                  <small className="focused-id">#{r.id}</small>
                </td>
                <td>
                  {r.origin === "api"
                    ? "API"
                    : r.origin === "website"
                      ? "Website"
                      : providerName(r.origin) +
                        (r.origin.endsWith("-log") ? " · Snapshot" : "")}
                </td>
                <td className={isError(r) ? "bad" : ""}>
                  {r.event || r.advisory || r.route || r.code || r.stage?.replaceAll("_", " ")}{" "}
                  {r.reason ? failure(r.reason) : names(r, p)}
                  {r.expected && (
                    <span className="observation-field">
                      Expected · {r.expected.replaceAll("_", " ")}
                    </span>
                  )}
                  {r.category && (
                    <span className="observation-field">
                      Category · {r.category}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!list.length && <p className="empty">No matching readings.</p>}
    </article>
  );
}

function Metrics({ rows, project: p }: { rows: Entry[]; project: Project }) {
  const numeric = metrics.filter((k) => rows.some((r) => r[k] != null));
  const [selected, choose] = useState<Field>();
  const key = numeric.find((k) => k === selected) || numeric[0];
  const measured = rows.filter(hasResult),
    failed = measured.filter(isError).length;
  const [origin, source] = useState("");
  const [windowSeconds, period] = useState(0);
  const ordered = rows
    .filter((r) => r.timestamp != null && r[key] != null)
    .sort((a, b) => a.timestamp! - b.timestamp! || a.id - b.id);
  const origins = [...new Set(ordered.map((r) => r.origin))];
  const liveOrigin = [...ordered]
    .reverse()
    .find((r) => r.origin !== "file" && !r.origin.endsWith("-log"))?.origin;
  const current = origins.includes(origin)
    ? origin
    : (liveOrigin ?? ordered.at(-1)?.origin);
  const series = ordered.filter((r) => r.origin === current);
  const endAt = series.at(-1)?.timestamp ?? 0;
  const dated = windowSeconds
    ? series.filter((r) => r.timestamp! >= endAt - windowSeconds)
    : series;
  const vals = dated.map((r) => Number(r[key]));
  const min = Math.min(...vals),
    max = Math.max(...vals),
    start = dated[0]?.timestamp ?? 0,
    end = dated.at(-1)?.timestamp ?? 0;
  const name = (k: Field) => (k === "value" ? p.metric_name : signals[k]);
  return (
    <>
      {new Set(rows.map((row) => row.origin)).size > 1 && (
        <p className="meta">
          Summary across sources · Trends show one source at a time
        </p>
      )}
      <div className="realcards">
        <div className="card">
          <span>Readings</span>
          <strong>{fmt(rows.length)}</strong>
        </div>
        {!!measured.length && (
          <div className="card">
            <span>Errors / outcomes</span>
            <strong className={failed ? "bad" : ""}>
              {failed} / {measured.length}
            </strong>
          </div>
        )}
        {numeric.map((k) => {
          const values = rows.map((r) => r[k]).filter((v) => v != null);
          return (
            <div className="card" key={k}>
              <span>Avg. {name(k)}</span>
              <strong>
                {fmt(values.reduce((a, b) => a + b, 0) / values.length)}
              </strong>
            </div>
          );
        })}
      </div>
      {key && (
        <article className="card pad trend">
          <div className="between">
            <h2>Measurement history</h2>
            <div className="trend-filters">
              <select
                aria-label="Trend measurement"
                value={key}
                onChange={(e) => choose(e.target.value as Field)}
              >
                {numeric.map((k) => (
                  <option key={k} value={k}>
                    {name(k)}
                  </option>
                ))}
              </select>
              {origins.length > 0 && (
                <select
                  aria-label="Trend source"
                  value={current}
                  onChange={(e) => source(e.target.value)}
                >
                  {origins.map((o) => (
                    <option key={o} value={o}>
                      {providerName(o)}
                      {o.endsWith("-log") ? " snapshot" : ""}
                    </option>
                  ))}
                </select>
              )}
              <select
                aria-label="Trend period"
                value={windowSeconds}
                onChange={(e) => period(Number(e.target.value))}
              >
                <option value="0">All recent readings</option>
                <option value="3600">Last hour</option>
                <option value="21600">Last 6 hours</option>
                <option value="86400">Last 24 hours</option>
                <option value="604800">Last 7 days</option>
              </select>
            </div>
          </div>
          {windowSeconds > 0 && (
            <small>
              Window ends at the latest dated sample for this metric and source.
            </small>
          )}
          {end > start ? (
            <>
              <p>
                {vals.length} dated readings · Min {fmt(min)} · Max {fmt(max)} ·
                Latest {fmt(vals[vals.length - 1])}
              </p>
              <svg
                role="img"
                aria-label={name(key) + " over time"}
                viewBox="0 0 800 142"
                preserveAspectRatio="none"
              >
                {[5, 38, 71, 104, 137].map((y) => (
                  <path
                    key={y}
                    d={"M0 " + y + "H800"}
                    stroke="#263448"
                    strokeDasharray="5 4"
                  />
                ))}
                <polyline
                  fill="none"
                  stroke="var(--accent)"
                  strokeWidth="2"
                  vectorEffect="non-scaling-stroke"
                  points={dated
                    .map(
                      (r, i) =>
                        ((r.timestamp! - start) / (end - start)) * 800 +
                        "," +
                        (min === max
                          ? 71
                          : 137 - ((vals[i] - min) / (max - min)) * 132),
                    )
                    .join(" ")}
                />
              </svg>
              <div className="between">
                <small>{stamp(start)}</small>
                <small>{stamp(end)}</small>
              </div>
            </>
          ) : (
            <p>
              {windowSeconds && series.length > dated.length
                ? "Only one reading in this window. Choose a longer period."
                : p.website && key === "latency_ms"
                  ? "The chart will appear after two timed responses."
                  : "Include two different timestamps with " +
                    name(key) +
                    " to plot a trend."}
            </p>
          )}
        </article>
      )}
    </>
  );
}
function Retention({
  project,
  disabled,
  save,
}: {
  project: Project;
  disabled: boolean;
  save: (readings: number, days: number) => void;
}) {
  const [count, choose] = useState(project.retention);
  const [confirmed, confirm] = useState(false);
  const [days, limit] = useState(project.retention_days || 0);
  const lower =
    count < project.retention ||
    (days > 0 && (!project.retention_days || days < project.retention_days));
  return (
    <section className="retention">
      <h3>Reading retention</h3>
      <p>
        Keep the most recent readings in arrival order. The dashboard displays
        up to 1,000. Incident evidence and the audit log have separate
        histories.
      </p>
      <div className="actions">
        <select
          aria-label="Reading retention"
          disabled={disabled}
          value={count}
          onChange={(e) => {
            choose(Number(e.target.value));
            confirm(false);
          }}
        >
          {[1000, 5000, 10000].map((v) => (
            <option key={v} value={v}>
              {fmt(v)} readings
            </option>
          ))}
        </select>
        <label>
          Maximum age in days · 0 disables age limits
          <input
            aria-label="Maximum age in days"
            disabled={disabled}
            type="number"
            min="0"
            max="3650"
            value={days}
            onChange={(e) => {
              limit(Number(e.target.value));
              confirm(false);
            }}
          />
        </label>
        <button
          className="outline"
          disabled={
            disabled ||
            !Number.isInteger(days) ||
            days < 0 ||
            days > 3650 ||
            (count === project.retention &&
              days === (project.retention_days || 0)) ||
            (lower && !confirmed)
          }
          onClick={() => save(count, days)}
        >
          Save retention
        </button>
      </div>
      {lower && (
        <label className="rule-check">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => confirm(e.target.checked)}
          />
          I understand that saving permanently removes readings and reviews
          outside the selected limits and can clear saved models. Automatic
          training can rebuild them from retained readings.
        </label>
      )}
    </section>
  );
}
function Connect({
  project: p,
  secret,
  action,
  disabled,
  save,
  last,
}: {
  save: (path: string, data: unknown) => void;
  last?: Entry;
  project: Project;
  secret: string;
  action: (kind: "issue" | "revoke") => void;
  disabled: boolean;
}) {
  const mode = p.kind === "server" ? "host" : "http";
  const example =
    p.kind === "api"
      ? { status: 200, latency_ms: 125 }
      : p.kind === "server"
        ? {
            cpu_pct: 42,
            memory_pct: 61,
            disk_pct: 50,
            net_rx_bytes_s: 1500,
            net_tx_bytes_s: 800,
          }
        : p.kind === "other"
          ? { value: 20 }
          : { level: "ok" };
  return (
    <div className="connect">
      {["delivery", "server"].includes(p.kind) && (
        <Connection
          key={p.id}
          project={p}
          save={save}
          disabled={disabled}
          Box={CopyBox}
          last={last}
        />
      )}
      {!p.connector && (
        <article className="card pad">
          <h2>{guides[p.kind].title}</h2>
          <p>{guides[p.kind].next}</p>
          {["api", "server"].includes(p.kind) && (
            <>
              <a href="/sentinel_collector.py" download className="link">
                <Download size={16} />
                Download Python collector
              </a>
              {mode === "host" && (
                <p>
                  Network rates are bytes per second across all interfaces
                  during a one-second sample. The collector checks the root
                  filesystem or current drive. Add <code>--volume</code> with a
                  directory to measure another volume. Paths, filenames and
                  packet contents stay on the host.
                </p>
              )}
              <h3>Collect readings for import</h3>
              <p>
                Run on an authorized machine with Python 3.{" "}
                {mode === "http" &&
                  "Use PowerShell and replace the example address with a read-only health endpoint."}
              </p>
              <CopyBox
                value={
                  (mode === "host"
                    ? "python -m pip install psutil"
                    : '$env:SENTINEL_TARGET = "https://your-service.example/health"') +
                  "\npython sentinel_collector.py " +
                  mode +
                  " --count 3 --interval 10"
                }
              />
              <p>
                Import the resulting readings.csv file. Use a different --out
                filename for later runs.
              </p>
            </>
          )}
        </article>
      )}
      <article className="card pad">
        <div className="between">
          <h2>Continuous reporting</h2>
          <KeyRound size={18} />
        </div>
        {preview && (
          <p className="callout">
            This private preview requires a browser session. Use file import
            here. For unattended reporting, deploy SentinelAI at a stable HTTPS
            address accessible to your sender.
          </p>
        )}
        {p.connector ? (
          <>
            <p>
              For unattended reporting, set SENTINEL_INGEST to this endpoint and
              store your project key as SENTINEL_KEY. Never include it in a
              command or report.
            </p>
            <CopyBox
              value={
                (preview
                  ? "https://your-sentinel-host.example"
                  : location.origin) + "/api/ingest"
              }
            />
          </>
        ) : (
          <>
            <p>
              Send one JSON observation per POST. Keep your project key on the
              reporting server. Use a unique event ID for each observation and
              reuse it only when retrying.
            </p>
            <CopyBox
              value={
                "POST " +
                (preview
                  ? "https://your-sentinel-host.example"
                  : location.origin) +
                "/api/ingest\nAuthorization: Bearer <project-key>\nContent-Type: application/json\n\n" +
                JSON.stringify({ event_id: "unique-event-id", ...example })
              }
            />
            <p>
              Omit timestamp to use receipt time, or send Unix seconds. Only
              numeric metrics and approved outcomes are accepted.
            </p>
            {["api", "server"].includes(p.kind) && (
              <>
                <p>
                  For continuous checks, set SENTINEL_INGEST to the full ingest
                  URL and supply SENTINEL_KEY through your secret manager. Then
                  run the configured collector. While it runs, temporary
                  delivery failures retry the same sample with increasing
                  delays. Monitoring pauses until delivery succeeds. Stop with
                  Ctrl+C.
                </p>
                <CopyBox
                  value={
                    "python sentinel_collector.py " +
                    mode +
                    " --push --count 0 --interval 60"
                  }
                />
              </>
            )}
          </>
        )}
        {(p.connector || mode === "host" || p.kind === "api") && (
          <details className="outbox">
            <summary>Recover an interrupted delivery after a restart</summary>
            <p>
              Save{" "}
              <a className="link" href="/sentinel_outbox.py" download>
                sentinel_outbox.py
              </a>{" "}
              beside your collector. Add <code>--outbox pending.db</code> to the
              push command. Use a private directory and a separate file per
              source. It stores one pending report and retries it before
              sampling again. Restart with the original key and endpoint.
            </p>
          </details>
        )}
        {secret && (
          <>
            <p className="callout">
              Save this write-only key now. It disappears when you leave this
              view.
            </p>
            <CopyBox value={secret} />
          </>
        )}
        <div className="actions">
          {p.key_active && (
            <button
              className="outline"
              disabled={disabled}
              onClick={() => action("revoke")}
            >
              Revoke key
            </button>
          )}
          <button
            className="primary"
            disabled={disabled}
            onClick={() => action("issue")}
          >
            {p.key_active ? "Replace key" : "Generate key"}
          </button>
        </div>
      </article>
    </div>
  );
}

export function Projects({
  initial,
  leave,
  brand,
}: {
  initial: Workspace;
  leave: (expired?: boolean) => void;
  brand: ReactNode;
}) {
  const [space, setSpace] = useState<Workspace & { revision?: number }>(
      initial,
    ),
    [current, select] = useState<Project>(),
    [history, read] = useState<History>(),
    [view, change] = useState<View>("Overview");
  const [source, setSource] = useState<Connector>();
  const [initialUrl, prefill] = useState("");
  const [setup, configure] = useState<Kind | "file" | null>(null),
    [audit, log] = useState(false),
    [menu, expand] = useState(false);
  const [error, fail] = useState(""),
    [stale, offline] = useState(false),
    [busy, wait] = useState(false),
    [secret, key] = useState(""),
    [notice, tell] = useState("");
  const [confirm, ask] = useState<"delete" | "issue" | "revoke" | null>(null);
  const activeProject = useRef<number | undefined>(undefined);
  const serial = useRef(0);
  const inFlight = useRef<number | null>(null);
  const retryAt = useRef(0);
  const delay = useRef(10000);
  const recent = useRef<Entry[]>([]);
  const [prompt, setPrompt] = useState<Prompt>(),
    [selectedRow, pin] = useState<number>();
  const [focusIncident, focus] = useState<number>();
  const feed = space.notifications || [];
  const unread = feed.filter((i) => i.unread).length;
  const notices = useNotifications(feed);
  const active = feed.filter(
    (i) => !i.ended && (!current || i.project_id === current.id),
  );
  const user = space.profile;
  const canWrite = user.role !== "Viewer" && !current?.shared;
  const p = history?.project.id === current?.id ? history?.project : current;
  const rows =
    history?.project.id === current?.id ? history?.readings || [] : [];
  function investigate(q: Prompt) {
    clear();
    setPrompt(q);
    change("AI Copilot");
  }
  function inspectRow(id: number) {
    clear();
    pin(id);
    change("Readings");
  }
  function clear() {
    pin(undefined);
    setPrompt(undefined);
    key("");
    tell("");
    fail("");
    ask(null);
    expand(false);
    configure(null);
    log(false);
  }
  function go(project?: Project, next: View = "Overview") {
    serial.current++;
    focus(undefined);
    clear();
    if (!project || project.id !== current?.id) {
      recent.current = [];
      read(undefined);
    } else void refresh();
    activeProject.current = project?.id;
    select(project);
    change(next);
    window.scrollTo(0, 0);
  }
  function openAlert(item: Alert) {
    const project = space.projects.find((pr) => pr.id === item.project_id);
    notices.hide();
    if (!project) {
      go(undefined, "Inbox");
      return;
    }
    go(project, "Incidents");
    focus(item.id);
  }
  function start(kind: Kind | "file", url = "", source?: Connector) {
    setSource(source);
    prefill(url);
    clear();
    configure(kind);
    window.scrollTo(0, 0);
  }
  async function refresh() {
    if (current?.id !== activeProject.current) return;
    const id = ++serial.current;
    inFlight.current = id;
    try {
      if (current) {
        const latest = recent.current[0]?.id;
        const next = await api<History>(
          "projects/" + current.id + (latest ? "?after=" + latest : ""),
        );
        if (id !== serial.current) return;
        if (latest && next.oldest !== undefined) {
          const floor = next.oldest;
          recent.current =
            floor === null ? [] : recent.current.filter((r) => r.id >= floor);
        }
        if (next.readings.length)
          recent.current = next.readings.concat(recent.current).slice(0, 1000);
        read({ ...next, version: id, readings: recent.current });
        setSpace((s) => ({ ...s, notifications: next.notifications }));
      } else {
        const next = await loadWorkspace();
        if (id !== serial.current) return;
        if (next.profile.username !== user.username || next.profile.demo) {
          leave(true);
          return;
        }
        setSpace({ ...next, revision: id });
      }
      retryAt.current = 0;
      delay.current = 10000;
      offline(false);
    } catch (e) {
      if (id === serial.current) {
        if (sessionRejected(e)) leave(true);
        else if (current && e instanceof ApiError && e.status === 404) {
          setSpace((s) => ({
            ...s,
            projects: s.projects.filter((pr) => pr.id !== current.id),
          }));
          go();
          tell("Project no longer available.");
        } else {
          offline(true);
          delay.current = Math.min(60000, delay.current * 2);
          retryAt.current = Date.now() + delay.current;
        }
      }
    } finally {
      if (inFlight.current === id) inFlight.current = null;
    }
  }
  useEffect(() => {
    delay.current = 10000;
    retryAt.current = 0;
    void refresh();
    // A slow response must be allowed to finish. Explicit actions still refresh
    // immediately, even if they supersede an older request.
    function poll() {
      if (document.hidden && !notices.desktop) return;
      if (inFlight.current === serial.current || Date.now() < retryAt.current)
        return;
      void refresh();
    }
    function reconnect() {
      retryAt.current = 0;
      poll();
    }
    const timer = setInterval(poll, 10000);
    window.addEventListener("online", reconnect);
    document.addEventListener("visibilitychange", poll);
    return () => {
      serial.current++;
      clearInterval(timer);
      window.removeEventListener("online", reconnect);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [current?.id, audit, notices.desktop]);
  async function run(fn: () => Promise<void>) {
    wait(true);
    fail("");
    try {
      await fn();
    } catch (e) {
      if (sessionRejected(e)) leave(true);
      else fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  function save(
    name: string,
    kind: Kind,
    description: string,
    metric_name: string,
    records: Reading[],
    website?: Website,
    connector?: Connector,
  ) {
    run(async () => {
      if (current) {
        const r = await api<{ accepted: number; duplicates: number }>(
          "projects/" + current.id + "/import",
          { records },
        );
        clear();
        change("Overview");
        tell(r.accepted + " saved · " + r.duplicates + " duplicates skipped");
        await refresh();
      } else {
        const created = await api<Project>("projects", {
          name,
          kind,
          description,
          metric_name,
          website,
          connector,
          records,
        });
        setSpace((s) => ({ ...s, projects: [created, ...s.projects] }));
        go(created, records.length || created.website ? "Overview" : "Connect");
      }
    });
  }
  function manage(action: "issue" | "revoke" | "delete") {
    if (!p) return;
    run(async () => {
      ask(null);
      if (action === "delete") {
        await api("projects/" + p.id, {}, { remove: true });
        setSpace((s) => ({
          ...s,
          projects: s.projects.filter((x) => x.id !== p.id),
        }));
        go();
        return;
      }
      const result = await api<{ key: string | null }>(
        "projects/" + p.id + "/key",
        {},
        { remove: action === "revoke" },
      );
      key(result.key || "");
      await refresh();
    });
  }
  const checks = rows.filter((r) => r.origin === "website");
  const panel =
    p?.kind === "api" && history ? (
      <WebsitePanel
        project={p}
        checks={checks}
        now={history.now}
        busy={busy}
        canWrite={canWrite}
        onAction={(action: MonitorAction, website?: Website) =>
          run(async () => {
            const result = await api<Project>("projects/" + p.id + "/monitor", {
              action,
              website,
            });
            if (action === "connect") {
              go(result);
              return;
            }
            await refresh();
          })
        }
      />
    ) : null;
  const lastPush = rows.find((r) => isLiveSource(r.origin, p?.connector?.provider));
  const age = lastPush && history ? history.now - lastPush.received : undefined;
  const status = stale
    ? "Disconnected"
    : p?.website
      ? p.next_check === null
        ? "Paused"
        : !history
          ? "Loading"
          : !checks.length
            ? "Awaiting check"
            : history.now - checks[0].received > (p.interval || 60) * 2 + 5
              ? "Reporting stale"
              : isError(checks[0])
                ? "Check failed"
                : "Monitoring"
      : age != null
        ? lastPush?.origin === "github"
          ? "Runs received"
          : age >
              (["aws", "azure", "rds"].includes(lastPush?.origin || "")
                ? 900
                : 300)
            ? "Reporting stale"
            : "Receiving data"
        : rows.length
          ? "Imported data"
          : "Awaiting data";
  const heading = setup
    ? "Setup"
    : audit
      ? "Audit log"
      : view === "Reports"
        ? "Reports"
        : view === "Dashboard"
          ? "Dashboard"
          : view === "Security"
            ? "Security Center"
            : view === "Inbox"
              ? "Alert inbox"
              : p
                ? p.name
                : "Projects";
  const fileButton = (
    <button disabled={busy} className="primary" onClick={() => start("file")}>
      <UploadCloud size={16} />
      Import file
    </button>
  );
  return (
    <div className={"shell professional " + (menu ? "expanded" : "")}>
      {notices.toast && (
        <div className="incident-toast flex" role="status">
          <button onClick={() => openAlert(notices.toast!)}>
            <BellRing size={18} />
            {notices.toast.status} · {notices.toast.project} · View incident
          </button>
          <button aria-label="Hide notification" onClick={notices.hide}>
            <X size={16} />
          </button>
        </div>
      )}
      {menu && (
        <button
          className="shade"
          onClick={() => expand(false)}
          aria-label="Dismiss menu"
        />
      )}
      <aside>
        {brand}
        <nav>
          <h3>Workspace</h3>
          <button
            className={
              !current &&
              !setup &&
              !audit &&
              view !== "Reports" &&
              view !== "Dashboard" &&
              view !== "Inbox" &&
              view !== "Security"
                ? "selected"
                : ""
            }
            onClick={() => go()}
          >
            <FolderKanban size={18} />
            Projects
          </button>
          <button
            className={view === "Dashboard" && !audit ? "selected" : ""}
            onClick={() => go(undefined, "Dashboard")}
          >
            <LayoutDashboard size={18} /> Dashboard
          </button>
          <button
            className={view === "Reports" && !audit ? "selected" : ""}
            onClick={() => go(undefined, "Reports")}
          >
            <FileChartColumn size={18} /> Reports
          </button>
          <button
            className={view === "Inbox" && !audit ? "selected" : ""}
            onClick={() => go(undefined, "Inbox")}
          >
            <Bell size={18} />
            Alert inbox{" "}
            {unread > 0 && <b className="incident-count">{unread}</b>}
          </button>
          <button
            className={view === "Security" ? "selected" : ""}
            onClick={() => go(undefined, "Security")}
          >
            <ShieldCheck size={18} />
            Security Center
          </button>
          <button
            className={audit ? "selected" : ""}
            onClick={() => {
              go();
              log(true);
            }}
          >
            <ScrollText size={18} />
            Audit log
          </button>
          {space.projects.length > 0 && <h3>My projects</h3>}
          {space.projects
            .filter((pr) => !pr.parent_id)
            .map((pr) => {
              const Icon = icons[pr.kind];
              return (
                <button
                  key={pr.id}
                  title={pr.name}
                  className={pr.id === p?.id ? "selected" : ""}
                  onClick={() => go(pr)}
                >
                  <Icon size={17} />
                  <span>
                    {pr.name}
                    {pr.shared ? " · Shared" : ""}
                  </span>
                </button>
              );
            })}
        </nav>
        <div className="spacer" />
        <button
          className="account"
          title="Sign out"
          aria-label="Sign out"
          disabled={busy}
          onClick={() =>
            run(async () => {
              await api("logout", {});
              leave();
            })
          }
        >
          <strong>{user.username.slice(0, 2).toUpperCase()}</strong>
          <span>
            {user.username}
            <small>{user.role}</small>
          </span>
          <LogOut size={16} />
        </button>
      </aside>
      <section className="workspace">
        <header>
          <div className="flex">
            <button
              className="mobile"
              aria-label="Open menu"
              onClick={() => expand(true)}
            >
              <Menu size={19} />
            </button>
            <Cloud size={17} />
            <span>Private workspace</span>
            <ChevronRight size={14} />
            <b>{heading}</b>
          </div>
          <div className="flex">
            {p && !setup && (
              <span
                className={
                  stale ||
                  status === "Check failed" ||
                  status === "Paused" ||
                  status === "Reporting stale"
                    ? "stale"
                    : ""
                }
              >
                {status}
              </span>
            )}
            <button
              title="Alert inbox"
              aria-label={"Notifications · " + unread + " unread"}
              onClick={() => go(undefined, "Inbox")}
            >
              <Bell size={17} />
              {unread > 0 && <b className="incident-count">{unread}</b>}
            </button>
            <button title="Refresh" aria-label="Refresh" onClick={refresh}>
              <RefreshCw size={16} />
            </button>
          </div>
        </header>
        <main>
          {stale && (
            <p role="alert">
              Refresh failed. Showing the last available data while
              reconnecting. <button onClick={refresh}>Retry</button>
            </p>
          )}
          {error && !setup && <p role="alert">{error}</p>}
          {notice && (
            <p className="hint">
              <Check size={15} />
              {notice}
            </p>
          )}
          {setup ? (
            <Importer
              initial={setup}
              initialUrl={initialUrl}
              source={source}
              busy={busy}
              error={error}
              onSave={save}
              project={current}
              close={clear}
            />
          ) : audit ? (
            <article className="card history">
              <h2>Workspace activity</h2>
              {space.events.map((e) => (
                <div key={e.id} className="audit">
                  <ShieldCheck size={17} />
                  {e.action}
                  <small>{stamp(e.at)}</small>
                </div>
              ))}
            </article>
          ) : view === "Security" ? (
            <>
              <Security
                projects={space.projects.filter((pr) => !pr.shared)}
                open={(pr) => go(pr, "Connect")}
                refreshAt={space.at}
              />
              {user.role !== "Viewer" && (
                <Governance admin={user.role === "Administrator"} />
              )}
              <ChangePassword done={() => leave()} />
              {user.role === "Administrator" && (
                <Administration username={user.username} />
              )}
            </>
          ) : view === "Reports" ? (
            <Reports projects={space.projects} />
          ) : view === "Dashboard" ? (
            <Dashboard
              tick={space.revision ?? 0}
              open={go}
              refresh={refresh}
              writable={canWrite}
            />
          ) : view === "Inbox" ? (
            <AlertInbox items={feed} open={openAlert} notifications={notices} />
          ) : !p ? (
            <>
              <div className="between heading">
                <div>
                  <h1>
                    {space.projects.length
                      ? "Projects"
                      : "What do you want to monitor?"}
                  </h1>
                  <p>
                    {canWrite
                      ? "Describe your work, inspect a file or choose a source to see what you can measure."
                      : "This account has read-only access."}
                  </p>
                </div>
                {canWrite && space.projects.length > 0 && fileButton}
              </div>
              {!!space.invitations?.length && (
                <article className="card pad access-panel">
                  <h2>Project invitations</h2>
                  {space.invitations.map((invite) => (
                    <div key={invite.id} className="access-row">
                      <span>
                        {invite.name} · Read only
                        <small>
                          From {invite.owner} · Expires {stamp(invite.expires)}
                        </small>
                      </span>
                      <div className="flex">
                        {(["decline", "accept"] as const).map((action) => (
                          <button
                            key={action}
                            disabled={busy}
                            className={
                              action === "accept" ? "primary" : "outline"
                            }
                            onClick={() =>
                              run(async () => {
                                await api("invitations/" + invite.id, {
                                  action,
                                });
                                await refresh();
                              })
                            }
                          >
                            {action === "accept" ? "Accept" : "Decline"}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </article>
              )}
              {!!active.length && (
                <button
                  className="incident-banner"
                  onClick={() => go(undefined, "Inbox")}
                >
                  <CircleAlert size={18} />
                  {active.length} active incident
                  {active.length === 1 ? "" : "s"} · Review alerts
                  <ChevronRight size={16} />
                </button>
              )}
              {space.projects.length > 0 && (
                <div className="project-list">
                  {space.projects
                    .filter((pr) => !pr.parent_id)
                    .map((pr) => {
                      const Icon = icons[pr.kind];
                      return (
                        <button
                          key={pr.id}
                          className="card"
                          onClick={() => go(pr)}
                        >
                          <Icon />
                          <span>
                            {pr.name}
                            <small>
                              {pr.shared ? "Shared · " : ""}
                              {pr.connector
                                ? providerName(pr.connector.provider) +
                                  " · " +
                                  pr.connector.target
                                : pr.website || guides[pr.kind].title}
                            </small>
                          </span>
                          <ChevronRight size={16} />
                        </button>
                      );
                    })}
                </div>
              )}
              {canWrite && (
                <>
                  {space.projects.length > 0 && (
                    <h2 className="new-title">Start another project</h2>
                  )}
                  <Advisor
                    start={start}
                    created={(items) => {
                      setSpace((s) => ({
                        ...s,
                        projects: [...items, ...s.projects],
                      }));
                      go(items[0], "Connect");
                    }}
                  />
                  <div className="choices">
                    <button
                      className="card optfile"
                      onClick={() => start("file")}
                    >
                      <div>
                        <FileChartColumn />
                        <UploadCloud size={18} />
                      </div>
                      <strong>Inspect a file</strong>
                      <span>
                        Find usable measurements in a CSV, JSON or log file
                        before you import it.
                      </span>
                      <b>
                        Choose file <ArrowRight size={14} />
                      </b>
                    </button>
                    {kinds.map((k, i) => {
                      const Icon = icons[k];
                      return (
                        <button
                          key={k}
                          className={"card choice" + i}
                          onClick={() => start(k)}
                        >
                          <div>
                            <Icon />
                            <ChevronRight size={17} />
                          </div>
                          <strong>{guides[k].title}</strong>
                          <span>{guides[k].show}</span>
                          <b>
                            View setup <ArrowRight size={14} />
                          </b>
                        </button>
                      );
                    })}
                  </div>
                  <p className="hint">
                    <ShieldCheck size={17} />
                    Only data you connect or import appears in your projects.
                    Demo activity stays separate.
                  </p>
                </>
              )}
            </>
          ) : (
            <>
              <button className="link" onClick={() => go()}>
                <ArrowLeft size={14} />
                All projects
              </button>
              <div className="between heading">
                <div>
                  <h1>{p.name}</h1>
                  {p.shared && (
                    <small>
                      Shared project ·{" "}
                      {p.permission === "responder"
                        ? "Responder"
                        : p.permission === "contributor"
                          ? "Contributor"
                          : "Read only"}
                    </small>
                  )}
                  <p>
                    {p.connector
                      ? providerName(p.connector.provider) +
                        " · " +
                        p.connector.target
                      : guides[p.kind].title}
                    {p.description ? " · " + p.description : ""}
                  </p>
                </div>
                {canWrite &&
                  (p.connector
                    ? view !== "Connect" && (
                        <button
                          className="primary"
                          disabled={busy}
                          onClick={() => {
                            clear();
                            change("Connect");
                          }}
                        >
                          <UploadCloud size={16} />
                          Collect readings
                        </button>
                      )
                    : fileButton)}
              </div>
              {p.parent_id && (
                <button
                  className="link"
                  onClick={() => {
                    const root = space.projects.find(
                      (x) => x.id === p.parent_id,
                    );
                    if (root) go(root, "Operations");
                    else go();
                  }}
                >
                  {" "}
                  <ArrowLeft size={14} />{" "}
                  {space.projects.find((x) => x.id === p.parent_id)?.name} ·{" "}
                  {p.environment} · Service map
                </button>
              )}
              <div className="project-tabs">
                {views
                  .filter((x) => !p.shared || x !== "Connect")
                  .map((x) => (
                    <button
                      className={view === x ? "on" : ""}
                      key={x}
                      onClick={() => {
                        clear();
                        change(x);
                      }}
                    >
                      {x}
                    </button>
                  ))}
              </div>
              {view === "Operations" && history && (
                <Operations
                  key={p.id}
                  now={history.version ?? history.now}
                  canWrite={canWrite}
                  project={p}
                  open={(service, screen, id) => {
                    go(service, screen);
                    focus(id);
                  }}
                  refresh={() => void refresh()}
                  onCreate={(pr) => {
                    setSpace((s) => ({ ...s, projects: [pr, ...s.projects] }));
                    go(pr, "Connect");
                  }}
                />
              )}
              {view === "Overview" && !!active.length && (
                <button
                  className="incident-banner"
                  onClick={() => change("Incidents")}
                >
                  <CircleAlert size={18} />
                  {active.length} active incident
                  {active.length === 1 ? "" : "s"} · Investigate
                  <ChevronRight size={16} />
                </button>
              )}
              {view === "ML Analytics" && history && (
                <Analytics
                  key={p.id}
                  rows={rows}
                  project={p}
                  canWrite={canWrite}
                  ask={investigate}
                  inspect={inspectRow}
                />
              )}
              {view === "AI Copilot" && (
                <Copilot
                  key={p.id}
                  project={p}
                  initial={prompt}
                  inspect={inspectRow}
                  incident={(id) => {
                    clear();
                    focus(id);
                    change("Incidents");
                  }}
                />
              )}
              {view === "Incidents" &&
                (history ? (
                  <Incidents
                    key={p.id + "-" + focusIncident}
                    project={p}
                    items={history.incidents}
                    rules={history.rules}
                    initial={focusIncident}
                    investigate={(id) =>
                      investigate({
                        question: "Explain incident #" + id,
                        incident: id,
                      })
                    }
                    busy={busy}
                    canWrite={canWrite}
                    save={(path, data, done) =>
                      run(async () => {
                        await api("projects/" + p.id + "/" + path, data);
                        done?.();
                        if (path === "rules") tell("Alert rules saved");
                        await refresh();
                      })
                    }
                  />
                ) : (
                  <p>Loading incidents…</p>
                ))}
              {(view === "Connect" || (view === "Overview" && p.website)) &&
                panel}
              {view === "Overview" && (
                <>
                  {!history ? (
                    <p>Loading readings…</p>
                  ) : !rows.length ? (
                    <article className="card pad empty">
                      <PlugZap size={30} />
                      <h2>Waiting for your first reading</h2>
                      <p>
                        {p.connector
                          ? "Collect a snapshot in Connect or set up continuous reporting from an authorized machine."
                          : guides[p.kind].need}
                      </p>
                      {!p.shared && (
                        <button
                          className="link"
                          onClick={() => change("Connect")}
                        >
                          See connection steps <ArrowRight size={15} />
                        </button>
                      )}
                    </article>
                  ) : (
                    <>
                      <p className="meta">
                        {rows.length === 1
                          ? "1 reading"
                          : "Latest " + rows.length + " readings"}{" "}
                        · Last received {stamp(rows[0].received)}
                        {lastPush && lastPush.id !== rows[0].id
                          ? " · Last " +
                            providerName(lastPush.origin) +
                            " report " +
                            stamp(lastPush.received)
                          : ""}
                      </p>
                      <Metrics rows={rows} project={p} />
                      {(p.kind === "logs" ||
                        rows.some(
                          (r) =>
                            r.category ||
                            (r.origin === "file" && (r.status || r.level)),
                        )) && <LogAnalysis rows={rows} inspect={inspectRow} />}
                      {!p.shared && !p.website && !p.connector && (
                        <article className="card pad">
                          <div className="between">
                            <h2>What you can monitor next</h2>
                            <button
                              className="link"
                              onClick={() => change("Connect")}
                            >
                              Connect <ArrowRight size={14} />
                            </button>
                          </div>
                          {!lastPush && (
                            <p>
                              Imports are snapshots. Configure the ingest API
                              for continuous reporting.
                            </p>
                          )}
                          {!rows.some((r) => r.timestamp != null) && (
                            <p>
                              Add a timestamp to see how your measurements
                              change over time.
                            </p>
                          )}
                          {p.kind !== "server" && !rows.some(hasResult) && (
                            <p>
                              Add an HTTP status or event level to identify
                              failed checks.
                            </p>
                          )}
                          {p.kind === "api" &&
                            !rows.some((r) => r.latency_ms != null) && (
                              <p>Include latency_ms to track response times.</p>
                            )}
                          {p.kind === "server" &&
                            !rows.some(
                              (r) => r.cpu_pct != null && r.memory_pct != null,
                            ) && (
                              <p>
                                Report both cpu_pct and memory_pct to compare
                                resource pressure.
                              </p>
                            )}
                          {p.kind === "server" && (
                            <p>
                              {rows.some(
                                (r) =>
                                  r.disk_pct != null ||
                                  r.net_rx_bytes_s != null ||
                                  r.net_tx_bytes_s != null,
                              )
                                ? "Set disk and network thresholds in Incidents to catch sustained changes in live readings."
                                : "Use the latest host collector to include disk space and network traffic."}
                            </p>
                          )}
                          {lastPush && (
                            <p>
                              Compare the times in Readings with your expected
                              reporting interval. Five minutes without an API
                              report is marked stale.
                            </p>
                          )}
                        </article>
                      )}
                      <Readings rows={rows.slice(0, 10)} p={p} />
                    </>
                  )}
                </>
              )}
              {view === "Readings" && (
                <>
                  {selectedRow && (
                    <div className="between">
                      <p>
                        {rows.some((r) => r.id === selectedRow)
                          ? "Evidence · Reading #" + selectedRow
                          : "Reading #" +
                            selectedRow +
                            " is outside the recent window. See the incident timeline for retained evidence."}
                      </p>
                      <button className="link" onClick={() => pin(undefined)}>
                        All readings
                      </button>
                    </div>
                  )}
                  <Readings
                    key={selectedRow}
                    rows={
                      selectedRow
                        ? rows.filter((r) => r.id === selectedRow)
                        : rows
                    }
                    p={p}
                  />
                </>
              )}
              {view === "Connect" && !p.shared && (
                <Connect
                  last={rows.find(
                    (r) =>
                      r.origin === p.connector?.provider ||
                      r.origin === p.connector?.provider + "-log",
                  )}
                  save={(path, data) =>
                    run(async () => {
                      if (path === "connector") {
                        const next = await api<Project>(
                          "projects/" + p.id + "/connector",
                          data,
                        );
                        setSpace((s) => ({
                          ...s,
                          projects: s.projects.map((pr) =>
                            pr.id === next.id ? next : pr,
                          ),
                        }));
                        tell(
                          "Data source saved. Collect a report to verify it.",
                        );
                      } else {
                        const result = await api<{
                          accepted: number;
                          duplicates: number;
                        }>("projects/" + p.id + "/report", data);
                        clear();
                        change("Overview");
                        tell(
                          result.accepted +
                            " saved · " +
                            result.duplicates +
                            " duplicates skipped",
                        );
                      }
                      await refresh();
                    })
                  }
                  project={p}
                  secret={secret}
                  disabled={busy || !canWrite}
                  action={(action) =>
                    action === "issue" && !p.key_active
                      ? manage(action)
                      : ask(action)
                  }
                />
              )}
              {view === "Settings" && p.parent_id && (
                <p>
                  This service inherits project access from its parent project.
                  Manage sharing or leave from the parent settings.
                </p>
              )}
              {view === "Settings" && p.shared && !p.parent_id && (
                <article className="card pad">
                  <h2>Shared access</h2>
                  <p>
                    Leaving removes this project from your workspace. The owner
                    would need to invite you again.
                  </p>
                  <button
                    className="outline"
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        await api("invitations/" + p.id, { action: "leave" });
                        setSpace((s) => ({
                          ...s,
                          projects: s.projects.filter(
                            (pr) => pr.id !== p.id && pr.parent_id !== p.id,
                          ),
                        }));
                        go();
                      })
                    }
                  >
                    Leave project
                  </button>
                </article>
              )}
              {view === "Settings" && canWrite && !p.parent_id && (
                <Sharing key={p.id} id={p.id} />
              )}
              {view === "Settings" && !p.shared && (
                <article className="card pad">
                  <h2>Project settings</h2>
                  <p>
                    Created {stamp(p.created_at)} · Project #{p.id}
                  </p>
                  {history && (
                    <Retention
                      key={p.id + "-" + p.retention + "-" + p.retention_days}
                      project={p}
                      disabled={busy || !canWrite}
                      save={(count, days) =>
                        run(async () => {
                          const updated = await api<Project>(
                            "projects/" + p.id + "/retention",
                            {
                              readings: count,
                              days,
                              confirm:
                                count < p.retention ||
                                (days > 0 &&
                                  (!p.retention_days ||
                                    days < p.retention_days)),
                            },
                          );
                          setSpace((s) => ({
                            ...s,
                            projects: s.projects.map((pr) =>
                              pr.id === updated.id ? updated : pr,
                            ),
                          }));
                          await refresh();
                          tell("Retention saved · " + fmt(count) + " readings");
                        })
                      }
                    />
                  )}
                  <h3>Delete project</h3>
                  <p>
                    Deleting the project stops its checks, permanently removes
                    all its readings, incidents and notes, and disables the key.
                    The account audit trail is preserved.
                  </p>
                  <button
                    disabled={busy || !canWrite}
                    className="outline stop"
                    onClick={() => ask("delete")}
                  >
                    <Trash2 size={16} />
                    Delete project
                  </button>
                </article>
              )}
              {confirm && (
                <div className="confirm">
                  <article
                    className="card pad"
                    role="alertdialog"
                    aria-label="Confirm change"
                  >
                    <h2>
                      {confirm === "delete"
                        ? "Delete " + p.name + "?"
                        : confirm === "issue"
                          ? "Replace your key?"
                          : "Revoke your key?"}
                    </h2>
                    <p>
                      {confirm === "delete"
                        ? "All project readings will be permanently deleted."
                        : "Any integration using the current key will stop working immediately."}
                    </p>
                    <div className="actions">
                      <button className="outline" onClick={() => ask(null)}>
                        Cancel
                      </button>
                      <button
                        className="primary"
                        onClick={() => manage(confirm)}
                      >
                        Confirm
                      </button>
                    </div>
                  </article>
                </div>
              )}
            </>
          )}
        </main>
      </section>
    </div>
  );
}
