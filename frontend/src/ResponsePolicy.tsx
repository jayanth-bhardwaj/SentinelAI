import { useData } from "./useData";
import { useState } from "react";
import { api, stamp } from "./data";
import type { Project } from "./guides";

type Level = { minutes: number; priority: string; assignee: string };
type Config = {
  revision: number;
  team: string;
  rotation: string[];
  shift_hours: number;
  start: number;
  cooldown: number;
  levels: Level[];
  failures: number;
  denials: number;
  window: number;
  login_after: number;
};
type Settings = { policy: Config; members: string[]; on_call: string };
export function ResponsePolicy({ path }: { path: string }) {
  const [tick, reload] = useState(0);
  const { data: result, error } = useData<Settings>(
    path + "response-policy",
    tick,
  );
  return (
    <article className="card pad">
      <h2>Response policy</h2>
      {error && <p role="alert">{error}</p>}
      {result && (
        <Editor
          key={result.policy.revision}
          data={result}
          path={path}
          reload={() => reload((t) => t + 1)}
        />
      )}
      {tick > 0 && result && (
        <small>Policy version {result.policy.revision}</small>
      )}
    </article>
  );
}
function Editor({
  data,
  path,
  reload,
}: {
  data: Settings;
  path: string;
  reload: () => void;
}) {
  const [cfg, set] = useState(data.policy),
    [busy, wait] = useState(false),
    [message, tell] = useState("");
  function patch(v: Partial<Config>) {
    set((o) => ({ ...o, ...v }));
  }
  function update(index: number, changes: Partial<Level>) {
    patch({
      levels: cfg.levels.map((l, i) =>
        i === index ? { ...l, ...changes } : l,
      ),
    });
  }
  const num = (
    name:
      | "shift_hours"
      | "window"
      | "failures"
      | "denials"
      | "login_after"
      | "cooldown",
    label: string,
    min: number,
    max: number,
  ) => (
    <label>
      {label}
      <input
        required
        type="number"
        min={min}
        max={max}
        value={cfg[name]}
        onChange={(e) => patch({ [name]: Number(e.target.value) })}
      />
    </label>
  );
  return (
    <details>
      <summary>On-call rotation, escalation and security thresholds</summary>
      <p>
        On call at last refresh · {data.on_call || "No active shift"}.
        Assignments keep current access rights. Only configured service channels
        receive external alerts.
      </p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          wait(true);
          tell("");
          try {
            await api(path + "response-policy", cfg);
            reload();
          } catch (e) {
            tell((e as Error).message);
          } finally {
            wait(false);
          }
        }}
      >
        <fieldset disabled={busy}>
          <div className="ops-grid">
            <label>
              Responsible team
              <input
                value={cfg.team}
                maxLength={48}
                onChange={(e) => patch({ team: e.target.value })}
              />
            </label>
            {num("shift_hours", "Shift duration (hours)", 1, 168)}
            <label>
              Rotation starts (UTC)
              <input
                type="datetime-local"
                required={!!cfg.rotation.length}
                value={
                  cfg.start
                    ? new Date(cfg.start * 1000).toISOString().slice(0, 16)
                    : ""
                }
                onChange={(e) =>
                  patch({
                    start: e.target.value
                      ? Date.parse(e.target.value + "Z") / 1000
                      : 0,
                  })
                }
              />
            </label>
          </div>
          <h3>Rotation order</h3>
          <div className="ops-options">
            {Array.from(new Set([...cfg.rotation, ...data.members])).map(
              (m) => (
                <label key={m}>
                  <input
                    type="checkbox"
                    checked={cfg.rotation.includes(m)}
                    onChange={(e) =>
                      patch({
                        rotation: e.target.checked
                          ? [...cfg.rotation, m]
                          : cfg.rotation.filter((x) => x !== m),
                      })
                    }
                  />
                  {m}
                  {!data.members.includes(m) ? " (removed)" : ""}
                </label>
              ),
            )}
          </div>
          <small>{cfg.rotation.join(" → ") || "No automatic assignment"}</small>
          <h3>Escalation steps</h3>
          <p>
            Each wait starts after the previous step. Acknowledgement stops
            escalation. Steps override the single timer above for new incidents.
            Existing cases keep their plan.
          </p>
          {cfg.levels.map((l, i) => (
            <div className="ops-grid" key={i}>
              <label>
                Wait {i + 1} (minutes)
                <input
                  type="number"
                  min="1"
                  max="10080"
                  required
                  value={l.minutes}
                  onChange={(e) => update(i, { minutes: +e.target.value })}
                />
              </label>
              <label>
                Priority {i + 1}
                <select
                  value={l.priority}
                  onChange={(e) => update(i, { priority: e.target.value })}
                >
                  {["P1", "P2", "P3", "P4"].map((p) => (
                    <option key={p}>{p}</option>
                  ))}
                </select>
              </label>
              <label>
                Reassign at step {i + 1}
                <select
                  value={l.assignee}
                  onChange={(e) => update(i, { assignee: e.target.value })}
                >
                  <option value="">Keep current assignee</option>
                  {data.members.map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                  {l.assignee && !data.members.includes(l.assignee) && (
                    <option value={l.assignee}>Removed member</option>
                  )}
                </select>
              </label>
              <button
                type="button"
                className="link"
                onClick={() =>
                  patch({ levels: cfg.levels.filter((_, j) => i !== j) })
                }
              >
                Remove step {i + 1}
              </button>
            </div>
          ))}
          {cfg.levels.length < 4 && (
            <button
              type="button"
              className="outline"
              onClick={() =>
                patch({
                  levels: [
                    ...cfg.levels,
                    {
                      minutes: 15,
                      priority: cfg.levels.length ? "P1" : "P2",
                      assignee: "",
                    },
                  ],
                })
              }
            >
              Add escalation step
            </button>
          )}
          <h3>Detection and delivery</h3>
          <div className="ops-grid">
            {num("failures", "Sign-in failures", 2, 50)}
            {num("denials", "Access denials", 2, 50)}
            {num("login_after", "Failures before a successful sign-in", 2, 50)}
            {num("window", "Actor window (minutes)", 1, 60)}
            {num("cooldown", "Repeat warning cooldown (minutes)", 0, 1440)}
          </div>
          <p>
            Cooldown skips external delivery of repeated warnings for the same
            signal and subject. Zero disables it. Critical and escalated cases
            still alert.
          </p>
          <button className="primary" disabled={busy}>
            Save response policy
          </button>
          {message && <p role="alert">{message}</p>}
        </fieldset>
      </form>
    </details>
  );
}
type IncidentReport = {
  timeline: {
    at: number;
    event: string;
    assignee?: string;
    level?: number;
    text?: string;
    priority?: string;
  }[];
  incident: number;
  duration_seconds: number | null;
};
export function Timeline({
  id,
  pid,
  tick,
}: {
  id: number;
  pid: number;
  tick: number;
}) {
  const { data: result, error } = useData<IncidentReport>(
    "projects/" + pid + "/incidents/" + id + "/report",
    tick,
  );
  if (!result) return error ? <p role="alert">{error}</p> : null;
  return (
    <details>
      <summary>Incident timeline and report</summary>
      {result.timeline.map((entry, n) => (
        <div className="ops-line" key={n}>
          <small>{stamp(entry.at)}</small>
          <span>
            {entry.event} {entry.level} {entry.priority} {entry.assignee}{" "}
            {entry.text}
          </span>
        </div>
      ))}
      <button
        className="outline"
        onClick={() => {
          const href = URL.createObjectURL(
            new Blob([JSON.stringify(result, null, 2)], {
              type: "application/json",
            }),
          );
          const a = document.createElement("a");
          a.href = href;
          a.download = "incident-" + id + ".json";
          a.click();
          setTimeout(() => URL.revokeObjectURL(href), 1000);
        }}
      >
        Download incident report
      </button>
    </details>
  );
}

