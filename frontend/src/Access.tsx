import { useEffect, useState, type FormEvent } from "react";
import { UsersRound, ShieldCheck } from "lucide-react";
import { api, stamp } from "./data";
import "./access.css";

type Viewer = { username: string; accepted: number | null; expires: number };
type Account = {
  username: string;
  id: number;
  role: string;
  suspended: boolean;
  project_limit: number;
  ingest_limit: number;
};
type Directory = {
  users: Account[];
  next: number | null;
  disk: { total: number; free: number; low: boolean };
  activity: { at: number; by: string; action: string }[];
};

function usePanel<T>(url: string) {
  const [result, set] = useState<{ url: string; data: T }>(),
    [error, fail] = useState(""),
    [busy, wait] = useState(false),
    [version, reload] = useState(0);
  useEffect(() => {
    let current = true;
    api<T>(url)
      .then((data) => {
        if (current) {
          set({ url, data });
          fail("");
        }
      })
      .catch((e) => {
        if (current) fail(e.message);
      });
    return () => {
      current = false;
    };
  }, [url, version]);
  async function save(path: string, body: unknown) {
    wait(true);
    fail("");
    try {
      await api(path, body);
      reload((v) => v + 1);
      return true;
    } catch (e) {
      fail((e as Error).message);
      return false;
    } finally {
      wait(false);
    }
  }
  return {
    data: result?.url === url ? result.data : undefined,
    error,
    busy,
    save,
    retry: () => reload((n) => n + 1),
  };
}

export function Sharing({ id }: { id: number }) {
  const url = "projects/" + id + "/access";
  const { data, error, busy, save, retry } = usePanel<Viewer[]>(url);
  const [name, edit] = useState("");
  return (
    <article className="card pad access-panel">
      <h2 className="flex">
        <UsersRound size={18} />
        Project access
        <button className="link" disabled={busy} onClick={retry}>
          Refresh viewers
        </button>
      </h2>
      <p>
        Invite a registered user by username. After they accept, they can view
        readings, incident notes, source details and analytics, and use Copilot.
        They can view all linked services, including future services. They
        cannot access your ingest key. To grant limited incident actions after
        acceptance, open Security Center → Organization and teams.
      </p>
      {error && (
        <p role="alert">
          {error}{" "}
          <button className="link" onClick={retry}>
            Refresh
          </button>
        </p>
      )}
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (await save(url, { username: name.trim(), action: "invite" }))
            edit("");
        }}
      >
        <label>
          Viewer username
          <input
            required
            maxLength={32}
            minLength={3}
            autoComplete="off"
            value={name}
            onChange={(e) => edit(e.target.value)}
          />
        </label>
        <button className="outline" disabled={busy || !name.trim()}>
          Invite viewer
        </button>
      </form>
      {data?.length === 0 && <p>Private · No viewers or pending invitations</p>}
      {data?.map((v) => (
        <div className="access-row" key={v.username}>
          <span>
            {v.username}
            <small>
              {v.accepted
                ? "Accepted"
                : v.expires * 1000 > Date.now()
                  ? "Pending · Expires " + stamp(v.expires)
                  : "Expired"}
            </small>
          </span>
          <button
            className="outline"
            disabled={busy}
            onClick={() =>
              save(url, { action: "revoke", username: v.username })
            }
          >
            {v.accepted ? "Revoke access" : "Remove invitation"}
          </button>
        </div>
      ))}
    </article>
  );
}

