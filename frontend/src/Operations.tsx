import { useData } from "./useData";
import { ResponsePolicy, Timeline } from "./ResponsePolicy";
import { useEffect, useState, useRef, type ReactNode } from "react";
import {
  Activity,
  ArrowRight,
  Boxes,
  ShieldCheck,
  Clock3,
  Network,
  Plus,
  ChevronRight,
  Download,
  Settings2,
  RadioTower,
  AlertTriangle,
} from "lucide-react";
import { api, stamp } from "./data";
import { guides, type Project, type Kind } from "./guides";
import "./operations.css";

type Config = {
  environment: string;
  dependencies: number[];
  interval: number;
  watch: string;
  heartbeat: number;
  mute_from: number;
  mute_until: number;
  escalation: number;
  critical_only: boolean;
  channels: string[];
  widgets: string[];
};
type Service = Project & {
  dependencies: number[];
  state: string;
  reporting: string;
  active: number;
  last: number | null;
  environment: string;
};
type Triage = {
  team?: string;
  due?: number;
  verification?: string;
  suppressed?: boolean;
  priority?: string;
  assignee?: string;
  group?: string;
  cause?: string;
  resolution?: string;
  patch?: string;
  escalated?: number;
  history?: {
    by: string;
    at: number;
    fields: string[];
    priority: string;
    assignee: string;
    patch?: string;
    closed: boolean;
  }[];
};
type Case = {
  id: number;
  opened: number;
  ended: number | null;
  service: number;
  severity: string;
  signal: string;
  origin: string;
  status: string;
  triage: Triage;
  hits: number;
  reason?: string;
  subject?: string;
  escalate_at?: number;
  advisory?: {
    package: string;
    installed: string;
    fixed?: string;
    severity: string;
    advisory: string;
  };
};
type Snapshot = {
  services: Service[];
  settings: Config;
  cases: Case[];
  members: string[];
  root: number;
  now: number;
  available: string[];
  deliveries: {
    id: number;
    channel: string;
    event: string;
    status: string;
    case: number;
    created: number;
  }[];
};
type WindowData = {
  outcomes?: Record<string, number>;
  business?: Record<string, number>;
  truncated?: boolean;
  requests: number;
  per_minute: number;
  latency: number | null;
  count: number;
  errors: number;
  logs: number;
  security: number;
  custom: number | null;
  rejections: number;
  minutes: number;
  routes: { route: string; requests: number; errors: number; mean: number }[];
};
type Entry = {
  id: number;
  service: number;
  origin: string;
  timestamp: number | null;
  received: number;
  transaction?: string;
  trace_id?: string;
  route?: string;
  span_id?: string;
  parent_span?: string;
};
type Page = { rows: Entry[]; next: number | null };
const screens = [
  "Services",
  "Performance",
  "Event explorer",
  "Response",
  "App security",
  "Controls",
] as const;
type Screen = (typeof screens)[number];
const environments = ["production", "staging", "development"];
const label = (s: string) => s.replaceAll("_", " ");
const sec = (i: Case) => ["advisory", "security"].includes(i.origin);
const priority = (i: Case) =>
  i.triage.priority || (i.severity === "Critical" ? "P1" : "P2");
