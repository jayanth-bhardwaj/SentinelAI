import { metrics, signals, units } from "./inspect";
import { providerName } from "./Connectors";
import { useEffect, useRef, useState } from "react";
import {
  Bell,
  BellRing,
  CircleAlert,
  CircleCheck,
  ChevronRight,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { stamp } from "./data";
import type { Project } from "./guides";
import "./incidents.css";

const labels = {
  failures: "Failed check or error",
  latency_ms: "High latency",
  cpu_pct: "High CPU usage",
  memory_pct: "High memory usage",
  db_pct: "High database connection usage",
  disk_pct: "High disk usage",
  net_rx_bytes_s: "High incoming traffic",
  net_tx_bytes_s: "High outgoing traffic",
  value: "Custom threshold reached",
};
type RuleSignal = keyof typeof labels;
const extras = {
  silence: "Reporting interrupted",
  dependency: "Dependency advisory",
  auth_failure: "Repeated sign-in failures",
  access_denied: "Repeated access denials",
  zone_change: "Sign-in zone changed",
  privilege_change: "Privilege changed",
  policy_violation: "Policy violation",
  login_after_failures: "Sign-in after failures",
};
type Signal = RuleSignal | keyof typeof extras;
const special = (i: Alert) => i.signal in extras;
const unit = (s: Signal) => (s in units ? units[s as keyof typeof units] : "");

export type Rules = { failures: boolean; consecutive: number } & Record<
  Exclude<RuleSignal, "failures">,
  number | null
>;
export type Alert = {
  id: number;
  project_id: number;
  project: string;
  origin: string;
  signal: Signal;
  opened: number;
  acknowledged: number | null;
  ended: number | null;
  status: "Open" | "Acknowledged" | "Recovered" | "Dismissed" | "Resolved";
  unread: boolean;
  muted?: boolean;
  triage?: { priority?: string; assignee?: string; escalated?: number };
  severity: "Critical" | "Warning";
  hits: number;
};
type Sample = { at: number; value: string | number; reading: number };
export type Incident = Alert & {
  evidence: {
    threshold: number | boolean;
    trigger: number;
    first: Sample;
    samples?: Sample[];
    healthy?: Sample;
    latest: Sample;
    recovery?: Sample;
  };
  notes: { at: number; text: string; by?: string }[];
};
const title = (i: Alert) => ({ ...labels, ...extras })[i.signal] || i.signal;
const source = (i: Alert) => providerName(i.origin);
const guidance: Record<RuleSignal, string> = {
  failures:
    "Compare the HTTP status or error with recent changes and service logs. Check whether the endpoint still accepts requests.",
  latency_ms:
    "Compare recent response times with deployment times and upstream service latency. Check whether slow responses also have errors.",
  cpu_pct:
    "Compare CPU use with incoming work and running processes on the reporting host.",
  memory_pct:
    "Check whether memory use keeps growing across deployments or returns to normal after a traffic peak.",
  db_pct:
    "Check session counts, connection pool limits and long-running transactions.",
  disk_pct:
    "Review free space, backup growth and log retention on the monitored volume.",
  net_rx_bytes_s:
    "Compare inbound traffic with request counts and scheduled downloads.",
  net_tx_bytes_s:
    "Check whether exports or backups explain the outbound traffic.",
  value:
    "Check the metric’s units and compare the reading with the normal range for this time of day.",
};
const active = (i: Alert) => i.ended === null;
const eventKey = (i: Alert) =>
  i.id + "-" + (i.ended ?? i.triage?.escalated ?? "open");

export function useNotifications(items: Alert[]) {
  const [desktop, toggle] = useState(false),
    [message, notify] = useState(""),
    [toast, setToast] = useState<Alert>();
  const previous = useRef(new Set(items.map(eventKey)));
  async function enable() {
    if (desktop) {
      toggle(false);
      return;
    }
    try {
      if (
        !("Notification" in window) ||
        (await Notification.requestPermission()) !== "granted"
      )
        throw Error();
      toggle(true);
      notify("");
    } catch {
      notify(
        "Desktop notifications are unavailable here. Your inbox still receives alerts.",
      );
    }
  }
  useEffect(() => {
    const fresh = items.filter(
      (i) => !i.muted && i.unread && !previous.current.has(eventKey(i)),
    );
    previous.current = new Set(items.map(eventKey));
    if (!fresh.length) return;
    const latest = fresh.sort(
      (a, b) => (b.ended ?? b.opened) - (a.ended ?? a.opened),
    )[0];
    setToast(latest);
    if (desktop) {
      try {
        new Notification("SentinelAI · " + latest.status, {
          body:
            latest.project +
            " · " +
            title(latest) +
            (fresh.length > 1 ? " + " + (fresh.length - 1) + " more" : ""),
          tag: "sentinel-" + eventKey(latest),
        });
      } catch {
        toggle(false);
        notify("Desktop notifications are unavailable in this browser.");
      }
    }
  }, [items, desktop]);
  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(undefined), 8000);
    return () => clearTimeout(id);
  }, [toast]);
  return { desktop, enable, message, toast, hide: () => setToast(undefined) };
}