export function Administration({ username }: { username: string }) {
  const [page, move] = useState(0),
    [target, choose] = useState<Account>(),
    [action, change] = useState("role"),
    [role, assign] = useState(""),
    [password, type] = useState(""),
    [notice, tell] = useState("");
  const { data, error, busy, save, retry } = usePanel<Directory>(
    "admin/accounts?after=" + page,
  );
  function select(u?: Account) {
    choose(u);
    assign(u?.role || "");
    type("");
    change("role");
    tell("");
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!target) return;
    type("");
    const form = new FormData(e.currentTarget);
    if (
      await save("admin/accounts/" + target.id, {
        action,
        password,
        ...(action === "role" ? { role } : {}),
        ...(action === "quotas"
          ? {
              project_limit: Number(form.get("projects")),
              ingest_limit: Number(form.get("events")),
            }
          : {}),
      })
    ) {
      select();
      tell(
        action === "quotas"
          ? "Updated quotas for " + target.username + "."
          : "Updated " + target.username + " and revoked their sessions.",
      );
    }
  }
  return (
    <article className="card pad access-panel">
      <div className="access-row">
        <h2 className="flex">
          <ShieldCheck size={18} />
          Administration
        </h2>
        <button className="link" onClick={retry}>
          Refresh accounts
        </button>
      </div>
      <p>
        Manage platform accounts. Project content stays private unless an owner
        shares it.
      </p>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {data && (
        <>
          <p className={data.disk.low ? "callout" : ""}>
            {data.disk.low ? "Low storage · " : ""}Application disk ·{" "}
            {Math.round(data.disk.free / 1048576).toLocaleString()} MiB free ·{" "}
            {Math.round(100 * (1 - data.disk.free / data.disk.total))}% used
          </p>
          {data.users.map((u) => (
            <div key={u.id}>
              <div className="access-row">
                <span>
                  {u.username}
                  {u.username === username ? " (you)" : ""}
                  <small>
                    {u.role} · {u.suspended ? "Suspended" : "Active"}
                  </small>
                </span>
                {u.username !== username && (
                  <button
                    disabled={busy}
                    className="outline"
                    onClick={() => select(u)}
                  >
                    Manage {u.username}
                  </button>
                )}
              </div>
              {target?.id === u.id && (
                <form onSubmit={submit}>
                  <p>
                    Role and session changes sign this user out everywhere.
                    Quota changes preserve sessions and existing projects.
                    Suspension also blocks incoming project keys until
                    reactivation. Existing website schedules and shared views
                    continue.
                  </p>
                  <label>
                    Account action
                    <select
                      value={action}
                      onChange={(e) => change(e.target.value)}
                    >
                      <option value="role">Change role</option>
                      <option value="quotas">Change quotas</option>
                      <option value={u.suspended ? "reactivate" : "suspend"}>
                        {u.suspended ? "Reactivate" : "Suspend"}
                      </option>
                      <option value="revoke">Sign out everywhere</option>
                    </select>
                  </label>
                  {action === "quotas" && (
                    <>
                      <label>
                        Maximum services
                        <input
                          name="projects"
                          type="number"
                          min="1"
                          max="50"
                          required
                          defaultValue={u.project_limit}
                        />
                      </label>
                      <label>
                        Events per service per minute · 0 for unlimited
                        <input
                          type="number"
                          required
                          min="0"
                          max="1000000"
                          name="events"
                          defaultValue={u.ingest_limit}
                        />
                      </label>
                      <p>
                        Set a limit at least as large as the largest collector
                        batch. Duplicate retries do not count.
                      </p>
                    </>
                  )}
                  {action === "role" && (
                    <label>
                      New role
                      <select
                        value={role}
                        onChange={(e) => assign(e.target.value)}
                      >
                        {["Viewer", "Member", "Analyst", "Administrator"].map(
                          (r) => (
                            <option key={r}>{r}</option>
                          ),
                        )}
                      </select>
                    </label>
                  )}
                  <label>
                    Your administrator password
                    <input
                      required
                      minLength={12}
                      maxLength={128}
                      autoComplete="current-password"
                      type="password"
                      value={password}
                      onChange={(e) => type(e.target.value)}
                    />
                  </label>
                  <button
                    className="outline"
                    disabled={busy}
                    type="button"
                    onClick={() => select()}
                  >
                    Cancel
                  </button>
                  <button
                    className="primary"
                    disabled={busy || (action === "role" && role === u.role)}
                  >
                    Confirm change
                  </button>
                </form>
              )}
            </div>
          ))}
          {page !== 0 && (
            <button
              className="link"
              onClick={() => {
                select();
                move(0);
              }}
            >
              First page
            </button>
          )}
          {data.next !== null && (
            <button
              className="link"
              onClick={() => {
                select();
                move(data.next!);
              }}
            >
              Next accounts
            </button>
          )}
          <h3>Recent administrator actions</h3>
          {data.activity.length === 0 && <p>No account changes yet.</p>}
          {data.activity.map((a, i) => (
            <div className="access-row" key={i}>
              <span>
                {a.action}
                <small>
                  {a.by} · {stamp(a.at)}
                </small>
              </span>
            </div>
          ))}
        </>
      )}
    </article>
  );
}

export function ChangePassword({ done }: { done: () => void }) {
  const [error, fail] = useState(""),
    [busy, wait] = useState(false);
  async function update(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (form.get("new_password") !== form.get("again"))
      return fail("New passwords must match.");
    wait(true);
    fail("");
    try {
      await api("security/password", {
        password: form.get("password"),
        new_password: form.get("new_password"),
      });
      done();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <article className="card pad access-panel">
      <h2>Change password</h2>
      <p>
        Use 12–128 characters. You will need to sign in again on all devices.
      </p>
      {error && <p role="alert">{error}</p>}
      <form onSubmit={update}>
        {Object.entries({
          password: "Current password",
          new_password: "New password",
          again: "Confirm new password",
        }).map(([key, label]) => (
          <label key={key}>
            {label}
            <input
              name={key}
              type="password"
              autoComplete={
                key === "password" ? "current-password" : "new-password"
              }
              required
              minLength={12}
              maxLength={128}
            />
          </label>
        ))}
        <button className="outline" disabled={busy}>
          Change and sign out
        </button>
      </form>
    </article>
  );
}