const recommendations: Record<string, string> = {
  auth_failure:
    "Check the account owner and identity provider logs. Review unexpected successful sessions.",
  access_denied:
    "Compare the rejected operation with current role and resource permissions.",
  login_after_failures:
    "Confirm the session belongs to the expected user. Follow your access response policy.",
  zone_change:
    "Check for expected travel, network routing or a recent VPN change.",
  privilege_change:
    "Compare the permission change with the approved access request.",
  policy_violation:
    "Review the policy name and outcome in the source application.",
  dependency:
    "Review the published advisory, affected versions and rollback plan before scheduling an update.",
  silence:
    "Check the collector process, destination and last receipt. A fresh delivery closes the gap.",
};
type Save = (path: string, body: unknown) => Promise<void>;
function Block({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <article className="card ops-block">
      <div className="ops-between">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </article>
  );
}
function Stats({ items }: { items: [string, ReactNode][] }) {
  return (
    <div className="ops-stats">
      {items.map(([name, value]) => (
        <div className="card" key={name}>
          <small>{name}</small>
          <strong>{value ?? "—"}</strong>
        </div>
      ))}
    </div>
  );
}
function choices(
  items: string[],
  on: string[],
  toggle: (names: string[]) => void,
) {
  return (
    <div className="ops-options">
      {items.map((n) => (
        <label key={n}>
          <input
            type="checkbox"
            checked={on.includes(n)}
            onChange={() =>
              toggle(on.includes(n) ? on.filter((k) => k !== n) : [...on, n])
            }
          />
          {label(n)}
        </label>
      ))}
    </div>
  );
}
function Controls({ s, p, save }: { s: Snapshot; p: Project; save: Save }) {
  const [cfg, set] = useState(s.settings);
  const [mute, minutes] = useState(-1);
  const [start, startAt] = useState("");
  const patch = (v: Partial<Config>) => set((prev) => ({ ...prev, ...v }));
  const num = (k: "heartbeat" | "escalation", title: string, max: number) => (
    <label>
      {title}
      <input
        required
        type="number"
        min={0}
        max={max}
        value={cfg[k]}
        onChange={(e) => patch({ [k]: Number(e.target.value) })}
      />
    </label>
  );
  const peers = s.services.filter((x) => x.id !== p.id);
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const at = start
            ? new Date(start).getTime() / 1000
            : Math.floor(Date.now() / 1000);
          void save("operations", {
            ...cfg,
            mute_from: mute < 0 ? cfg.mute_from : mute === 0 ? 0 : at,
            mute_until:
              mute < 0 ? cfg.mute_until : mute === 0 ? 0 : at + 60 * mute,
          });
        }}
      >
        <Block title="Service configuration">
          <div className="ops-grid">
            <label>
              Environment
              <select
                value={cfg.environment}
                onChange={(e) => patch({ environment: e.target.value })}
              >
                {environments.map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </label>
            {p.kind === "api" && (
              <label>
                Website interval
                <select
                  value={cfg.interval}
                  onChange={(e) => patch({ interval: +e.target.value })}
                >
                  {[60, 120, 300, 600, 900].map((x) => (
                    <option value={x} key={x}>
                      {x / 60} min
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <h3>Depends on</h3>
          {peers.length ? (
            choices(
              peers.map((x) => x.name),
              peers
                .filter((x) => cfg.dependencies.includes(x.id))
                .map((x) => x.name),
              (names) =>
                patch({
                  dependencies: peers
                    .filter((x) => names.includes(x.name))
                    .map((x) => x.id),
                }),
            )
          ) : (
            <p>Add another service to map a dependency.</p>
          )}
          <h3>Performance widgets</h3>
          {choices(
            ["requests", "errors", "latency", "security", "custom"],
            cfg.widgets,
            (widgets) => patch({ widgets }),
          )}
        </Block>
        <Block title="Reporting and escalation">
          <p>
            Choose one source to watch for silence. Use 0 to turn off a timer. A
            reporting deadline starts when saved. For occasional events such as
            builds, leave it off.
          </p>
          <div className="ops-grid">
            <label>
              Expected source
              <select
                value={cfg.watch}
                onChange={(e) => patch({ watch: e.target.value })}
              >
                {[
                  "api",
                  "request",
                  "log",
                  "metric",
                  ...(p.connector ? ["provider"] : []),
                ].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </label>
            {num("heartbeat", "Silence limit · seconds (0 or 30–86400)", 86400)}
            {num(
              "escalation",
              "Escalate unacknowledged cases to P1 after (minutes)",
              10080,
            )}
            <label>
              Maintenance window
              <select value={mute} onChange={(e) => minutes(+e.target.value)}>
                <option value={-1}>
                  {s.settings.mute_until > s.now
                    ? (s.settings.mute_from > s.now
                        ? "Scheduled to end "
                        : "Muted until ") + stamp(s.settings.mute_until)
                    : "No active mute"}
                </option>
                <option value={0}>End maintenance</option>
                {[15, 60, 240, 1440].map((x) => (
                  <option value={x} key={x}>
                    Mute for {x} min
                  </option>
                ))}
              </select>
            </label>
            {mute > 0 && (
              <label>
                Start · local time (blank for now)
                <input
                  type="datetime-local"
                  value={start}
                  onChange={(e) => startAt(e.target.value)}
                />
              </label>
            )}
          </div>
          <p>
            Maintenance keeps recording incidents. It silences popups and
            external messages and postpones escalation.
          </p>
          <h3>External delivery</h3>
          {s.available.length ? (
            choices(s.available, cfg.channels, (channels) =>
              patch({ channels }),
            )
          ) : (
            <p>
              Inbox alerts are available. An operator can provision email,
              Slack, Teams or HTTPS webhooks for your account.
            </p>
          )}
          <label className="ops-check">
            <input
              type="checkbox"
              checked={cfg.critical_only}
              onChange={(e) => patch({ critical_only: e.target.checked })}
            />
            Only send critical incidents and escalations externally
          </label>
          <div className="actions">
            <button className="primary">Save service controls</button>
          </div>
        </Block>
      </form>
      {!!s.deliveries.length && (
        <Block title="Recent deliveries">
          {s.deliveries.map((x) => (
            <div className="ops-line" key={x.id}>
              <b>
                #{x.case} · {x.event}
              </b>
              <span>
                {x.channel} · {x.status}
              </span>
              <small>{stamp(x.created)}</small>
            </div>
          ))}
        </Block>
      )}
    </>
  );
}
function Traffic({
  path,
  s,
  tick,
  p,
}: {
  path: string;
  s: Snapshot;
  tick: number;
  p: Project;
}) {
  const [minutes, change] = useState(60);
  const { data: w, error } = useData<WindowData>(
    path + "window?minutes=" + minutes,
    tick,
  );
  const [endpoint, select] = useState("");
  const metrics: Record<string, [string, ReactNode]> = w
    ? {
        requests: ["Requests / min", w.per_minute],
        errors: [
          "Error rate",
          w.requests ? ((w.errors * 100) / w.requests).toFixed(1) + "%" : "—",
        ],
        latency: [
          "P95 latency",
          w.latency == null ? "—" : Math.round(w.latency) + " ms",
        ],
        security: ["Security events", w.security],
        custom: [p.metric_name, w.custom],
      }
    : {};
  return (
    <>
      {error && <p role="alert">{error}</p>}
      <div className="ops-between">
        <p>
          Retained arrivals · Request metrics use instrumented requests only.
        </p>
        <select
          aria-label="Performance window"
          value={minutes}
          onChange={(e) => change(+e.target.value)}
        >
          {[5, 15, 60, 360, 1440, 10080].map((x) => (
            <option key={x} value={x}>
              {x >= 1440 ? x / 1440 + " days" : x + " minutes"}
            </option>
          ))}
        </select>
      </div>
      {w && (
        <>
          <Stats items={s.settings.widgets.map((k) => metrics[k])} />
          {w.truncated && (
            <p>
              Showing the latest 10,000 arrivals. Shorten the window to see all
              events.
            </p>
          )}
          {!!Object.keys(w.business || {}).length && (
            <Block title="Transaction events">
              <p>
                Each stage counts recorded events, including retries. Select
                Business in Explore and open an order to follow its history.
              </p>
              <Stats
                items={Object.entries(w.business || {}).map(
                  ([k, v]): [string, number] => [label(k), v],
                )}
              />
            </Block>
          )}
          {!!w.requests && w.outcomes && (
            <p>
              {w.outcomes.server_error || 0} server errors ·{" "}
              {w.outcomes.client_error || 0} client errors ·{" "}
              {w.outcomes.signed_out || 0} signed-out checks ·{" "}
              {w.outcomes.card_declined || 0} expected declines. Expected
              outcomes keep their HTTP status and are excluded from error rates.
            </p>
          )}
          <Block
            title="Endpoint performance"
            action={
              <small>
                {w.requests} requests · {w.logs} logs · {w.count} total records
              </small>
            }
          >
            <p>
              The 95th percentile shows how long 95% of reported requests took
              or less. Rates use the whole selected window.
            </p>
            {w.routes.length ? (
              <>
                <div className="ops-table">
                  <table>
                    <thead>
                      <tr>
                        <th>Route</th>
                        <th>Requests</th>
                        <th>Errors</th>
                        <th>Mean response</th>
                      </tr>
                    </thead>
                    <tbody>
                      {w.routes.map((r) => (
                        <tr key={r.route}>
                          <td>
                            <button
                              className="link"
                              onClick={() => select(r.route)}
                            >
                              {r.route}
                            </button>
                          </td>
                          <td>{r.requests}</td>
                          <td>{r.errors}</td>
                          <td>{r.mean} ms</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <small>
                  Up to 30 busiest routes. Select one to see retained events.
                </small>
              </>
            ) : (
              <p>
                Send request events with a route template, HTTP status and
                latency. Use the setup examples under Services.
              </p>
            )}
          </Block>
          {endpoint && (
            <Explorer
              key={endpoint}
              path={path}
              s={s}
              tick={tick}
              route={endpoint}
            />
          )}
        </>
      )}
    </>
  );
}
function Explorer({
  path,
  s,
  tick,
  route = "",
  security = false,
}: {
  path: string;
  s: Snapshot;
  tick: number;
  route?: string;
  security?: boolean;
}) {
  const [params, set] = useState(
    new URLSearchParams({ origin: security ? "security" : "", route }),
  );
  const [cursor, page] = useState<number[]>([]);
  const url = new URLSearchParams(params);
  if (cursor.length) url.set("before", String(cursor.at(-1)));
  const { data, error } = useData<Page>(
    path + "explore?" + url.toString(),
    cursor.length ? 0 : tick,
  );
  const trace = params.get("trace");
  const search = (q: URLSearchParams) => {
    set(q);
    page([]);
  };
  const origins = security
    ? ["security", "advisory"]
    : [
        "",
        "api",
        "file",
        "website",
        "request",
        "business",
        "metric",
        "log",
        "security",
        "advisory",
        ...[
          "github",
          "aws",
          "azure",
          "docker",
          "mysql",
          "pgsql",
          "rds",
        ].flatMap((x) => [x, x + "-log"]),
      ];
  return (
    <Block
      title={
        trace
          ? "Trace · " + trace
          : security
            ? "Security event history"
            : "Retained events"
      }
    >
      <form
        key={params.toString()}
        onSubmit={(e) => {
          e.preventDefault();
          const q = new URLSearchParams();
          new FormData(e.currentTarget).forEach((v, k) => {
            if (v)
              q.set(
                k,
                k === "start" || k === "end"
                  ? String(new Date(String(v)).getTime() / 1000)
                  : String(v),
              );
          });
          search(q);
        }}
      >
        <div className="ops-grid">
          <label>
            Source
            <select name="origin" defaultValue={params.get("origin") || ""}>
              {origins.map((o) => (
                <option key={o} value={o}>
                  {o || "All sources"}
                </option>
              ))}
            </select>
          </label>
          {!security && (
            <label>
              Route template
              <input
                name="route"
                maxLength={96}
                defaultValue={params.get("route") || ""}
              />
            </label>
          )}
          {!security && (
            <label>
              Order alias
              <input
                name="transaction"
                defaultValue={params.get("transaction") || ""}
                pattern="[a-f0-9]{32}"
                maxLength={32}
              />
            </label>
          )}
          <label>
            Trace ID
            <input name="trace" defaultValue={trace || ""} maxLength={64} />
          </label>
          {["start", "end"].map((k) => (
            <label key={k}>
              {k === "start" ? "From" : "Until"} · local time
              <input
                name={k}
                type="datetime-local"
                defaultValue={
                  params.has(k)
                    ? new Date(
                        Number(params.get(k)) * 1000 -
                          new Date(
                            Number(params.get(k)) * 1000,
                          ).getTimezoneOffset() *
                            60000,
                      )
                        .toISOString()
                        .slice(0, 16)
                    : ""
                }
              />
            </label>
          ))}
        </div>
        <div className="ops-between">
          <label className="ops-check">
            <input
              type="checkbox"
              name="all_services"
              value="true"
              defaultChecked={params.has("all_services")}
            />
            Across this project
          </label>
          <button className="outline">Apply filters</button>
        </div>
      </form>
      {error && <p role="alert">{error}</p>}
      {data && !data.rows.length && (
        <p>No retained events match this selection.</p>
      )}
      {data && (
        <div className="ops-feed">
          {(trace
            ? [...data.rows].sort(
                (a, b) =>
                  (a.timestamp ?? a.received) - (b.timestamp ?? b.received),
              )
            : data.rows
          ).map((r) => (
            <div className="ops-event" key={r.id}>
              <div>
                <b>
                  #{r.id} · {s.services.find((x) => x.id === r.service)?.name} /{" "}
                  {r.origin}
                </b>
                <small>
                  {stamp(r.timestamp ?? r.received)}
                  {r.timestamp == null ? " · arrival" : ""}
                </small>
              </div>
              <div>
                {Object.entries(r)
                  .filter(
                    ([k]) =>
                      ![
                        "id",
                        "service",
                        "origin",
                        "timestamp",
                        "received",
                        "trace_id",
                      ].includes(k),
                  )
                  .map(([k, v]) => (
                    <span key={k}>
                      {label(k)} <b>{String(v)}</b>{" "}
                    </span>
                  ))}
                {r.transaction && (
                  <button
                    className="link"
                    onClick={() =>
                      search(
                        new URLSearchParams({
                          transaction: r.transaction!,
                          all_services: "true",
                        }),
                      )
                    }
                  >
                    Order history <ArrowRight size={13} />
                  </button>
                )}
                {r.trace_id && (
                  <button
                    className="link"
                    onClick={() =>
                      search(
                        new URLSearchParams({
                          trace: r.trace_id!,
                          all_services: "true",
                        }),
                      )
                    }
                  >
                    Trace {r.trace_id} <ArrowRight size={13} />
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="actions">
        {cursor.length > 0 && (
          <button className="outline" onClick={() => page(cursor.slice(0, -1))}>
            Newer
          </button>
        )}
        {data?.next && (
          <button
            className="outline"
            onClick={() => page([...cursor, data.next!])}
          >
            Older
          </button>
        )}
      </div>
    </Block>
  );
}
type Navigate = (
  p: Project,
  screen: "Operations" | "Incidents" | "Connect",
  incident?: number,
) => void;
function Response({
  s,
  security,
  open,
  canWrite,
  submit,
}: {
  s: Snapshot;
  security: boolean;
  open: Navigate;
  canWrite: boolean;
  submit: Save;
}) {
  const [filter, set] = useState("open");
  const [selected, pick] = useState(0);
  const [group, groupBy] = useState("");
  const list = s.cases.filter(
    (i) =>
      (!security || sec(i)) &&
      (filter === "all" || (filter === "open" ? !i.ended : i.ended)) &&
      (!group || i.triage.group === group),
  );
  const groups = Array.from(
    new Set(s.cases.map((i) => i.triage.group).filter(Boolean)),
  );
  const service = (c: Case) => s.services.find((v) => v.id === c.service)!;
  const related = (c: Case) =>
    s.cases.filter(
      (v) =>
        v.id !== c.id &&
        ((v.subject &&
          v.subject === c.subject &&
          v.origin === c.origin &&
          (c.origin === "advisory" || Math.abs(v.opened - c.opened) <= 900)) ||
          (v.triage.group && v.triage.group === c.triage.group) ||
          (Math.abs(v.opened - c.opened) <= 900 &&
            (service(v).dependencies.includes(c.service) ||
              service(c).dependencies.includes(v.service)))),
    );
  const queue = s.cases.filter((i) => sec(i) && !i.ended);
  return (
    <>
      {security && (
        <>
          <Stats
            items={[
              ["Active security cases", queue.length],
              [
                "Critical",
                queue.filter((i) => i.severity === "Critical").length,
              ],
              ["Open advisories", queue.filter((i) => i.advisory).length],
            ]}
          />
          <Block title="Application security">
            <p>
              Only events submitted by your connected applications are visible
              here. A quiet feed cannot establish that a service is secure.
            </p>
            <details>
              <summary>Detections and evidence</summary>
              <p>
                By default, for one actor in five minutes, five failed sign-ins
                or three access denials trigger an alert. A sign-in after three
                failures or a change in sign-in zone also opens a case. Owners
                can adjust thresholds under Controls. Privilege changes, policy
                violations and reported package advisories are reviewed
                individually. Use pseudonymous actor and zone IDs.
              </p>
            </details>
          </Block>
        </>
      )}
      <Block
        title={security ? "Security cases" : "Project incident response"}
        action={
          <div className="ops-between">
            <select
              aria-label="Case status"
              value={filter}
              onChange={(e) => set(e.target.value)}
            >
              <option value="open">Active</option>
              <option value="closed">Recently closed</option>
              <option value="all">All recent</option>
            </select>
            {!!groups.length && (
              <select
                aria-label="Case group"
                value={group}
                onChange={(e) => groupBy(e.target.value)}
              >
                <option value="">All groups</option>
                {groups.map((g) => (
                  <option key={g}>{g}</option>
                ))}
              </select>
            )}
          </div>
        }
      >
        <p>
          All services · Active cases and the latest 50 closures. Assignment
          records responsibility without granting edit rights.
        </p>
        {!list.length && (
          <p>
            No matching cases. Select another status to include closed cases.
          </p>
        )}
        {list.map((i) => {
          const pr = service(i),
            t = i.triage,
            links = related(i);
          return (
            <div key={i.id} className="ops-case">
              <button
                className="ops-row"
                aria-expanded={selected === i.id}
                onClick={() => pick(selected === i.id ? 0 : i.id)}
              >
                <span className={"ops-priority " + priority(i)}>
                  {priority(i)}
                </span>
                <span>
                  <strong>
                    #{i.id} · {label(i.signal)} · {pr.name}
                  </strong>
                  <small>
                    {i.status} · {t.team ? t.team + " · " : ""}
                    {t.assignee || "Unassigned"}
                    {t.group ? " · " + t.group : ""}
                    {t.patch ? " · Patch " + t.patch : ""}
                  </small>
                </span>
                <ChevronRight size={16} />
              </button>
              {selected === i.id && (
                <div className="ops-review">
                  <div className="ops-between">
                    <small>
                      Opened {stamp(i.opened)} · {i.hits} signals · {i.severity}
                    </small>
                    <button
                      className="link"
                      onClick={() => open(pr, "Incidents", i.id)}
                    >
                      Evidence and notes <ArrowRight size={14} />
                    </button>
                  </div>
                  <Timeline id={i.id} pid={i.service} tick={s.now} />
                  {t.suppressed && (
                    <p>Repeat warning delivery suppressed by policy.</p>
                  )}
                  {t.due ? (
                    <p>
                      Remediation due {stamp(t.due)}{" "}
                      {t.due < s.now && !i.ended ? " · Overdue" : ""}
                    </p>
                  ) : null}
                  {t.verification && <p>Verification · {t.verification}</p>}
                  {i.reason && (
                    <p>
                      {i.reason}
                      {i.subject && i.origin === "security"
                        ? " · Actor " + i.subject
                        : ""}
                    </p>
                  )}
                  {i.advisory && (
                    <p>
                      Reported risk · {i.advisory.severity} · Fix version{" "}
                      {i.advisory.fixed || "unknown"}
                    </p>
                  )}
                  {recommendations[i.signal] && (
                    <p className="ops-advice">{recommendations[i.signal]}</p>
                  )}
                  {t.escalated ? <p>Escalated {stamp(t.escalated)}</p> : null}
                  {i.escalate_at ? (
                    <p>Escalation due {stamp(i.escalate_at)}</p>
                  ) : null}
                  {links.length > 0 && (
                    <>
                      <h3>Related cases</h3>
                      <p>
                        Shared group or a direct dependency within 15 minutes.
                        Timing alone does not identify a cause.
                      </p>
                      {links.map((v) => (
                        <button
                          className="link"
                          key={v.id}
                          onClick={() => open(service(v), "Incidents", v.id)}
                        >
                          #{v.id} · {service(v).name} · {label(v.signal)}
                        </button>
                      ))}
                    </>
                  )}
                  {canWrite ? (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        const f = new FormData(e.currentTarget);
                        if (f.has("due"))
                          f.set(
                            "due",
                            String(
                              f.get("due")
                                ? Date.parse(String(f.get("due")) + "Z") / 1000
                                : 0,
                            ),
                          );
                        const close = f.has("close");
                        f.delete("close");
                        void submit(
                          "projects/" +
                            i.service +
                            "/incidents/" +
                            i.id +
                            "/triage",
                          {
                            ...Object.fromEntries(f),
                            ...(f.has("due")
                              ? { due: Number(f.get("due")) }
                              : {}),
                            ...(i.advisory && i.ended
                              ? { patch: t.patch }
                              : {}),
                            close,
                          },
                        );
                      }}
                    >
                      <div className="ops-grid">
                        <label>
                          Priority
                          <select name="priority" defaultValue={priority(i)}>
                            {["P1", "P2", "P3", "P4"].map((x) => (
                              <option key={x}>{x}</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Assignee
                          <select
                            name="assignee"
                            defaultValue={t.assignee || ""}
                          >
                            <option value="">Unassigned</option>
                            {s.members.map((x) => (
                              <option key={x}>{x}</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Group name
                          <input
                            name="group"
                            maxLength={48}
                            defaultValue={t.group}
                            placeholder="e.g. checkout outage"
                          />
                        </label>
                        {i.advisory && !i.ended && (
                          <label>
                            Patch status
                            <select
                              name="patch"
                              defaultValue={t.patch || "review"}
                            >
                              {[
                                "review",
                                "scheduled",
                                "applied",
                                "verified",
                                "deferred",
                              ].map((x) => (
                                <option key={x}>{x}</option>
                              ))}
                            </select>
                          </label>
                        )}
                      </div>
                      {i.advisory && !i.ended && (
                        <>
                          <label>
                            Remediation due (UTC)
                            <input
                              type="datetime-local"
                              name="due"
                              defaultValue={
                                t.due
                                  ? new Date(t.due * 1000)
                                      .toISOString()
                                      .slice(0, 16)
                                  : ""
                              }
                            />
                          </label>
                          <label>
                            Verification evidence or deferral reason
                            <textarea
                              name="verification"
                              maxLength={500}
                              defaultValue={t.verification}
                            />
                          </label>
                        </>
                      )}
                      <label>
                        Cause and investigation
                        <textarea
                          name="cause"
                          defaultValue={t.cause}
                          maxLength={500}
                        />
                      </label>
                      <label>
                        Resolution report
                        <textarea
                          name="resolution"
                          defaultValue={t.resolution}
                          maxLength={500}
                        />
                      </label>
                      <small>
                        These notes are visible to project viewers. Keep
                        credentials and personal information out.
                      </small>
                      {sec(i) && !i.ended && (
                        <label className="ops-check">
                          <input type="checkbox" name="close" />
                          Close with this resolution
                          {i.advisory
                            ? " after verification or documented deferral"
                            : ""}
                        </label>
                      )}
                      <div className="actions">
                        <button className="primary">Save case</button>
                      </div>
                    </form>
                  ) : (
                    <>
                      <p>Investigation · {t.cause || "Pending"}</p>
                      <p>Resolution · {t.resolution || "Pending"}</p>
                    </>
                  )}
                  {t.history?.map((h, n) => (
                    <div className="ops-line" key={n}>
                      <small>{stamp(h.at)}</small>
                      <span>
                        {h.by} · {h.priority} · {h.assignee || "Unassigned"}{" "}
                        {h.patch || ""} {h.closed ? " · Closed" : ""}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </Block>
    </>
  );
}
function Setup() {
  return (
    <Block title="Connect an application" action={<RadioTower size={19} />}>
      <p>
        Choose a service, then open Connect to issue its ingest key. Send JSON
        to <code>POST /api/ingest</code> with the key in the Authorization
        header using Bearer. Use Unix seconds, unique event IDs and route
        templates. Never send raw logs, tokens, query strings or personal
        details.
      </p>
      <details>
        <summary>View event examples</summary>
        <p>
          Use a shared trace ID across services to follow the same request.
          Replace the example IDs for each report.
        </p>
        <pre>
          {JSON.stringify(
            {
              events: [
                {
                  kind: "request",
                  event_id: "req-1",
                  timestamp: Math.floor(Date.now() / 1000),
                  trace_id: "trace-1",
                  span_id: "span-1",
                  route: "/checkout",
                  status: 200,
                  latency_ms: 125,
                },
                {
                  kind: "log",
                  event_id: "log-1",
                  timestamp: Math.floor(Date.now() / 1000),
                  trace_id: "trace-1",
                  code: "PAYMENT_TIMEOUT",
                  level: "error",
                  category: "timeout",
                },
                {
                  kind: "security",
                  event_id: "auth-1",
                  timestamp: Math.floor(Date.now() / 1000),
                  event: "auth_failure",
                  actor: "account-14",
                  zone: "west",
                },
              ],
            },
            null,
            2,
          )}
        </pre>
      </details>
      <details>
        <summary>Collector adapters and continuous reporting</summary>
        <p>
          Save these files together and run{" "}
          <code>python sentinel_stream.py --help</code>. Choose a separate
          service and key for each monitored resource. Use the adapters for
          Kubernetes, Redis, Google Cloud, Prometheus, database statistics, TCP
          checks, structured events, OpenTelemetry traces or package advisory
          reports.
        </p>
        {[
          "sentinel_stream.py",
          "sentinel_connect.py",
          "sentinel_outbox.py",
        ].map((f) => (
          <a key={f} className="link" href={"/" + f} download>
            <Download size={14} />
            {f}
          </a>
        ))}
      </details>
    </Block>
  );
}
function Services({
  s,
  p,
  canWrite,
  open,
  create,
}: {
  s: Snapshot;
  p: Project;
  canWrite: boolean;
  open: Navigate;
  create: (body: unknown) => void;
}) {
  const [show, toggle] = useState(false);
  const [env, choose] = useState("");
  const [kind, select] = useState<Kind>("api");
  const nodes = s.services.filter((v) => !env || v.environment === env);
  const name = (id: number) => s.services.find((x) => x.id === id)?.name;
  const timeline = [
    ...s.services.map((x) => ({ at: x.created_at, text: x.name + " added" })),
    ...s.cases.flatMap((i) => [
      { at: i.opened, text: name(i.service) + " · #" + i.id + " opened" },
      ...(i.ended
        ? [
            {
              at: i.ended,
              text: name(i.service) + " · #" + i.id + " " + i.status,
            },
          ]
        : []),
      ...(i.triage.history || []).map((h) => ({
        at: h.at,
        text: name(i.service) + " · #" + i.id + " updated by " + h.by,
      })),
    ]),
  ]
    .sort((a, b) => b.at - a.at)
    .slice(0, 15);
  return (
    <>
      <div className="ops-between">
        <div>
          <small>PROJECT · {name(s.root)}</small>
          <h2>Service map</h2>
        </div>
        <div className="ops-between">
          <select
            value={env}
            aria-label="Environment filter"
            onChange={(e) => choose(e.target.value)}
          >
            <option value="">All environments</option>
            {environments.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
          {canWrite && (
            <button className="primary" onClick={() => toggle(!show)}>
              <Plus size={16} />
              Add service
            </button>
          )}
        </div>
      </div>
      {show && (
        <Block title="Add a monitored service">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              const environment = f.get("environment");
              f.delete("environment");
              create({ environment, project: Object.fromEntries(f) });
            }}
          >
            <div className="ops-grid">
              <label>
                Service name
                <input
                  name="name"
                  placeholder="Checkout API"
                  required
                  maxLength={80}
                />
              </label>
              <label>
                Environment
                <select name="environment" defaultValue={env || p.environment}>
                  {environments.map((e) => (
                    <option key={e}>{e}</option>
                  ))}
                </select>
              </label>
              <label>
                Service type
                <select
                  name="kind"
                  value={kind}
                  onChange={(e) => select(e.target.value as Kind)}
                >
                  {Object.entries(guides).map(([k, v]) => (
                    <option value={k} key={k}>
                      {v.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Custom metric label
                <input
                  name="metric_name"
                  maxLength={48}
                  required
                  defaultValue="Value"
                />
              </label>
            </div>
            <p>
              {guides[kind].show}. {guides[kind].next}
            </p>
            <p>
              Project viewers inherit read access. Each service gets independent
              connection settings, rules and history. Use a unique name in your
              workspace.
            </p>
            <div className="actions">
              <button
                type="button"
                className="outline"
                onClick={() => toggle(false)}
              >
                Cancel
              </button>
              <button className="primary">Create service</button>
            </div>
          </form>
        </Block>
      )}
      <Stats
        items={[
          ["Services", nodes.length],
          [
            "Reporting",
            nodes.filter((x) => x.reporting === "Reporting").length,
          ],
          [
            "Stale or overdue",
            nodes.filter((x) => ["Stale", "Overdue"].includes(x.reporting))
              .length,
          ],
          ["Open incidents", nodes.reduce((a, n) => a + n.active, 0)],
        ]}
      />
      <Topology nodes={nodes} open={open} />
      <div className="ops-map">
        {nodes.map((v) => (
          <article
            className={"card ops-node " + (v.id === p.id ? "current" : "")}
            key={v.id}
          >
            <div className="ops-between">
              <Boxes size={19} />
              <span className={"ops-status " + v.state}>
                {v.state}
                {v.state === "Incident" ? " · " + v.reporting : ""}
              </span>
            </div>
            <button className="ops-name" onClick={() => open(v, "Operations")}>
              {v.name} <ChevronRight size={15} />
            </button>
            <small>
              {v.environment} · {guides[v.kind].title}
              {v.id === s.root ? " · Root" : ""}
            </small>
            <p>
              {v.last
                ? "Last record " + stamp(v.last)
                : "Awaiting first record"}
            </p>
            {v.dependencies.map((id) => (
              <button
                className="ops-edge"
                key={id}
                onClick={() =>
                  open(
                    s.services.find((x) => x.id === id)!,
                    "Operations",
                  )
                }
              >
                <Network size={14} /> Depends on <ArrowRight size={13} />{" "}
                {name(id)}
              </button>
            ))}
            <div className="ops-between">
              {canWrite && (
                <button className="link" onClick={() => open(v, "Connect")}>
                  {v.key_active || v.connector || v.website
                    ? "Manage source"
                    : "Connect source"}
                </button>
              )}
              <button className="link" onClick={() => open(v, "Incidents")}>
                {v.active} active
              </button>
            </div>
          </article>
        ))}
      </div>
      {!nodes.length && <p>No services in this environment.</p>}
      <p>
        Each card represents one resource. Select a service to inspect it. Set
        its dependencies and expected reporting interval in Controls.
      </p>
      {canWrite && <Setup />}
      <Block title="Project activity" action={<Clock3 size={17} />}>
        {timeline.map((t, n) => (
          <div className="ops-line" key={n}>
            <span>{t.text}</span>
            <small>{stamp(t.at)}</small>
          </div>
        ))}
      </Block>
    </>
  );
}
export function Operations({
  project: p,
  canWrite,
  now,
  open,
  onCreate,
  refresh,
}: {
  project: Project;
  canWrite: boolean;
  now: number;
  open: Navigate;
  onCreate: (pr: Project) => void;
  refresh: () => void;
}) {
  const path = "projects/" + p.id + "/";
  const [screen, show] = useState<Screen>("Services");
  const [info, msg] = useState("");
  const [failure, fail] = useState("");
  const [busy, wait] = useState(false);
  const [revision, bump] = useState(0);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const tick = now + revision;
  const { data: s, error } = useData<Snapshot>(path + "operations", tick);
  const send: Save = async (url, body) => {
    if (busy) return;
    wait(true);
    fail("");
    msg("");
    try {
      const service = await api<Project>(url, body);
      if (!alive.current) return;
      if (url.endsWith("/services")) {
        onCreate(service);
        return;
      }
      bump((v) => v + 1);
      msg("Saved");
      refresh();
    } catch (e) {
      if (alive.current) fail((e as Error).message);
    } finally {
      if (alive.current) wait(false);
    }
  };
  return (
    <section className="ops">
      <div className="ops-nav">
        {screens
          .filter((k) => canWrite || k !== "Controls")
          .map((k) => (
            <button
              className={k === screen ? "active" : ""}
              key={k}
              onClick={() => {
                show(k);
                msg("");
                fail("");
              }}
            >
              {k === "Controls" ? (
                <Settings2 size={15} />
              ) : k === "App security" ? (
                <ShieldCheck size={15} />
              ) : k === "Performance" ? (
                <Activity size={15} />
              ) : k === "Response" ? (
                <AlertTriangle size={15} />
              ) : null}
              {k}
            </button>
          ))}
      </div>
      {(failure || error) && (
        <p role="alert" className="callout">
          {failure || error}
        </p>
      )}
      {info && <p role="status">{info}</p>}
      {!s && !error && <p>Loading services…</p>}
      {s && (
        <fieldset disabled={busy}>
          {screen === "Services" && (
            <Services
              s={s}
              p={p}
              open={open}
              canWrite={canWrite}
              create={(body) =>
                void send("projects/" + s.root + "/services", body)
              }
            />
          )}
          {screen === "Controls" && canWrite && (
            <Controls
              s={s}
              p={p}
              save={(url, body) => send(path + url, body)}
            />
          )}
          {screen === "Controls" && canWrite && (
            <ResponsePolicy key={path} path={path} />
          )}
          {screen === "Performance" && (
            <Traffic path={path} s={s} p={p} tick={tick} />
          )}
          {screen === "Event explorer" && (
            <Explorer path={path} s={s} tick={tick} />
          )}
          {(screen === "Response" || screen === "App security") && (
            <Response
              key={screen}
              s={s}
              security={screen === "App security"}
              canWrite={canWrite}
              open={open}
              submit={send}
            />
          )}
          {screen === "App security" && <Posture path={path} tick={tick} />}
          {screen === "App security" && (
            <Explorer path={path} s={s} tick={tick} security />
          )}
        </fieldset>
      )}
    </section>
  );
}

function Topology({ nodes, open }: { nodes: Service[]; open: Navigate }) {
  const [chosen, set] = useState(0);
  const linked = nodes.filter((n) =>
    nodes.some(
      (v) => v.dependencies.includes(n.id) || n.dependencies.includes(v.id),
    ),
  );
  const node =
    linked.find((n) => n.id === chosen) ||
    linked.find((n) => n.dependencies.length);
  if (!node) return null;
  const left = linked.filter((n) => n.dependencies.includes(node.id));
  const right = linked.filter((n) => node.dependencies.includes(n.id));
  const count = Math.max(left.length, right.length);
  const h = count * 78 + 36;
  const y = (n: number, i: number) => 26 + (count - n) * 39 + i * 78;
  const box = (v: Service, x: number, at: number) => (
    <g
      key={v.id}
      className="ops-box"
      tabIndex={0}
      role="button"
      aria-label={"Open service " + v.name}
      onClick={() => open(v, "Operations")}
      onKeyDown={(e) => {
        if (e.key === "Enter") open(v, "Operations");
      }}
    >
      <title>{v.name}</title>
      <rect
        x={x}
        y={at}
        width="180"
        height="55"
        rx="8"
        fill={v.id === node.id ? "#14302e" : "#172435"}
        stroke={v.id === node.id ? "#357369" : "#30415c"}
      />
      <circle
        cx={x + 15}
        cy={at + 19}
        r="4"
        fill={
          v.active ? "#fca0a0" : v.state === "Reporting" ? "#43e0bc" : "#8898ac"
        }
      />
      <text x={x + 26} y={at + 23} fill="#edf5ff" fontSize="13">
        {v.name.length > 17 ? v.name.slice(0, 16) + "…" : v.name}
      </text>
      <text x={x + 14} y={at + 42} fontSize="11" fill="#acbbcc">
        {v.environment} · {v.state}
      </text>
    </g>
  );
  const mid = y(1, 0) + 27;
  return (
    <Block
      title="Direct dependencies"
      action={
        <select
          aria-label="Focus service"
          value={node.id}
          onChange={(e) => set(+e.target.value)}
        >
          {linked.map((v) => (
            <option value={v.id} key={v.id}>
              {v.name}
            </option>
          ))}
        </select>
      }
    >
      <div className="ops-graph">
        <svg
          viewBox={"0 0 720 " + h}
          aria-label="Service dependencies. Arrows point to the service being used."
        >
          <defs>
            <marker
              id="ops-tip"
              refX="8"
              refY="4"
              markerWidth="9"
              markerHeight="8"
              orient="auto"
            >
              <path fill="#63cdb7" d="M0 0 L8 4 L0 8 Z" />
            </marker>
          </defs>
          {["Used by", "Selected service", "Depends on"].map((t, n) => (
            <text key={t} x={n * 260 + 10} y="14" fill="#a6b5cc" fontSize="11">
              {t}
            </text>
          ))}
          {left.map((v, n) => (
            <g key={v.id}>
              <path
                d={
                  "M190 " +
                  (y(left.length, n) + 27) +
                  " C230 " +
                  (y(left.length, n) + 27) +
                  " 225 " +
                  mid +
                  " 268 " +
                  mid
                }
                stroke="#63cdb7"
                fill="none"
                markerEnd="url(#ops-tip)"
              />
              {box(v, 10, y(left.length, n))}
            </g>
          ))}
          {right.map((v, n) => (
            <g key={v.id}>
              <path
                d={
                  "M450 " +
                  mid +
                  " C490 " +
                  mid +
                  " 485 " +
                  (y(right.length, n) + 27) +
                  " 528 " +
                  (y(right.length, n) + 27)
                }
                stroke="#63cdb7"
                fill="none"
                markerEnd="url(#ops-tip)"
              />
              {box(v, 530, y(right.length, n))}
            </g>
          ))}
          {box(node, 270, y(1, 0))}
        </svg>
      </div>
    </Block>
  );
}

function Posture({ path, tick }: { path: string; tick: number }) {
  type Report = {
    from: number;
    through: number;
    services: {
      id: number;
      service: string;
      counts: Record<string, number>;
      last: number | null;
      active: number;
      critical: number;
      unassigned: number;
    }[];
  };
  const { data, error } = useData<Report>(path + "posture", tick);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p>Preparing application security report…</p>;
  function download() {
    const a = document.createElement("a");
    const u = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
    );
    a.href = u;
    a.download = "sentinel-security-" + data!.through + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(u), 30000);
  }
  return (
    <Block
      title="Security posture"
      action={
        <button className="outline" onClick={download}>
          <Download size={15} />
          Download report
        </button>
      }
    >
      <p>
        Last 24 hours of retained security and advisory arrivals across this
        project. Active cases include older unresolved alerts.
      </p>
      {data.services.map((v) => (
        <div className="ops-event" key={v.id}>
          <div>
            <strong>{v.service}</strong>
            <small>{v.last ? stamp(v.last) : "No recent security data"}</small>
          </div>
          <div>
            {Object.entries(v.counts).map(([key, value]) => (
              <span key={key}>
                {label(key)} <b>{value}</b>
              </span>
            ))}
            <p>
              {v.critical} critical · {v.active} active · {v.unassigned}{" "}
              unassigned
            </p>
            {!v.last && (
              <small>
                Confirm your event pipeline is connected before interpreting a
                quiet period.
              </small>
            )}
          </div>
        </div>
      ))}
    </Block>
  );
}