function Badge({ item: i }: { item: Alert }) {
  return (
    <span className={"incident-state " + (active(i) ? i.severity : i.status)}>
      {active(i) ? (
        <CircleAlert size={14} />
      ) : i.status === "Recovered" ? (
        <CircleCheck size={14} />
      ) : null}
      {i.status}
    </span>
  );
}

export function AlertInbox({
  items,
  open,
  notifications,
}: {
  items: Alert[];
  open: (item: Alert) => void;
  notifications: ReturnType<typeof useNotifications>;
}) {
  const [filter, select] = useState("All");
  const filtered = items.filter(
    (i) =>
      filter === "All" ||
      (filter === "Active"
        ? active(i)
        : filter === "Unread"
          ? i.unread
          : !active(i)),
  );
  return (
    <section className="incident-area">
      <div className="between heading">
        <div>
          <h1>Alert inbox</h1>
          <p>
            {items.filter(active).length} active ·{" "}
            {items.filter((i) => i.unread).length} unread across your projects
          </p>
        </div>
        <button className="outline" onClick={notifications.enable}>
          <Bell size={15} />
          {notifications.desktop
            ? "Disable desktop alerts"
            : "Enable desktop alerts"}
        </button>
      </div>
      <p>
        {notifications.message ||
          "Desktop alerts work while this tab is running and your browser permits notifications."}
      </p>
      <div className="incident-filter">
        {["All", "Active", "Unread", "History"].map((f) => (
          <button key={f} aria-pressed={filter === f} onClick={() => select(f)}>
            {f}
          </button>
        ))}
      </div>
      <article className="card alert-list">
        {!filtered.length && (
          <div className="empty">
            <BellRing size={25} />
            <h2>{items.length ? "No matching alerts" : "No alerts yet"}</h2>
            <p>
              Open a project’s Incidents tab to configure rules for live
              readings.
            </p>
          </div>
        )}
        {filtered.map((i) => (
          <button key={i.id} onClick={() => open(i)}>
            <Badge item={i} />
            <div>
              <strong>
                {i.unread && (
                  <span className="unread-dot" aria-label="Unread" />
                )}
                {title(i)}
              </strong>
              <p>
                {i.project} · {source(i)} · #{i.id}
              </p>
            </div>
            <small>{stamp(i.ended ?? i.opened)}</small>
            <ChevronRight size={16} />
          </button>
        ))}
      </article>
      <p>
        All active incidents and the 50 most recent closures. Select an alert to
        review the evidence in its project.
      </p>
    </section>
  );
}