type Alert = {
  id: number;
  service: number;
  name: string;
  signal: string;
  team?: string;
  assignee?: string;
  severity: string;
  opened: number;
  patch?: string;
  due?: number;
  related: number[];
};
export function SecurityQueue({
  tick,
  services,
  open,
}: {
  tick: number;
  services: Project[];
  open: (p: Project, v: "Operations") => void;
}) {
  const { data: result, error } = useData<{
    items: Alert[];
    truncated: boolean;
  }>("dashboard/security", tick);
  const [id, select] = useState(0);
  const visible = new Map(services.map((s) => [s.id, s]));
  const items = result?.items.filter((i) => visible.has(i.service));
  return (
    <article className="card pad">
      <h2>Application security</h2>
      <p>
        Open cases across visible services. Related cases share a project and
        either an advisory or an actor alias within 15 minutes. Confirm the
        connection before acting.
      </p>
      {error && <p role="alert">{error}</p>}
      {result?.truncated && (
        <p>Showing matches from the latest 200 open security cases.</p>
      )}
      {items?.length === 0 && (
        <p>
          No matching open cases. Review event coverage before drawing
          conclusions.
        </p>
      )}
      {items?.map((i) => (
        <div key={i.id}>
          <div className="ops-line">
            <button
              className="link"
              onClick={() => select(id === i.id ? 0 : i.id)}
            >
              #{i.id} · {i.name} · {i.signal.replaceAll("_", " ")}
            </button>
            <span>
              {i.severity} · {i.team} {i.assignee || "Unassigned"} {i.patch}{" "}
              {i.due
                ? (i.due * 1000 < Date.now() ? "Overdue · " : "Due · ") +
                  stamp(i.due)
                : ""}
            </span>
            <button
              className="outline"
              onClick={() => open(visible.get(i.service)!, "Operations")}
            >
              Open service
            </button>
          </div>
          {id === i.id && (
            <>
              <p>
                {i.related.length
                  ? "Related cases #" + i.related.join(", #")
                  : "No matching case in this queue"}
              </p>
              <Timeline id={i.id} pid={i.service} tick={tick} />
            </>
          )}
        </div>
      ))}
    </article>
  );
}
