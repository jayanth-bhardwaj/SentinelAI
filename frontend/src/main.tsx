import {
  useState,
  useEffect,
  useRef,
  type FormEvent,
  type ReactNode,
} from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  Server,
  Activity,
  FlaskConical,
  ScrollText,
  PanelLeft,
  LogIn,
  LogOut,
  Play,
  Clock3,
  ChevronDown,
  ChevronRight,
  Cloud,
  RefreshCw,
  Square,
  Search,
  X,
  ShieldCheck,
  Waypoints,
  CreditCard,
  KeyRound,
  Package,
  Users,
  Database,
  BookOpen,
  Menu,
  ArrowRight,
  Check,
} from "lucide-react";
import "@fontsource-variable/inter";
import "@fontsource/ibm-plex-mono/400.css";
import { Cards, Chart, Health } from "./Charts";
import {
  api,
  loadWorkspace,
  directSignIn,
  sessionRejected,
  signIn,
  showSignIn,
  forgetSession,
  utc,
  stamp,
  type Service,
  type Workspace,
} from "./data";
import "./style.css";

const nav = [
  ["Overview", LayoutDashboard],
  ["Services", Server],
  ["Live metrics", Activity],
  ["Simulations", FlaskConical],
  ["Audit log", ScrollText],
] as const;
const icons = [Waypoints, CreditCard, KeyRound, Package, Users, Database];
const scenarios = [
  [
    "High API traffic",
    "Increase requests sixfold and raise CPU usage, latency and errors.",
  ],
  ["CPU overload", "Raise CPU usage to 98% and slow down responses."],
  ["Memory pressure", "Increase memory usage to 97% and slow down responses."],
  [
    "Database slowdown",
    "Simulate a slow database dependency with 2,150 ms response time.",
  ],
  [
    "Service outage",
    "Stop serving requests and fail all simulated health checks.",
  ],
  ["API errors", "Raise the error rate to 24.5% of requests."],
];
function Brand() {
  return (
    <div className="brand">
      <svg
        width="32"
        height="36"
        viewBox="0 0 32 36"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.5"
        strokeLinejoin="round"
        strokeLinecap="round"
      >
        <path d="M16 2 29 7v10q0 10-13 17Q3 27 3 17V7Z" />
        <path d="M3 18h7l4-8 4 14 3-7h8" />
      </svg>
      <span>
        Sentinel<b>AI</b>
      </span>
    </div>
  );
}
function Modal({
  title,
  children,
  close,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      onCancel={close}
      aria-label={title}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="modal">
        <div className="between">
          <h2>{title}</h2>
          <button aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
function SignIn({
  done,
  notice,
}: {
  done: (workspace: Workspace) => void;
  notice: string;
}) {
  const [register, toggle] = useState(false),
    [error, setError] = useState(""),
    [busy, working] = useState(false);
  async function submit(e?: FormEvent<HTMLFormElement>) {
    e?.preventDefault();
    working(true);
    try {
      done(
        await signIn(
          e ? (register ? "register" : "login") : "demo",
          e ? Object.fromEntries(new FormData(e.currentTarget)) : {},
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      working(false);
    }
  }
  return (
    <main className="auth">
      <section className="card">
        <Brand />
        <h1>{register ? "Create an account" : "Sign in"}</h1>
        <p>
          {register
            ? "New accounts have Viewer access. Use the demo to run simulations."
            : "Access your SentinelAI workspace."}
        </p>
        <form onSubmit={submit}>
          <label>
            Username
            <input
              required
              name="username"
              autoComplete="username"
              pattern="[A-Za-z0-9_.\-]{3,32}"
              title="3–32 letters, numbers, underscores, dots or hyphens"
            />
          </label>
          <label>
            Password
            <input
              required
              name="password"
              type="password"
              minLength={12}
              maxLength={128}
              placeholder="At least 12 characters"
              autoComplete={register ? "new-password" : "current-password"}
            />
          </label>
          {(error || notice) && <p role="alert">{error || notice}</p>}
          <button disabled={busy} className="primary">
            {register ? "Create account" : "Sign in"}
            <ArrowRight size={16} />
          </button>
        </form>
        <button
          className="link"
          onClick={() => {
            toggle(!register);
            setError("");
          }}
        >
          {register ? "Back to sign in" : "Create an account"}
        </button>
        <button className="outline" disabled={busy} onClick={() => submit()}>
          <FlaskConical size={17} />
          Explore demo workspace
        </button>
      </section>
    </main>
  );
}
function Status({ value }: { value: string }) {
  return (
    <span className={"status " + value}>
      <i />
      {value}
    </span>
  );
}
function Bar({ value }: { value: number }) {
  return (
    <div className="bar">
      <div>
        <div
          style={{
            width: value + "%",
            background: value >= 90 ? "#ffaf6a" : undefined,
          }}
        />
      </div>
      {value}%
    </div>
  );
}
function Details({ service: s }: { service: Service }) {
  return (
    <div className="details">
      {[
        ["Health", <Status value={s.status} />],
        ["Request rate", s.rps + " req/s"],
        [
          "Avg. latency",
          s.latency === null ? "Unavailable" : s.latency + " ms",
        ],
        ["Error rate", s.error + "%"],
        ["CPU usage", s.cpu + "%"],
        ["Memory usage", s.memory + "%"],
      ].map(([key, value]) => (
        <div key={String(key)} className="between">
          <span>{key}</span>
          {value}
        </div>
      ))}
    </div>
  );
}

function Dashboard({
  initial,
  leave,
}: {
  initial: Workspace;
  leave: (expired?: boolean) => void;
}) {
  const [page, view] = useState(0),
    [menu, expand] = useState(false),
    [compact, collapse] = useState(false);
  const [modal, open] = useState(""),
    [scenario, choose] = useState(0),
    [name, select] = useState("Payment API");
  const [minutes, range] = useState(15),
    [data, set] = useState(initial),
    [filter, search] = useState("");
  const [error, fail] = useState(""),
    [problem, warn] = useState(""),
    [busy, working] = useState(false);
  const [fetching, loading] = useState(false);
  const serial = useRef(0);
  const pending = useRef(false);
  const user = data.profile;
  const active = data?.runs.find((x) => !x.stopped);
  const service = data?.services.find((s) => s.service === name);
  const allowed = user.role !== "Viewer";
  async function refresh() {
    const id = ++serial.current;
    pending.current = true;
    loading(true);
    try {
      const next = await loadWorkspace(minutes);
      if (id === serial.current) {
        if (
          next.profile.username !== user.username ||
          next.profile.demo !== user.demo
        ) {
          leave(true);
          return;
        }
        set(next);
        fail("");
      }
    } catch (e) {
      if (id === serial.current) {
        if (sessionRejected(e)) leave(true);
        else fail("Live updates interrupted. Retry to refresh the readings.");
      }
    } finally {
      if (id === serial.current) {
        pending.current = false;
        loading(false);
      }
    }
  }
  const previousRange = useRef(minutes);
  useEffect(() => {
    if (previousRange.current !== minutes) refresh();
    previousRange.current = minutes;
    const timer = setInterval(() => {
      if (!pending.current) refresh();
    }, 5000);
    return () => {
      clearInterval(timer);
      serial.current++;
    };
  }, [minutes]);
  function go(i: number) {
    view(i);
    expand(false);
    search("");
    open("");
    window.scrollTo(0, 0);
  }
  function show(value: string) {
    warn("");
    open(value);
  }
  async function command(path: string, body = {}) {
    working(true);
    warn("");
    try {
      await api(path, body);
      if (path === "logout") {
        leave();
        return;
      }
      open("");
      await refresh();
    } catch (e) {
      warn((e as Error).message);
      await refresh();
    } finally {
      working(false);
    }
  }
  function action() {
    if (!allowed) return null;
    return active ? (
      <button className="outline stop" onClick={() => show("Stop simulation")}>
        <Square size={14} />
        Stop simulation
      </button>
    ) : (
      <button className="primary" onClick={() => show("Run simulation")}>
        <Play size={16} fill="currentColor" />
        Run simulation
      </button>
    );
  }
  const matches = (text: string) =>
    text.toLowerCase().includes(filter.toLowerCase().trim());
  const rows =
    data?.services.filter((s) => matches(s.service + " " + s.status)) || [];
  const audit = page === 4;
  return (
    <div
      className={
        "shell " + (menu ? "expanded " : "") + (compact ? "compact" : "")
      }
    >
      {menu && (
        <button
          className="shade"
          aria-label="Dismiss menu"
          onClick={() => expand(false)}
        />
      )}
      <aside>
        <Brand />
        <nav>
          {nav.map(([title, Icon], i) => (
            <div key={title}>
              {(i === 0 || i === 3) && (
                <h3>{i === 0 ? "Monitoring" : "Operations"}</h3>
              )}
              <button
                className={page === i ? "selected" : ""}
                onClick={() => go(i)}
                title={title}
              >
                <Icon size={18} />
                <span>{title}</span>
                {i === 3 && active && <i />}
              </button>
            </div>
          ))}
        </nav>
        <div className="spacer" />
        <div className="sidebarBottom">
          <button
            title="Quick guide"
            onClick={() => {
              expand(false);
              show("Quick guide");
            }}
          >
            <BookOpen size={18} />
            <span>Quick guide</span>
          </button>
        </div>
        <button
          className="account"
          title="Account"
          onClick={() => {
            expand(false);
            show("Account");
          }}
        >
          <strong>
            {user.demo ? "DA" : user.username.slice(0, 2).toUpperCase()}
          </strong>
          <span>
            {user.username}
            <small>{user.demo ? "Demo workspace" : user.role}</small>
          </span>
          <ChevronRight size={16} />
        </button>
      </aside>
      <section className="workspace">
        <header>
          <div className="flex">
            <button
              className="desktop"
              aria-label="Toggle sidebar"
              onClick={() => collapse(!compact)}
            >
              <PanelLeft size={18} />
            </button>
            <button
              className="mobile"
              aria-label="Open menu"
              onClick={() => expand(true)}
            >
              <Menu />
            </button>
            <div className="divider" />
            <Cloud size={18} />
            <span>Simulation lab</span>
            <ChevronRight size={14} />
            <b>{nav[page][0]}</b>
          </div>
          <div className="flex">
            <span className={"live " + (error ? "stale" : "")}>
              <i />
              {error ? "Stale" : data ? "Live" : "Connecting"}
            </span>
            <span className="utc">{data && utc(data.at) + " UTC"}</span>
            <div className="divider" />
            <button
              disabled={fetching}
              aria-label="Refresh data"
              title="Refresh data"
              onClick={refresh}
            >
              <RefreshCw size={16} className={fetching ? "spin" : ""} />
            </button>
          </div>
        </header>
        <main>
          <div className="heading between">
            <h1>{page === 0 ? "System overview" : nav[page][0]}</h1>
            <div className="controls">
              {(page === 0 || page === 2) && (
                <label className="time">
                  <Clock3 size={16} />
                  Last {minutes === 60 ? "hour" : minutes + " min"}
                  <ChevronDown size={15} />
                  <select
                    aria-label="Time range"
                    value={minutes}
                    onChange={(e) => range(+e.target.value)}
                  >
                    {[5, 15, 30, 60].map((n) => (
                      <option key={n} value={n}>
                        Last {n} minutes
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {!audit && action()}
            </div>
          </div>
          {error && (
            <p role="alert">
              {error} <button onClick={refresh}>Retry</button>
            </p>
          )}
          {active && (
            <div className="notice">
              <Activity size={17} />
              Simulation active · {active.scenario} on {active.service}
            </div>
          )}
          {data ? (
            <>
              {(page === 0 || page === 2) && (
                <>
                  <Cards data={data.series} minutes={minutes} />
                  <div className="charts">
                    <Chart data={data.series} />
                    <Health services={data.services} go={() => go(1)} />
                  </div>
                </>
              )}
              {page === 2 && (
                <article className="card history">
                  <h2>Metric samples · UTC</h2>
                  <div className="scroll">
                    <table>
                      <thead>
                        <tr>
                          {[
                            "Time",
                            "Requests/s",
                            "Avg. latency",
                            "Error rate",
                            "CPU",
                            "Inbound",
                            "Outbound",
                          ].map((k) => (
                            <th key={k}>{k}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {data.series
                          .slice()
                          .reverse()
                          .map((s) => (
                            <tr key={s.at}>
                              <td>{utc(s.at)}</td>
                              <td>{s.rps}</td>
                              <td>{s.latency} ms</td>
                              <td>{s.error}%</td>
                              <td>{s.cpu}%</td>
                              <td>{s.inbound} MB/s</td>
                              <td>{s.outbound} MB/s</td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  </div>
                </article>
              )}
              {page < 2 && (
                <article className="card serviceTable">
                  <div className="between">
                    <h2>
                      Services <span className="count">{rows.length}</span>
                    </h2>
                    <label className="search">
                      <Search size={15} />
                      <input
                        aria-label="Search services"
                        placeholder="Search services..."
                        value={filter}
                        onChange={(e) => search(e.target.value)}
                      />
                    </label>
                  </div>
                  <div className="scroll">
                    <table>
                      <thead>
                        <tr>
                          {[
                            "Service name",
                            "Status",
                            "Requests/s",
                            "Avg. latency",
                            "Error rate",
                            "CPU",
                            "Memory",
                            "",
                          ].map((x) => (
                            <th key={x}>{x}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((s) => {
                          const index = data.services.indexOf(s),
                            Icon = icons[index];
                          const detail = () => {
                            select(s.service);
                            show("Service details");
                          };
                          return (
                            <tr key={s.service} onClick={detail}>
                              <td>
                                <button onClick={detail}>
                                  <span className={"svc c" + index}>
                                    <Icon size={16} />
                                  </span>
                                  {s.service}
                                </button>
                              </td>
                              <td>
                                <Status value={s.status} />
                              </td>
                              <td>{s.rps.toLocaleString()}</td>
                              <td>
                                {s.latency === null ? "—" : s.latency + " ms"}
                              </td>
                              <td>{s.error.toFixed(2)}%</td>
                              <td>
                                <Bar value={s.cpu} />
                              </td>
                              <td>
                                <Bar value={s.memory} />
                              </td>
                              <td>
                                <ChevronRight size={16} />
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {!rows.length && (
                    <p className="empty">No matching services.</p>
                  )}
                </article>
              )}
              {page === 3 && (
                <article className="card history">
                  <h2>Simulation history</h2>
                  {!data.runs.length && (
                    <div className="empty">
                      <FlaskConical size={30} />
                      <h2>No simulations yet</h2>
                      <p>
                        {allowed
                          ? "Run a scenario to see how it affects your services."
                          : "Use the demo workspace to run scenarios."}
                      </p>
                    </div>
                  )}
                  {data.runs.map((r) => (
                    <details key={r.id}>
                      <summary>
                        #{r.id} · {r.scenario} · {r.service} —{" "}
                        {r.stopped ? "Stopped" : "Active"}
                        <small>{stamp(r.started)}</small>
                      </summary>
                      <h2>Initial readings</h2>
                      <Details service={r.evidence} />
                      {r.recovery && r.stopped && (
                        <>
                          <h2>After stop · {stamp(r.stopped)}</h2>
                          <Details service={r.recovery} />
                        </>
                      )}
                    </details>
                  ))}
                </article>
              )}
              {audit && (
                <article className="card history">
                  <h2>Workspace activity</h2>
                  {data.events.map((e) => (
                    <div key={e.id} className="audit">
                      <ShieldCheck size={17} />
                      {e.action}
                      <small>{stamp(e.at)}</small>
                    </div>
                  ))}
                </article>
              )}
              <footer>Simulated telemetry · Updates every 5 seconds</footer>
            </>
          ) : (
            !error && <p>Loading service data…</p>
          )}
        </main>
      </section>
      {modal && (
        <Modal title={modal} close={() => open("")}>
          {modal === "Run simulation" && (
            <>
              <p>Apply a synthetic fault to one service in your workspace.</p>
              <label>
                Service
                <select value={name} onChange={(e) => select(e.target.value)}>
                  {data?.services.map((s) => (
                    <option key={s.service}>{s.service}</option>
                  ))}
                </select>
              </label>
              <label>
                Scenario
                <select
                  value={scenario}
                  onChange={(e) => choose(+e.target.value)}
                >
                  {scenarios.map(([title], i) => (
                    <option key={i} value={i}>
                      {title}
                    </option>
                  ))}
                </select>
              </label>
              <p>
                {scenarios[scenario][1]} The scenario runs until you stop it.
              </p>
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  command("runs", {
                    service: name,
                    scenario: scenarios[scenario][0],
                  })
                }
              >
                <Play size={15} />
                Start simulation
              </button>
            </>
          )}
          {modal === "Stop simulation" && (
            <>
              <p>
                {active
                  ? "Stop " +
                    active.scenario +
                    " on " +
                    active.service +
                    " and record the new health readings?"
                  : "The simulation has ended."}
              </p>
              {active && (
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => command("runs/" + active.id + "/stop")}
                >
                  <Check size={17} />
                  Confirm stop
                </button>
              )}
            </>
          )}
          {modal === "Service details" && service && (
            <>
              <h3>{name}</h3>
              <Details service={service} />
              {action()}
            </>
          )}
          {modal === "Account" && (
            <>
              <p>
                {user.username} · {user.role}
              </p>
              <p>
                {user.demo
                  ? "This private demo lasts for one session. Leaving it ends access to this history."
                  : "Your workspace is private to your account."}
              </p>
              <button
                className="outline"
                disabled={busy}
                onClick={() => command("logout")}
              >
                {user.demo ? (
                  <>
                    <LogIn size={16} />
                    Leave demo and sign in
                  </>
                ) : (
                  <>
                    <LogOut size={16} />
                    Sign out
                  </>
                )}
              </button>
            </>
          )}
          {modal === "Quick guide" && (
            <>
              <p>
                All six services generate synthetic data. No traffic is sent to
                real systems.
              </p>
              <p>
                Choose a time window to compare metrics. Select a service row
                for current readings.
              </p>
              <p>
                Analysts can run one scenario at a time. Stop it to restore
                normal readings, then open Simulations to compare before and
                after.
              </p>
              <p>
                Request metrics exclude offline services. Service health
                includes them.
              </p>
            </>
          )}
          {problem && <p role="alert">{problem}</p>}
        </Modal>
      )}
    </div>
  );
}

function App() {
  const [workspace, enter] = useState<Workspace | null>(),
    [notice, setNotice] = useState(""),
    [error, fail] = useState("");
  async function init() {
    try {
      const existing = await loadWorkspace(15, false);
      enter(directSignIn && existing.profile.demo ? null : existing);
    } catch (e) {
      if (sessionRejected(e)) {
        if (directSignIn || showSignIn()) {
          enter(null);
          return;
        }
        try {
          enter(await signIn("demo", {}));
          return;
        } catch (err) {
          fail((err as Error).message);
          return;
        }
      }
      fail("Unable to reach SentinelAI.");
    }
  }
  useEffect(() => {
    init();
  }, []);
  if (workspace === undefined)
    return (
      <div className="auth">
        <Brand />
        {error && (
          <p role="alert">
            {error} <button onClick={init}>Retry</button>
          </p>
        )}
      </div>
    );
  return workspace ? (
    <Dashboard
      initial={workspace}
      leave={(expired) => {
        setNotice(
          expired
            ? "Your session ended or changed. Sign in again to continue."
            : "",
        );
        forgetSession();
        enter(null);
      }}
    />
  ) : (
    <SignIn done={enter} notice={notice} />
  );
}
createRoot(document.getElementById("root")!).render(<App />);