type Save = (path: string, data: unknown, done?: () => void) => void;
function RuleEditor({
  project,
  rules,
  save,
  busy,
  close,
}: {
  project: Project;
  rules: Rules;
  save: Save;
  busy: boolean;
  close: () => void;
}) {
  const [draft, set] = useState(rules);
  return (
    <form
      className="card pad incident-rules"
      onSubmit={(e) => {
        e.preventDefault();
        save("rules", draft, close);
      }}
    >
      <div className="between">
        <h2>Alert rules</h2>
        <button type="button" aria-label="Close rules" onClick={close}>
          <X size={17} />
        </button>
      </div>
      <p>
        Use live website checks and API readings. Leave a numeric field empty to
        disable that rule. Existing incidents keep their original thresholds.
      </p>
      <label className="rule-check">
        <input
          type="checkbox"
          checked={draft.failures}
          onChange={(e) => set({ ...draft, failures: e.target.checked })}
        />
        HTTP 400 and above, failed checks, error or critical events
      </label>
      <div className="rule-grid">
        {metrics.map((k) => (
          <label key={k}>
            {k === "value" ? project.metric_name + " (custom)" : signals[k]}
            <input
              type="number"
              placeholder="Off"
              min={k === "value" ? -1e15 : 0.000001}
              max={
                k === "value" || k.startsWith("net_")
                  ? 1e15
                  : k === "latency_ms"
                    ? 86400000
                    : 100
              }
              step="any"
              value={draft[k] ?? ""}
              onChange={(e) =>
                set({
                  ...draft,
                  [k]: e.target.value === "" ? null : e.target.valueAsNumber,
                })
              }
            />
          </label>
        ))}
        <label>
          Consecutive breaches
          <select
            value={draft.consecutive}
            onChange={(e) =>
              set({ ...draft, consecutive: Number(e.target.value) })
            }
          >
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
      </div>
      <p>
        Values at or above the limit count as breaches. Two healthy readings
        from the same source verify recovery. Imports never trigger alerts.
      </p>
      <div className="actions">
        <button className="outline" type="button" onClick={close}>
          Cancel
        </button>
        <button className="primary" disabled={busy}>
          Save rules
        </button>
      </div>
    </form>
  );
}

