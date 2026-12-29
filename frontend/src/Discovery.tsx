import { useState } from "react";
import { api } from "./data";
import type { Project, Kind, Connector } from "./guides";

type Inventory = { technologies: string[]; partial: boolean };
type Recommendation = {
  name: string;
  kind: Kind;
  need: string;
  connector?: Connector;
};
function recommend(tags: string[], repo: string) {
  const list: Recommendation[] = [];
  const has = (...names: string[]) => names.some((t) => tags.includes(t));
  if (has("FastAPI", "Django", "Express", "Flask", "OpenTelemetry"))
    list.push({
      name: "API",
      kind: "api",
      need: has("FastAPI")
        ? "Run the ASGI adapter for route latency and status. Use one request source per API."
        : "Send server traces over OTLP for latency and error rates.",
    });
  if (has("React", "Vue"))
    list.push({
      name: "Frontend",
      kind: "api",
      need: "Probe a deployed URL for uptime. Use a local HTTP collector for a private site.",
    });
  if (has("Orders"))
    list.push({
      name: "Transactions",
      kind: "other",
      need: "Send anonymous order, payment and receipt events. The store adapter requires read access to its audit view.",
    });
  if (has("Worker"))
    list.push({
      name: "Worker",
      kind: "logs",
      need: "Forward job errors and retries from the worker process or queue.",
    });
  for (const [name, provider] of [
    ["PostgreSQL", "pgsql"],
    ["MySQL", "mysql"],
  ] as const)
    if (has(name))
      list.push({
        name,
        kind: "server",
        need:
          "Use a read-only connection for latency and connection usage. Set the local alias to " +
          provider +
          ".",
        connector: { provider, target: provider },
      });
  if (has("Docker"))
    list.push({
      name: "Containers",
      kind: "server",
      need: "Choose a container on its host to measure CPU and memory.",
    });
  if (has("GitHub Actions"))
    list.push({
      name: "Builds",
      kind: "delivery",
      need: "Read completed GitHub Actions runs to track failures.",
      connector: repo ? { provider: "github", target: repo } : undefined,
    });
  return list;
}
export function Discovery({
  repo,
  created,
}: {
  repo: string;
  created: (p: Project[]) => void;
}) {
  const [inventory, save] = useState<Inventory>(),
    [busy, wait] = useState(false),
    [error, warn] = useState(""),
    [name, rename] = useState((repo.split("/")[1] || "Staging").slice(0, 50)),
    [skip, omit] = useState<string[]>([]);
  const list = inventory ? recommend(inventory.technologies, repo) : [];
  const selected = list.filter((item) => !skip.includes(item.name));
  async function inspect(file?: File) {
    wait(true);
    warn("");
    save(undefined);
    omit([]);
    try {
      if (file && file.size > 4096)
        throw Error("Choose a small scanner result.");
      const info: Inventory = file
        ? JSON.parse(await file.text())
        : await api("discovery/github", { provider: "github", target: repo });
      if (
        !Array.isArray(info?.technologies) ||
        !info.technologies.every(
          (t) => typeof t === "string" && t.length < 40,
        ) ||
        typeof info.partial !== "boolean"
      )
        throw Error("Use the inventory JSON produced by the scanner.");
      save(info);
    } catch (e) {
      warn(
        e instanceof SyntaxError
          ? "Invalid inventory file."
          : (e as Error).message,
      );
    } finally {
      wait(false);
    }
  }
  async function setup() {
    wait(true);
    warn("");
    try {
      const services = selected.map((item) => ({
        name: name.trim() + " · " + item.name,
        kind: item.kind,
        connector: item.connector,
        description: item.need,
      }));
      created(await api<Project[]>("discovery/setup", { services }));
    } catch (e) {
      warn((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <details className="repo-plan card pad" open={repo ? true : undefined}>
      <summary>Discover services from a repository</summary>
      {repo && (
        <>
          <p>
            Inspect file names and up to six dependency or Compose files on the
            default branch of <strong>{repo}</strong>. This sends the repository
            name to GitHub.
          </p>
          <button className="link" disabled={busy} onClick={() => inspect()}>
            Inspect public repository
          </button>
        </>
      )}
      <p>
        For a private checkout, download the{" "}
        <a download href="/sentinel_discover.py">
          local scanner
        </a>
        . Run <code>python sentinel_discover.py . &gt; inventory.json</code> in
        the checkout. Select the result below. Review stays in your browser.
      </p>
      <input
        type="file"
        aria-label="Local inventory JSON"
        accept=".json"
        disabled={busy}
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void inspect(f);
        }}
      />
      {busy && <p role="status">Working…</p>}
      {error && <p role="alert">{error}</p>}
      {inventory && (
        <>
          <h3>Review staging plan</h3>
          <p>
            {inventory.partial ? "Partial inventory. " : ""}
            {list.length
              ? "Possible components from repository evidence. Confirm what actually runs."
              : "No supported components found. Use manual setup below."}
          </p>
          <p>{inventory.technologies.join(" · ")}</p>
          {!!list.length && (
            <>
              <label>
                Project prefix{" "}
                <input
                  maxLength={50}
                  value={name}
                  onChange={(e) => rename(e.target.value)}
                />
              </label>
              {list.map((item) => (
                <label className="repo-source" key={item.name}>
                  <input
                    type="checkbox"
                    disabled={busy}
                    checked={!skip.includes(item.name)}
                    onChange={(e) =>
                      omit(
                        e.target.checked
                          ? skip.filter((s) => s !== item.name)
                          : [...skip, item.name],
                      )
                    }
                  />
                  <span>
                    <strong>{item.name}</strong> {item.need}
                  </span>
                </label>
              ))}
              <p>
                {selected[0]?.name || "First selected service"} will be the
                parent. Connect each source separately after creation. No
                credentials or deployments are created.
              </p>
              <button
                className="primary"
                disabled={busy || !name.trim() || !selected.length}
                onClick={setup}
              >
                Create staging services ({selected.length})
              </button>
            </>
          )}
        </>
      )}
    </details>
  );
}
