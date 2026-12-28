import { SecurityQueue } from "./ResponsePolicy";
import { CollectorHub, MetricName } from "./CollectorHub";
import { useState } from "react";
import {
  Maximize,
  Minimize,
  Settings2,
  ArrowUpRight,
  Search,
  Activity,
  ShieldCheck,
} from "lucide-react";
import type { Project } from "./guides";
import { stamp } from "./data";
import { useData } from "./useData";
import "./dashboard.css";

type Service = Project & {
  state: string;
  health: string;
  last: number | null;
  source: string | null;
  active: number;
  critical: number;
  security: number;
  dependencies: number[];
  events: number[];
  requests: number[];
  signals: number[];
  collector: {
    version?: string;
    last?: number;
    accepted?: number;
    duplicates?: number;
    rejected?: number;
  } | null;
};
type Report = { services: Service[]; minutes: number; at: number };
type Props = {
  tick: number;
  open: (p: Project, v: "Operations" | "Connect" | "Incidents") => void;
  refresh: () => void;
  writable: boolean;
};
const panels = ["Events", "Requests", "Security signals", "Dependencies"];
const key = "sentinel.dashboard.v1";
function saved() {
  try {
    const ids: unknown = JSON.parse(localStorage.getItem(key) || "null");
    if (Array.isArray(ids)) return panels.filter((x) => ids.includes(x));
  } catch {}
  return panels;
}
function sum(values: number[]) {
  return values.reduce((a, b) => a + b, 0);
}
function Chart({
  name,
  values,
  at,
  minutes,
}: {
  name: string;
  values: number[];
  at: number;
  minutes: number;
}) {
  const prev = sum(values.slice(0, 12)),
    current = sum(values.slice(12));
  const max = Math.max(1, ...values);
  const line = (start: number) =>
    values
      .slice(start, start + 12)
      .map((v, i) => i * 27 + 1 + "," + (75 - (v / max) * 68))
      .join(" ");
  return (
    <article className="card dash-chart">
      <div className="ops-between">
        <h2>{name}</h2>
        <small>Previous {prev.toLocaleString()}</small>
      </div>
      <strong>{current.toLocaleString()}</strong>{" "}
      <small>
        {current === prev
          ? "No change"
          : (current > prev ? "+" : "") +
            (current - prev).toLocaleString() +
            " vs previous"}
      </small>
      <svg
        viewBox="0 0 300 86"
        role="img"
        aria-label={
          name + " over time. Current " + current + ", previous " + prev
        }
      >
        {[8, 41, 75].map((y) => (
          <path
            key={y}
            d={"M0 " + y + "h300"}
            stroke="#263448"
            strokeWidth="1"
          />
        ))}
        <polyline
          points={line(0)}
          stroke="#8196b5"
          strokeDasharray="4 4"
          fill="none"
        />
        <polyline
          points={line(12)}
          stroke="var(--accent)"
          strokeWidth="2.5"
          fill="none"
        />
        {values.slice(12).map((v, i) => (
          <rect
            key={i}
            x={i * 27 - 12}
            y="0"
            width="26"
            height="84"
            fill="transparent"
          >
            <title>
              {stamp(at + 1 - (12 - i) * minutes * 5)} · {v} vs {values[i]}
            </title>
          </rect>
        ))}
      </svg>
      <div className="ops-between">
        <small>{minutes} min ago</small>
        <small>Now</small>
      </div>
    </article>
  );
}
export function Dashboard({ tick, open, refresh, writable }: Props) {
  const [hub, manage] = useState(false);
  const [minutes, period] = useState(60),
    [query, search] = useState(""),
    [env, environment] = useState(""),
    [status, filter] = useState(""),
    [root, scope] = useState("");
  const [full, focus] = useState(false),
    [layout, customize] = useState(false),
    [enabled, choose] = useState(saved);
  const { data, error } = useData<Report>("dashboard?minutes=" + minutes, tick);
  const all = data?.services || [];
  const lookup = new Map(all.map((s) => [s.id, s]));
  const rows = all
    .filter(
      (s) =>
        (!env || env === s.environment) &&
        (!root || String(s.parent_id || s.id) === root) &&
        (!status ||
          (status === "Security"
            ? s.security > 0
            : status === "Incidents"
              ? s.active > 0
              : s.health === status)) &&
        [
          s.name,
          s.kind,
          s.source,
          s.connector?.provider,
          lookup.get(s.parent_id || 0)?.name,
        ]
          .join(" ")
          .toLowerCase()
          .includes(query.trim().toLowerCase()),
    )
    .sort(
      (a, b) =>
        b.critical - a.critical ||
        b.active - a.active ||
        a.name.localeCompare(b.name),
    );
  function toggle(k: string) {
    const list = enabled.includes(k)
      ? enabled.filter((x) => x !== k)
      : [...enabled, k];
    choose(list);
    try {
      localStorage.setItem(key, JSON.stringify(list));
    } catch {}
  }
  return (
    <section
      className={"ops dashboard" + (full ? " dash-full" : "")}
      onKeyDown={(e) => {
        if (e.key === "Escape") focus(false);
      }}
    >
      <div className="ops-between">
        <div>
          <h1>Service dashboard</h1>
          <p>
            {data ? "Updated " + stamp(data.at) : "Loading service activity…"}
          </p>
        </div>
        <div className="ops-options">
          <select
            aria-label="Dashboard period"
            value={minutes}
            onChange={(e) => period(+e.target.value)}
          >
            {[
              [15, "15 minutes"],
              [60, "1 hour"],
              [360, "6 hours"],
              [1440, "24 hours"],
              [10080, "7 days"],
            ].map(([m, t]) => (
              <option key={m} value={m}>
                Last {t}
              </option>
            ))}
          </select>
          <button className="outline" onClick={() => customize(!layout)}>
            <Settings2 size={15} /> Layout
          </button>
          <button className="outline" onClick={() => focus(!full)}>
            {full ? <Minimize size={15} /> : <Maximize size={15} />}
            {full ? "Exit full screen" : "Full screen"}
          </button>
        </div>
      </div>
      {layout && (
        <div className="ops-options">
          {panels.map((k) => (
            <label key={k}>
              <input
                type="checkbox"
                checked={enabled.includes(k)}
                onChange={() => toggle(k)}
              />
              {k}
            </label>
          ))}
          <small>Saved in this browser</small>
        </div>
      )}
      {error && <p role="alert">Refresh failed. {error}</p>}
      {writable && (
        <div className="ops-nav">
          <button
            className={!hub ? "active" : ""}
            onClick={() => manage(false)}
          >
            Overview
          </button>
          <button className={hub ? "active" : ""} onClick={() => manage(true)}>
            Connectors
          </button>
        </div>
      )}
      {hub && writable && <CollectorHub services={all} refresh={refresh} />}
      <div className="dash-filters">
        <div>
          <Search size={16} />
          <input
            aria-label="Search services"
            placeholder="Service, project or source"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </div>
        <select
          aria-label="Project filter"
          value={root}
          onChange={(e) => scope(e.target.value)}
        >
          <option value="">All projects</option>
          {all
            .filter((s) => !s.parent_id)
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} · #{s.id}
              </option>
            ))}
        </select>
        <select
          aria-label="Environment filter"
          value={env}
          onChange={(e) => environment(e.target.value)}
        >
          <option value="">All environments</option>
          {["production", "staging", "development"].map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
        <select
          aria-label="Health filter"
          value={status}
          onChange={(e) => filter(e.target.value)}
        >
          <option value="">All states</option>
          {[
            "Reporting",
            "Degraded",
            "Disconnected",
            "Unavailable",
            "Incidents",
            "Security",
          ].map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      </div>
      {data && (
        <>
          {status === "Security" && (
            <SecurityQueue tick={tick} services={rows} open={open} />
          )}
          {!hub && (
            <>
              <div className="dash-stats">
                {[
                  ["Services", rows.length],
                  [
                    "Reporting",
                    rows.filter((s) => s.health === "Reporting").length,
                  ],
                  [
                    "Disconnected",
                    rows.filter((s) => s.health === "Disconnected").length,
                  ],
                  ["Open incidents", sum(rows.map((s) => s.active))],
                  ["Security cases", sum(rows.map((s) => s.security))],
                ].map(([n, v]) => (
                  <div key={n}>
                    <small>{n}</small>
                    <b>{v}</b>
                  </div>
                ))}
              </div>
              <div className="dash-charts">
                {(["events", "requests", "signals"] as const).map(
                  (k, i) =>
                    enabled.includes(panels[i]) && (
                      <Chart
                        key={k}
                        name={panels[i]}
                        minutes={minutes}
                        at={data.at}
                        values={Array.from({ length: 24 }, (_, j) =>
                          sum(rows.map((s) => s[k][j])),
                        )}
                      />
                    ),
                )}
              </div>
              <p className="dash-legend">
                Retained arrivals · Solid line shows the selected period, dashed
                line shows the preceding period. Health and cases are current.
              </p>
            </>
          )}
          <div className="ops-between">
            <h2>Infrastructure</h2>
            <button
              className="link"
              onClick={() => {
                filter(status === "Security" ? "" : "Security");
              }}
            >
              <ShieldCheck size={16} />
              {status === "Security"
                ? "Show all states"
                : "Open security cases"}
            </button>
          </div>
          {!rows.length && (
            <p>
              {all.length
                ? "No services match these filters."
                : "Create a project to begin monitoring."}
            </p>
          )}
          {rows.map((s) => (
            <article key={s.id} className="card dash-row">
              <div>
                <button className="link" onClick={() => open(s, "Operations")}>
                  {s.name}
                  <ArrowUpRight size={14} />
                </button>
                <small>
                  {lookup.get(s.parent_id || 0)?.name || "Project"} ·{" "}
                  {s.environment}
                  {s.shared ? " · Shared" : ""}
                </small>
              </div>
              <div>
                <b data-health={s.health}>
                  <Activity size={14} />
                  {s.health}
                </b>
                <small>
                  {s.state} · {s.source || "No data"}
                </small>
              </div>
              <div>
                <b>{sum(s.events.slice(12)).toLocaleString()} events</b>
                <small>
                  {s.last ? stamp(s.last) : "Awaiting first report"}
                </small>
              </div>
              <div>
                <button className="link" onClick={() => open(s, "Incidents")}>
                  {s.active} open · {s.critical} critical
                </button>
                <small>
                  {s.security} security {s.security === 1 ? "case" : "cases"}
                </small>
              </div>
              {hub && !s.shared && writable && (
                <div className="dash-links">
                  <button
                    className="outline"
                    onClick={() => open(s, "Connect")}
                  >
                    Connect
                  </button>
                  {s.connector?.provider || (s.website ? "HTTPS" : "Custom")} ·
                  Key {s.key_active ? "active" : "inactive"} · {s.metric_name}
                  {s.collector?.last ? (
                    <span>
                      {s.collector.version} · Last push{" "}
                      {stamp(s.collector.last)} · {s.collector.accepted} saved ·{" "}
                      {s.collector.duplicates} duplicates ·{" "}
                      {s.collector.rejected} OTLP rejects
                    </span>
                  ) : (
                    <span>No collector deliveries recorded</span>
                  )}
                  {!s.last && !s.connector && (
                    <MetricName project={s} refresh={refresh} />
                  )}
                </div>
              )}
              {enabled.includes("Dependencies") &&
                s.dependencies.length > 0 && (
                  <div className="dash-links">
                    Depends on{" "}
                    {s.dependencies.map((id) => {
                      const dep = lookup.get(id);
                      return (
                        dep && (
                          <button
                            key={id}
                            className="outline"
                            onClick={() => open(dep, "Operations")}
                          >
                            {dep.name} · {dep.health}
                          </button>
                        )
                      );
                    })}
                  </div>
                )}
            </article>
          ))}
        </>
      )}
    </section>
  );
}