function Details({
  item: i,
  canWrite,
  busy,
  save,
  project,
}: {
  item: Incident;
  canWrite: boolean;
  busy: boolean;
  save: Save;
  project: Project;
}) {
  const [note, edit] = useState(""),
    [dismissing, confirm] = useState(false);
  const { first, latest, threshold, trigger, recovery } = i.evidence;
  const action = (name: string) =>
    save(
      "incidents/" + i.id,
      { action: name, note: name === "dismiss" || name === "note" ? note : "" },
      () => {
        if (name === "note" || name === "dismiss") edit("");
        confirm(false);
      },
    );
  const sample = (s: Sample) =>
    String(s.value) +
    unit(i.signal) +
    (s.reading ? " · Reading #" + s.reading : "");
  const events = [
    ...(i.evidence.samples || []).slice(0, -1).map((s) => ({
      at: s.at,
      text: (special(i) ? "Evidence · " : "Threshold breach · ") + sample(s),
    })),
    {
      at: i.opened,
      text: special(i)
        ? "Opened · " + sample(latest)
        : "Opened after " +
          trigger +
          " consecutive breach" +
          (trigger === 1 ? "" : "es") +
          " · " +
          sample(first),
    },
    ...(i.acknowledged
      ? [{ at: i.acknowledged, text: "Acknowledged by project owner" }]
      : []),
    ...(latest.reading === first.reading
      ? []
      : [{ at: latest.at, text: "Latest breach · " + sample(latest) }]),
    ...i.notes.map((n) => ({
      ...n,
      text: (n.by || "Owner") + " note · " + n.text,
    })),
    ...(i.evidence.healthy
      ? [
          {
            at: i.evidence.healthy.at,
            text: "First healthy reading · " + sample(i.evidence.healthy),
          },
        ]
      : []),
    ...(i.ended
      ? [
          {
            at: i.ended,
            text: recovery
              ? (special(i)
                  ? "Reporting resumed · "
                  : "Recovered after two healthy readings · ") +
                sample(recovery)
              : i.status === "Resolved"
                ? "Resolved by owner · See Operations for the report"
                : "Dismissed without verified recovery",
          },
        ]
      : []),
  ].sort((a, b) => a.at - b.at);
  return (
    <div className="incident-details">
      <div className="between">
        <p>
          {i.severity} · {i.hits} breach{i.hits === 1 ? "" : "es"} ·{" "}
          {special(i)
            ? title(i)
            : i.signal === "failures"
              ? "HTTP or event failure"
              : (i.signal === "value" ? project.metric_name : title(i)) +
                " ≥ " +
                threshold +
                unit(i.signal)}
        </p>
        <div className="incident-tools">
          {canWrite && i.unread && (
            <button
              className="link"
              disabled={busy}
              onClick={() => action("read")}
            >
              Mark read
            </button>
          )}
          {(canWrite || project.permission === "responder") &&
            i.status === "Open" && (
              <button
                className="primary"
                disabled={busy}
                onClick={() => action("acknowledge")}
              >
                Acknowledge
              </button>
            )}
        </div>
      </div>
      {active(i) && (
        <p className="investigation-tip">
          {special(i)
            ? "Review the case in Operations → Response for triage and resolution."
            : guidance[i.signal as RuleSignal]}
        </p>
      )}
      <ol>
        {events.map((e, n) => (
          <li key={n}>
            <small>{stamp(e.at)}</small>
            {e.text}
          </li>
        ))}
      </ol>
      {(canWrite ||
        project.permission === "responder" ||
        project.permission === "contributor") && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            action(dismissing ? "dismiss" : "note");
          }}
        >
          <label>
            {dismissing ? "Reason for dismissal" : "Investigation note"}
            <input
              value={note}
              maxLength={500}
              required
              placeholder="Keep credentials and personal data out of notes"
              onChange={(e) => edit(e.target.value)}
            />
          </label>
          {dismissing && (
            <p>
              Dismissal ends tracking without claiming recovery. A new series of
              breaches can trigger another incident.
            </p>
          )}
          <div className="incident-tools">
            {canWrite &&
              active(i) &&
              !["security", "advisory", "monitor"].includes(i.origin) && (
                <button
                  type="button"
                  className="link"
                  disabled={busy}
                  onClick={() => confirm(!dismissing)}
                >
                  {dismissing ? "Cancel" : "Dismiss incident"}
                </button>
              )}
            <button className="outline" disabled={busy || !note.trim()}>
              {dismissing ? "Confirm dismissal" : "Add note"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export function Incidents({
  investigate,
  project,
  rules,
  items,
  initial,
  canWrite,
  busy,
  save,
}: {
  project: Project;
  investigate: (id: number) => void;
  rules: Rules;
  items: Incident[];
  initial?: number;
  canWrite: boolean;
  busy: boolean;
  save: Save;
}) {
  const [selected, select] = useState(initial),
    [editing, configure] = useState(false);
  const enabled =
    Number(rules.failures) +
    metrics.map((k) => rules[k]).filter((v) => v != null).length;
  const activeCount = items.filter(active).length;
  const sorted = initial
    ? [...items].sort(
        (a, b) => Number(b.id === initial) - Number(a.id === initial),
      )
    : items;
  return (
    <section className="incident-area">
      <div className="between heading">
        <div>
          <h2>
            {activeCount} active incident{activeCount === 1 ? "" : "s"}
          </h2>
          <p>
            {enabled} rule{enabled === 1 ? "" : "s"} enabled · Trigger after{" "}
            {rules.consecutive} consecutive breach
            {rules.consecutive === 1 ? "" : "es"} · Recover after 2 healthy
            readings
          </p>
        </div>
        {canWrite && !editing && (
          <button className="outline" onClick={() => configure(true)}>
            <SlidersHorizontal size={15} />
            Edit rules
          </button>
        )}
      </div>
      {editing && (
        <RuleEditor
          project={project}
          rules={rules}
          busy={busy}
          save={save}
          close={() => configure(false)}
        />
      )}
      {!items.length && (
        <article className="card pad empty">
          <CircleCheck size={23} />
          <h2>No incidents recorded</h2>
          <p>
            Rules apply to new website checks and API readings. Imported files
            stay historical.
          </p>
        </article>
      )}
      {sorted.map((i) => (
        <article className="card alert-list" key={i.id}>
          <button
            aria-expanded={selected === i.id}
            onClick={() => select(selected === i.id ? undefined : i.id)}
          >
            <Badge item={i} />
            <div>
              <strong>
                {i.unread && <span className="unread-dot" />}
                {title(i)}
              </strong>
              <p>
                #{i.id} · {source(i)} · {i.severity} {i.triage?.priority}{" "}
                {i.triage?.assignee}
              </p>
            </div>
            <small>{stamp(i.ended ?? i.opened)}</small>
            <ChevronRight size={16} />
          </button>
          {selected === i.id && (
            <>
              {!special(i) && (
                <div className="copilot-link">
                  <button className="link" onClick={() => investigate(i.id)}>
                    Investigate with Copilot <ChevronRight size={14} />
                  </button>
                </div>
              )}
              <Details
                item={i}
                canWrite={canWrite}
                busy={busy}
                save={save}
                project={project}
              />
            </>
          )}
        </article>
      ))}
      {!!items.length && (
        <p>Showing all active incidents and up to 100 recent closures.</p>
      )}
    </section>
  );
}
