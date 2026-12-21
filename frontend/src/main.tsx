import { lazy, Suspense, useState, useEffect, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { ArrowRight, FlaskConical } from "lucide-react";
import { Brand } from "./Brand";
import {
  api,
  loadWorkspace,
  directSignIn,
  sessionRejected,
  signIn,
  forgetSession,
  type Workspace,
} from "./data";
import "@fontsource-variable/inter";
import "@fontsource/ibm-plex-mono/400.css";
import "./style.css";

const SimulationLab = lazy(() => import("./SimulationLab"));
const Projects = lazy(() =>
  import("./Projects").then((m) => ({ default: m.Projects })),
);
const demoRequested =
  !directSignIn && new URLSearchParams(location.search).get("demo") === "1";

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
  const [demo, enable] = useState(false);
  useEffect(() => {
    if (demoRequested)
      api<{ enabled: boolean }>("demo")
        .then((r) => enable(r.enabled))
        .catch(() => enable(false));
  }, []);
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
            ? "Create private projects to import data and connect services."
            : "Monitor your applications, infrastructure and data."}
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
        {demo && (
          <button className="outline" disabled={busy} onClick={() => submit()}>
            <FlaskConical size={17} />
            Explore demo workspace
          </button>
        )}
      </section>
    </main>
  );
}
function App() {
  const [workspace, enter] = useState<Workspace | null>(),
    [notice, setNotice] = useState(""),
    [error, fail] = useState("");
  async function init() {
    try {
      const existing = await loadWorkspace(15, false);
      enter(!demoRequested && existing.profile.demo ? null : existing);
    } catch (e) {
      if (sessionRejected(e)) {
        enter(null);
        return;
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
  function leave(expired?: boolean) {
    setNotice(
      expired
        ? "Your session ended or changed. Sign in again to continue."
        : "",
    );
    forgetSession();
    enter(null);
  }
  if (!workspace) return <SignIn done={enter} notice={notice} />;
  return (
    <Suspense
      fallback={
        <div className="auth">
          <Brand />
          <p role="status">Loading workspace…</p>
        </div>
      }
    >
      {workspace.profile.demo ? (
        <SimulationLab initial={workspace} leave={leave} />
      ) : (
        <Projects initial={workspace} leave={leave} brand={<Brand />} />
      )}
    </Suspense>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
