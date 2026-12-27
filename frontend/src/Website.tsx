import { useState } from "react";
import { Globe, Pause, Play, RefreshCw } from "lucide-react";
import type { Project } from "./guides";
import { stamp } from "./data";

export type Website = { url: string; authorized: boolean };
export type MonitorAction = "check" | "resume" | "pause" | "connect";
type Check = {
  received: number;
  status?: number;
  reason?: string;
  latency_ms?: number;
};
const causes: Record<string, string> = {
  dns: "DNS lookup failed",
  tls: "TLS certificate problem",
  timeout: "Request timed out",
  address: "Address blocked",
  connection: "Connection failed",
};
export const failure = (reason: string) => causes[reason] || "Check failed";

export function WebsiteFields({
  value,
  onChange,
}: {
  value: Website;
  onChange: (value: Website) => void;
}) {
  return (
    <div className="website-fields">
      <label>
        Website address
        <input
          type="text"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          maxLength={512}
          placeholder="https://your-site.example/health"
          value={value.url}
          onChange={(e) => onChange({ url: e.target.value, authorized: false })}
        />
      </label>
      {value.url.trim() && (
        <>
          <p>
            Use a public, read-only HTTPS page. Leave out credentials, query
            parameters and private links. Checks stop at redirects.
          </p>
          <label className="permission">
            <input
              type="checkbox"
              checked={value.authorized}
              onChange={(e) =>
                onChange({ ...value, authorized: e.target.checked })
              }
            />
            I have permission to check this address every minute.
          </label>
        </>
      )}
    </div>
  );
}

export function WebsitePanel({
  project,
  checks,
  now,
  busy,
  canWrite,
  onAction,
}: {
  project: Project;
  checks: Check[];
  now: number;
  busy: boolean;
  canWrite: boolean;
  onAction: (action: MonitorAction, website?: Website) => void;
}) {
  const [value, edit] = useState<Website>({ url: "", authorized: false });
  if (!project.website)
    return canWrite ? (
      <form
        className="card pad"
        onSubmit={(e) => {
          e.preventDefault();
          onAction("connect", value);
        }}
      >
        <h2>Automatic website monitoring</h2>
        <p>
          Check an HTTPS page from the SentinelAI server on its configured
          schedule while it’s running. The first result will appear in Overview.
        </p>
        <WebsiteFields value={value} onChange={edit} />
        <button className="primary" disabled={busy || !value.authorized}>
          {busy ? "Verifying…" : "Verify and connect"}
        </button>
      </form>
    ) : null;
  const last = checks[0],
    paused = project.next_check === null;
  const ok = checks.filter(
    (c) => c.status && c.status >= 200 && c.status < 300,
  ).length;
  const result = !last
    ? "Waiting for a check"
    : last.reason
      ? failure(last.reason)
      : last.status && last.status >= 400
        ? "HTTP error"
        : last.status && last.status >= 300
          ? "Redirect"
          : "Reachable";
  const pending = project.next_check != null && project.next_check <= now;
  return (
    <article className="card pad website-panel">
      <div className="between">
        <h2>
          <Globe size={18} /> Website monitoring
        </h2>
        {canWrite && (
          <div className="monitor-actions">
            {!paused && (
              <button
                className="outline"
                disabled={
                  busy ||
                  pending ||
                  project.next_check! > now + (project.interval || 60) - 15
                }
                onClick={() => onAction("check")}
              >
                <RefreshCw size={14} />
                {pending ? "Queued" : "Check now"}
              </button>
            )}
            <button
              className="outline"
              disabled={busy}
              onClick={() => onAction(paused ? "resume" : "pause")}
            >
              {paused ? <Play size={14} /> : <Pause size={14} />}
              {paused ? "Resume" : "Pause"}
            </button>
          </div>
        )}
      </div>
      <p className="target">{project.website}</p>
      <div className="check-details">
        <div>
          Last result
          <strong
            className={last?.reason || (last?.status ?? 0) >= 400 ? "bad" : ""}
          >
            {result}
            {last?.status ? " · " + last.status : ""}
          </strong>
        </div>
        <div>
          Response time
          <strong>
            {last?.latency_ms != null
              ? last.latency_ms.toLocaleString() + " ms"
              : "—"}
          </strong>
        </div>
        <div>
          Successful checks (2xx)
          <strong>
            {checks.length
              ? Number(((ok * 100) / checks.length).toFixed(1)) +
                "% · " +
                ok +
                "/" +
                checks.length
              : "—"}
          </strong>
        </div>
      </div>
      <p>
        {last ? "Last checked " + stamp(last.received) + " · " : ""}
        {paused
          ? "Paused"
          : pending
            ? "Check queued"
            : (project.interval && project.interval !== 60
                ? "Every " + project.interval / 60 + " min · Next check "
                : "Every minute · Next check ") + stamp(project.next_check!)}
      </p>
      {result === "Redirect" && (
        <p>
          We reached a redirect. Monitor its final HTTPS address in a new
          project to check that page directly.
        </p>
      )}
      {location.hostname.endsWith(".preview.chatgpt.site") && !paused && (
        <small>Checks pause when the cloud workspace sleeps.</small>
      )}
    </article>
  );
}
