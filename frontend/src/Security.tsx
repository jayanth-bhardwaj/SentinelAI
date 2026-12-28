import { useEffect, useState } from "react";
import { ShieldCheck, KeyRound, ArrowRight } from "lucide-react";
import { api, stamp } from "./data";
import type { Project } from "./guides";
type SecuritySummary = {
  other_sessions: number[];
  devices: {
    id: string | null;
    label: string;
    started: number | null;
    expires: number;
  }[];
  failures_day: number;
  failures_10m: number;
  latest_failure: number | null;
  activity: { at: number; action: string; id: number }[];
};
export function Security({
  projects,
  open,
  refreshAt,
}: {
  projects: Project[];
  open: (p: Project) => void;
  refreshAt: number;
}) {
  const [summary, set] = useState<SecuritySummary>(),
    [confirm, ask] = useState(false),
    [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [notice, tell] = useState(""),
    [version, reload] = useState(0);
  const keys = projects.filter((p) => p.key_active);
  useEffect(() => {
    let current = true;
    api<SecuritySummary>("security")
      .then((s) => {
        if (current) {
          set(s);
          fail("");
        }
      })
      .catch((e) => {
        if (current) fail(e.message);
      });
    return () => {
      current = false;
    };
  }, [refreshAt, version]);
  async function signOut(id: string) {
    wait(true);
    fail("");
    tell("");
    try {
      await api("security/devices/" + id + "/revoke", {});
      tell("Device signed out.");
      reload((v) => v + 1);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  async function revoke() {
    wait(true);
    ask(false);
    try {
      const r = await api<{ revoked: number }>("security/revoke", {});
      tell("Other sessions revoked · " + r.revoked);
      reload((v) => v + 1);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <section className="security">
      <div className="heading">
        <h1>Security Center</h1>
        <p>
          Sign-in activity, sessions and access keys for your SentinelAI
          account.
        </p>
      </div>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {summary && (
        <>
          {summary.failures_10m >= 3 && (
            <div role="alert" className="callout">
              <strong>Repeated sign-in failures</strong>
              <p>
                {summary.failures_10m} failed attempts in ten minutes. Review
                recent activity and revoke other sessions if you don’t recognize
                them.
              </p>
            </div>
          )}
          <div className="realcards">
            <div className="card">
              <span>Failed sign-ins · 24h</span>
              <strong>{summary.failures_day}</strong>
            </div>
            <div className="card">
              <span>Other active sessions</span>
              <strong>{summary.other_sessions.length}</strong>
            </div>
            <div className="card">
              <span>Active project keys</span>
              <strong>{keys.length}</strong>
            </div>
          </div>
          <article className="card pad">
            <h2 className="flex">
              <ShieldCheck size={18} />
              Session access
            </h2>
            <p>
              Last failed sign-in ·{" "}
              {summary.latest_failure
                ? stamp(summary.latest_failure)
                : "None in the last 24 hours"}
            </p>
            {summary.devices?.map((device, i) => (
              <div className="access-row" key={device.id || i}>
                <span>
                  {device.label}
                  <small style={{ display: "block" }}>
                    {device.started
                      ? "Signed in " + stamp(device.started) + " · "
                      : ""}
                    Expires {stamp(device.expires)}
                  </small>
                </span>
                {device.id && (
                  <button
                    className="outline"
                    disabled={busy}
                    onClick={() => void signOut(device.id!)}
                  >
                    Sign out device
                  </button>
                )}
              </div>
            ))}
            {!!summary.other_sessions.length && (
              <>
                <p>
                  {confirm
                    ? "This will sign out every other current session. Your current session stays active."
                    : "You can sign out other sessions without affecting your project keys."}
                </p>
                <div className="flex">
                  {confirm && (
                    <button className="outline" onClick={() => ask(false)}>
                      Cancel
                    </button>
                  )}
                  <button
                    className="outline stop"
                    disabled={busy}
                    onClick={() => (confirm ? revoke() : ask(true))}
                  >
                    {confirm ? "Confirm sign out" : "Sign out other sessions"}
                  </button>
                </div>
              </>
            )}
          </article>
          <article className="card pad">
            <h2 className="flex">
              <KeyRound size={18} />
              Project keys
            </h2>
            <p>
              {keys.length
                ? "Open a project to replace or revoke its key."
                : "No active ingest keys."}
            </p>
            {keys.map((p) => (
              <button className="link" key={p.id} onClick={() => open(p)}>
                {p.name}
                <ArrowRight size={14} />
              </button>
            ))}
          </article>
          <article className="card history">
            <h2>Recent account activity</h2>
            {summary.activity.map((e) => (
              <div key={e.id} className="audit">
                <ShieldCheck size={16} />
                {e.action}
                <small>{stamp(e.at)}</small>
              </div>
            ))}
          </article>
        </>
      )}
    </section>
  );
}
