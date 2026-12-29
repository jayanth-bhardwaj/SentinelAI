import { useState } from "react";
import { Download, RefreshCw } from "lucide-react";
import { api, stamp } from "./data";
import { useData } from "./useData";
import type { Project } from "./guides";
import "./reports.css";

const signals = {
  cpu_pct: "CPU %",
  memory_pct: "Memory %",
  disk_pct: "Disk %",
  db_pct: "Connections %",
  latency_ms: "Latency ms",
  value: "Value",
};
type Key = keyof typeof signals;
type Settings = {
  owner: boolean;
  target_bp: number | null;
  cadence: string;
  available: boolean;
  state: string;
  due: number | null;
  last_sent: number | null;
};
type Report = {
  id: number;
  service: string;
  metric_name: string;
  start: number;
  end: number;
  complete: boolean;
  period: string;
  samples: number;
  checks: number;
  passed: number;
  availability: number | null;
  sla: string;
  requests: number;
  expected?: number;
  errors: number;
  opened: number;
  critical: number;
  active: number;
  closed: number;
  detected: number;
  resolved: number;
  mttd: number | null;
  mttr: number | null;
  averages: Record<Key, number | null>;
  trend: (Record<Key, number | null> & {
    at: number;
    samples: number;
    checks: number;
    passed: number;
    incidents: number;
  })[];
  cases: {
    id: number;
    signal: string;
    opened: number;
    severity: string;
    status: string;
    ended: number | null;
  }[];
  case_count: number;
};
const periods = ["daily", "weekly", "monthly"];
const duration = (n: number | null) =>
  n === null
    ? "—"
    : n < 60
      ? n + " s"
      : n < 3600
        ? (n / 60).toFixed(1) + " min"
        : (n / 3600).toFixed(1) + " h";
