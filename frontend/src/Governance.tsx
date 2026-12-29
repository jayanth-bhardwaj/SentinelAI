import { useEffect, useState } from "react";
import { api, stamp } from "./data";
import { useData } from "./useData";

type Org = {
  name: string;
  project_limit: number;
  ingest_limit: number;
  teams: { id: string; name: string; role: string }[];
  members: {
    project_id: number;
    project: string;
    member_id: number;
    username: string;
    team: string | null;
  }[];
};
type Jobs = {
  deliveries: {
    id: number;
    service: string;
    pid: number;
    event: string;
    channel: string;
    incident: number;
    created: number;
  }[];
  schedules: {
    pid: number;
    service: string;
    state: string;
    due: number | null;
    cadence: string;
  }[];
};
type Resources = {
  worker: string;
  heartbeat_age: number | null;
  uptime: number;
  cpu_pct: number | null;
  rss_bytes: number | null;
  disk_available: number | null;
  disk_total: number | null;
  db_latency_ms: number;
  pool_used: number | null;
  pool_limit: number | null;
};
type Health = {
  resources?: Resources;
  jobs: Record<string, { due: number; oldest: number | null }>;
  overdue: boolean;
  failed_deliveries: number;
  failed_schedules: number;
  backup: { state: string; at?: number };
  offsite?: { state: string; at?: number };
  checked: number;
};
function useAction() {
  const [tick, refresh] = useState(0),
    [busy, setBusy] = useState(false),
    [notice, tell] = useState(""),
    [error, fail] = useState("");
  async function save(path: string, body: unknown, msg: string) {
    if (busy) return;
    setBusy(true);
    fail("");
    tell("");
    try {
      await api(path, body);
      tell(msg);
      refresh((t) => t + 1);
      return true;
    } catch (e) {
      fail((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  return {
    tick,
    busy,
    save,
    refresh: () => refresh((t) => t + 1),
    feedback: (
      <>
        {notice && <p role="status">{notice}</p>}
        {error && <p role="alert">{error}</p>}
      </>
    ),
  };
}

function OrgPanel() {
  const { tick, busy, save, feedback, refresh } = useAction();
  const [remove, confirm] = useState("");
  const { data: d, error } = useData<Org>("organization", tick);
  if (!d) return <p>{error || "Loading organization…"}</p>;
  return (
    <fieldset disabled={busy}>
      <div className="ops-between">
        <h2>{d.name || "Your organization"}</h2>
        <button className="link" onClick={refresh}>
          Refresh members
        </button>
      </div>
      <p>
        Account limits · {d.project_limit} projects and services ·{" "}
        {d.ingest_limit
          ? d.ingest_limit + " incoming events per service each minute"
          : "No event quota configured"}
      </p>
      {error && <p role="alert">{error}</p>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save(
            "organization",
            {
              action: "rename",
              name: new FormData(e.currentTarget).get("name"),
            },
            "Organization updated.",
          );
        }}
      >
        <label>
          Organization name
          <input name="name" required maxLength={48} defaultValue={d.name} />
        </label>
        <button className="outline">Save name</button>
      </form>
      <p>
        Invite viewers under project Settings. After acceptance, choose one team
        per person and project. A contributor can add incident notes. A
        responder can also acknowledge incidents. Platform viewers always remain
        read-only.
      </p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget;
          if (
            await save(
              "organization",
              { action: "add", ...Object.fromEntries(new FormData(form)) },
              "Team created.",
            )
          )
            form.reset();
        }}
      >
        <label>
          Team name
          <input name="name" required maxLength={48} />
        </label>
        <label>
          Incident permissions
          <select name="role">
            <option value="viewer">Viewer</option>
            <option value="contributor">Contributor</option>
            <option value="responder">Responder</option>
          </select>
        </label>
        <button className="primary">Create team</button>
      </form>
      {d.teams.map((t) => (
        <div key={t.id} className="access-row">
          <span>
            {t.name} · {t.role}
            <small>
              {d.members.filter((m) => m.team === t.id).length} project
              assignments
            </small>
          </span>
          {remove === t.id ? (
            <>
              <span>Members will return to read-only access.</span>
              <button className="link" onClick={() => confirm("")}>
                Cancel
              </button>
              <button
                className="outline stop"
                onClick={() =>
                  void save(
                    "organization",
                    { action: "remove", team: t.id },
                    "Team removed.",
                  )
                }
              >
                Confirm removal
              </button>
            </>
          ) : (
            <button className="link" onClick={() => confirm(t.id)}>
              Remove team
            </button>
          )}
        </div>
      ))}
      {feedback}
      <h3>Accepted project members</h3>
      {!d.members.length && <p>No accepted shares yet.</p>}
      {d.members.map((m) => (
        <form
          key={m.project_id + "-" + m.member_id + "-" + m.team}
          onSubmit={(e) => {
            e.preventDefault();
            void save(
              "organization",
              {
                action: "assign",
                member_id: m.member_id,
                project_id: m.project_id,
                team: new FormData(e.currentTarget).get("team"),
              },
              "Access updated for " + m.username + ".",
            );
          }}
        >
          <label>
            {m.username} · {m.project}
            <select name="team" defaultValue={m.team || ""}>
              <option value="">No team · Read only</option>
              {d.teams.map((t) => (
                <option value={t.id} key={t.id}>
                  {t.name} · {t.role}
                </option>
              ))}
            </select>
          </label>
          <button className="outline">Apply access</button>
        </form>
      ))}
    </fieldset>
  );
}

function JobPanel() {
  const { tick, busy, save, feedback, refresh } = useAction();
  const { data, error } = useData<Jobs>("jobs", tick);
  function retry(pid: number, id?: number) {
    void save(
      "projects/" + pid + "/retry",
      { kind: id ? "notification" : "report", delivery_id: id || 0 },
      "Queued. Refresh to check progress.",
    );
  }
  return (
    <fieldset disabled={busy}>
      <div className="ops-between">
        <h2>Report schedules</h2>
        <button className="link" onClick={refresh}>
          Refresh jobs
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {feedback}
      <p>
        Use Reports to change a schedule. Retries can arrive twice if a previous
        delivery succeeded without a receipt.
      </p>
      {data && !data.schedules.length && <p>No scheduled reports.</p>}
      {data?.schedules.map((s) => (
        <div key={s.pid} className="access-row">
          <span>
            {s.service} · {s.cadence} · {s.state}
            <small>{s.due ? stamp(s.due) : ""}</small>
          </span>
          {s.state === "failed" && (
            <button className="outline" onClick={() => retry(s.pid)}>
              Retry report
            </button>
          )}
        </div>
      ))}
      <h3>Failed notifications</h3>
      {data && !data.deliveries.length && (
        <p>No failed notifications awaiting action.</p>
      )}
      {data?.deliveries.map((d) => (
        <div key={d.id} className="access-row">
          <span>
            {d.service} · #{d.incident} · {d.event} · {d.channel}
            <small>{stamp(d.created)}</small>
          </span>
          <button className="outline" onClick={() => retry(d.pid, d.id)}>
            Retry notification
          </button>
        </div>
      ))}
    </fieldset>
  );
}

function memory(bytes: number | null) {
  if (bytes === null) return "Unavailable";
  return bytes >= 1073741824
    ? (bytes / 1073741824).toFixed(1) + " GiB"
    : Math.round(bytes / 1048576) + " MiB";
}

function ResourcePanel({ r }: { r: Resources }) {
  const space =
    r.disk_available !== null && r.disk_total
      ? Math.round((r.disk_available / r.disk_total) * 100)
      : null;
  const pool = r.pool_limit && r.pool_used !== null;
  return (
    <section aria-label="Runtime measurements">
      <h3>Runtime measurements</h3>
      <dl className="runtime-grid">
        <div data-warning={r.worker !== "Healthy" && r.worker !== "Embedded"}>
          <dt>Worker</dt>
          <dd>{r.worker}</dd>
          <small>
            {r.heartbeat_age === null
              ? "No heartbeat"
              : r.heartbeat_age < 0
                ? "Check clock sync"
                : `Heartbeat ${r.heartbeat_age}s ago`}
          </small>
        </div>
        <div>
          <dt>API CPU</dt>
          <dd>{r.cpu_pct === null ? "Sampling…" : r.cpu_pct + "%"}</dd>
          <small>Of one CPU core</small>
        </div>
        <div>
          <dt>API memory</dt>
          <dd>{memory(r.rss_bytes)}</dd>
          <small>Resident memory</small>
        </div>
        <div data-warning={space !== null && space < 10}>
          <dt>Free disk</dt>
          <dd>{memory(r.disk_available)}</dd>
          <small>
            {space === null
              ? "Application volume"
              : `${space}% of ${memory(r.disk_total)}`}
          </small>
        </div>
        <div>
          <dt>Database probe</dt>
          <dd>{r.db_latency_ms} ms</dd>
          <small>One test query</small>
        </div>
        <div>
          <dt>API connections</dt>
          <dd>{pool ? `${r.pool_used} / ${r.pool_limit}` : "Unavailable"}</dd>
          <small>In use / pool limit</small>
        </div>
      </dl>
      <small>
        API uptime {Math.floor(r.uptime / 60)} min · Refreshes every 30s
      </small>
    </section>
  );
}

function Status() {
  const [tick, reload] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!document.hidden) reload((t) => t + 1);
    }, 30000);
    return () => window.clearInterval(timer);
  }, []);
  const { data: d, error } = useData<Health>("admin/health", tick);
  return (
    <>
      <button className="link" onClick={() => reload((t) => t + 1)}>
        Refresh health
      </button>
      {error && <p role="alert">{error}</p>}
      {d && (
        <>
          <p>
            {stamp(d.checked)} ·{" "}
            {d.overdue
              ? "Scheduled work is overdue"
              : "No overdue work detected"}
            .
          </p>
          {d.resources && <ResourcePanel r={d.resources} />}
          <h3>Recovery and scheduled work</h3>
          <p>
            Verified backup status · {d.backup.state}{" "}
            {d.backup.at && stamp(d.backup.at)}
          </p>
          {d.offsite && (
            <p>
              Off-site copy · {d.offsite.state}{" "}
              {d.offsite.at && stamp(d.offsite.at)}
            </p>
          )}
          <p>
            {d.failed_deliveries} failed notifications · {d.failed_schedules}{" "}
            failed schedules
          </p>
          {Object.entries(d.jobs).map(([k, v]) => (
            <div className="access-row" key={k}>
              <b>{k}</b>
              <span>
                {v.due} due{" "}
                {v.oldest !== null
                  ? `· Longest wait ${Math.max(0, d.checked - v.oldest)}s`
                  : ""}
              </span>
            </div>
          ))}
        </>
      )}
    </>
  );
}
export function Governance({ admin }: { admin: boolean }) {
  const [active, set] = useState("");
  return (
    <section className="ops">
      <article className="card pad access-panel">
        <div className="ops-nav">
          {[
            "Organization and teams",
            "Background jobs",
            ...(admin ? ["Platform health"] : []),
          ].map((tab) => (
            <button
              className={active === tab ? "active" : ""}
              key={tab}
              onClick={() => set(active === tab ? "" : tab)}
            >
              {tab}
            </button>
          ))}
        </div>
        {active === "Organization and teams" && <OrgPanel />}
        {active === "Background jobs" && <JobPanel />}
        {admin && active === "Platform health" && <Status />}
      </article>
    </section>
  );
}