export function Reports({ projects }: { projects: Project[] }) {
  const [id, select] = useState(0),
    [period, choose] = useState("daily"),
    [date, day] = useState(""),
    [tick, refresh] = useState(0),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  const pid = id || projects[0]?.id;
  const path = projects.some((p) => p.id === pid)
    ? "projects/" +
      pid +
      "/reports?period=" +
      period +
      (date ? "&anchor=" + Date.parse(date + "T00:00:00Z") / 1000 : "")
    : "";
  const { data, error: loadError } = useData<{
    report: Report;
    settings: Settings;
  }>(path, tick);
  const r = data?.report;
  async function download(format: string) {
    wait(true);
    fail("");
    try {
      const file = await api<Blob>(path + "&output=" + format, undefined, {
        download: true,
      });
      const url = URL.createObjectURL(file);
      const a = document.createElement("a");
      a.href = url;
      a.download =
        "sentinel-" + pid + "-" + period + "-" + r?.start + "." + format;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <section className="ops report-page">
      <div className="ops-between">
        <h1>Reports</h1>
        <div className="ops-options">
          <button className="outline" onClick={() => refresh((t) => t + 1)}>
            <RefreshCw size={15} /> Update report
          </button>
          {["PDF", "CSV"].map((f) => (
            <button
              key={f}
              className="outline"
              disabled={busy || !r}
              onClick={() => download(f.toLowerCase())}
            >
              <Download size={15} />
              {f}
            </button>
          ))}
        </div>
      </div>
      {!projects.length ? (
        <p>Create a project to view its reports.</p>
      ) : (
        <>
          <div className="ops-grid">
            <label>
              Service
              <select value={pid} onChange={(e) => select(+e.target.value)}>
                {projects.map((p) => (
                  <option value={p.id} key={p.id}>
                    {p.name} · #{p.id}
                    {p.shared ? " · Shared" : ""}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Period
              <select value={period} onChange={(e) => choose(e.target.value)}>
                {periods.map((p) => (
                  <option key={p} value={p}>
                    {p[0].toUpperCase() + p.slice(1)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Date in period (UTC)
              <input
                type="date"
                value={date}
                min="1970-01-01"
                max={new Date().toISOString().slice(0, 10)}
                onChange={(e) => day(e.target.value)}
              />
            </label>
          </div>
          {(!path || error || loadError) && (
            <p role="alert">
              {!path ? "Select an available service." : error || loadError}
            </p>
          )}
          {r && data && (
            <>
              <div className="ops-between">
                <h2>Executive summary</h2>
                <small>
                  {stamp(r.start)} – {stamp(r.end - 1)} ·{" "}
                  {r.complete ? "Completed" : "In progress"}
                </small>
              </div>
              <div className="report-grid">
                {[
                  [
                    "Observed uptime",
                    r.availability === null ? "—" : r.availability + "%",
                    r.passed + " of " + r.checks + " checks passed",
                  ],
                  [
                    "Service level",
                    r.sla,
                    data.settings.target_bp
                      ? "Target " + data.settings.target_bp / 100 + "%"
                      : "No target set",
                  ],
                  [
                    "Incidents opened",
                    r.opened,
                    r.critical + " critical · " + r.active + " open at end",
                  ],
                  [
                    "Request errors",
                    r.requests ? r.errors : "—",
                    r.requests +
                      " requests · " +
                      (r.expected || 0) +
                      " expected outcomes",
                  ],
                  [
                    "Mean detection time",
                    duration(r.mttd),
                    r.detected + " cases with evidence",
                  ],
                  [
                    "Mean resolution time",
                    duration(r.mttr),
                    r.resolved + " recovered or resolved",
                  ],
                ].map(([label, value, note]) => (
                  <article className="card" key={label}>
                    <small>{label}</small>
                    <strong>{value}</strong>
                    <small>{note}</small>
                  </article>
                ))}
              </div>
              <p>
                Based on {r.samples} retained arrivals. Uptime is the share of
                successful website checks. Gaps are unknown. The current target
                also applies to earlier periods. Detection starts at the first
                recorded signal. Dismissals do not count toward resolution time.
              </p>
              <Trends key={path} r={r} />
              <article className="card pad">
                <h2>Incident history</h2>
                <p>
                  {r.closed} closed during this period. Showing {r.cases.length}{" "}
                  of {r.case_count} overlapping cases.
                </p>
                {r.cases.map((i) => (
                  <div className="ops-line" key={i.id}>
                    <b>
                      #{i.id} · {i.signal.replaceAll("_", " ")}
                    </b>
                    <span>
                      {i.severity} · {i.status}
                    </span>
                    <small>
                      {stamp(i.opened)}
                      {i.ended ? " – " + stamp(i.ended) : ""}
                    </small>
                  </div>
                ))}
              </article>
              {data.settings.owner && (
                <Schedule
                  key={pid}
                  id={pid}
                  value={data.settings}
                  refresh={() => refresh((t) => t + 1)}
                />
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
function Trends({ r }: { r: Report }) {
  const keys = Object.keys(signals) as Key[];
  const [metric, pick] = useState<Key>(
    keys.find((k) => r.averages[k] !== null) || "cpu_pct",
  );
  const values = r.trend.map((b) => b[metric]);
  const top = Math.max(...values.map((v) => Math.abs(v || 0)), 0.01);
  return (
    <article className="card pad">
      <div className="ops-between">
        <h2>Resource trends</h2>
        <select
          aria-label="Trend metric"
          value={metric}
          onChange={(e) => pick(e.target.value as Key)}
        >
          {keys.map((k) => (
            <option key={k} value={k}>
              {k === "value" ? r.metric_name : signals[k]}
            </option>
          ))}
        </select>
      </div>
      {r.averages[metric] === null ? (
        <p>No samples for this metric.</p>
      ) : (
        <>
          <p>
            Average {r.averages[metric]} ·{" "}
            {r.period === "daily" ? "Hourly" : "Daily"} means by arrival time in
            UTC
          </p>
          <div className="report-bars">
            {values.map((v, i) => (
              <div
                key={i}
                title={stamp(r.trend[i].at) + " · " + (v ?? "No data")}
              >
                <i
                  style={{
                    height:
                      v === null
                        ? 0
                        : Math.max(2, (Math.abs(v) * 100) / top) + "%",
                    background:
                      v !== null && v < 0 ? "#fbba75" : "var(--accent)",
                  }}
                />
              </div>
            ))}
          </div>
          <div className="ops-between">
            <small>{stamp(r.start)}</small>
            <small>{stamp(r.end - 1)}</small>
          </div>
          <details>
            <summary>View exact values</summary>
            {r.trend.map((b, i) => (
              <div className="ops-line" key={i}>
                <small>{stamp(b.at)}</small>
                <span>{values[i] ?? "—"}</span>
                <span>{b.incidents} incidents</span>
              </div>
            ))}
          </details>
        </>
      )}
    </article>
  );
}
function Schedule({
  id,
  value,
  refresh,
}: {
  id: number;
  value: Settings;
  refresh: () => void;
}) {
  const [msg, tell] = useState(""),
    [busy, wait] = useState(false);
  return (
    <article className="card pad">
      <h2>SLA target and delivery</h2>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          wait(true);
          tell("");
          try {
            await api("projects/" + id + "/report-settings", {
              cadence: f.get("cadence"),
              target_bp: f.get("target")
                ? Math.round(Number(f.get("target")) * 100)
                : null,
            });
            tell("Report settings saved.");
            refresh();
          } catch (e) {
            tell((e as Error).message);
          } finally {
            wait(false);
          }
        }}
      >
        <div className="ops-grid">
          <label>
            Availability target (%)
            <input
              type="number"
              step="0.01"
              min="0.01"
              max="100"
              placeholder="Optional"
              name="target"
              defaultValue={value.target_bp ? value.target_bp / 100 : ""}
            />
          </label>
          <label>
            Scheduled email
            <select name="cadence" defaultValue={value.cadence}>
              <option value="off">Off</option>
              {periods.map((p) => (
                <option value={p} key={p} disabled={!value.available}>
                  {p}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p>
          {value.available
            ? "Email PDF and CSV to the approved account destination after each UTC period ends. Weeks start on Monday."
            : "Ask your operator to configure SMTP and an approved email destination to enable scheduling."}
        </p>
        <p>
          Delivery · {value.state}
          {value.due ? " · Next " + stamp(value.due) : ""}
          {value.last_sent ? " · Last sent " + stamp(value.last_sent) : ""}
        </p>
        <button className="primary" disabled={busy}>
          Save report settings
        </button>
        {msg && <p role="status">{msg}</p>}
      </form>
    </article>
  );
}
