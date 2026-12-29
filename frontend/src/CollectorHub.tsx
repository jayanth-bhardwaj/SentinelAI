import { useState } from "react";
import { api, stamp } from "./data";
import type { Project } from "./guides";

export function CollectorHub({
  services,
  refresh,
}: {
  services: Project[];
  refresh: () => void;
}) {
  const [parent, select] = useState(""),
    [input, edit] = useState(""),
    [message, tell] = useState(""),
    [count, preview] = useState(0),
    [busy, wait] = useState(false);
  const roots = services.filter((p) => !p.parent_id && !p.shared);
  async function submit() {
    wait(true);
    tell("");
    try {
      const services = input
        .split("\n")
        .filter((s) => s.trim())
        .map((line) => {
          const [
            name,
            kind,
            environment,
            metric_name,
            provider,
            target,
            ...rest
          ] = line.split(",").map((s) => s.trim());
          if (rest.length || !!provider !== !!target)
            throw Error(
              "Use one line per service and include both provider and target if connecting a resource.",
            );
          return {
            environment,
            project: {
              name,
              kind,
              metric_name: metric_name || "Value",
              connector: provider ? { provider, target } : undefined,
            },
          };
        });
      const r = await api<{ count?: number; created?: Project[] }>(
        "projects/" + parent + "/bulk-services",
        { services, preview: !count },
      );
      preview(r.count || 0);
      if (r.created) {
        tell(
          "Created " +
            r.created.length +
            " services. Open Connect on each to start reporting.",
        );
        edit("");
        refresh();
      } else
        tell(
          "Validated " +
            r.count +
            " services. Confirm to create them with the parent project’s viewers.",
        );
    } catch (e) {
      tell((e as Error).message);
      preview(0);
    } finally {
      wait(false);
    }
  }
  return (
    <article className="card pad">
      <h2>Connector manager</h2>
      <p>
        Each service uses its own key. Open Connect on a service below to set up
        its source. Counts cover authenticated collector deliveries since the
        upgrade.
      </p>
      <details>
        <summary>Installation and OpenTelemetry</summary>
        <h3>Automatic API and order collection</h3>
        <p>
          Download the{" "}
          <a href="/sentinel_agent.py" download>
            ASGI agent
          </a>{" "}
          and provider connector below. Set SENTINEL_ASGI to your application
          import path and SENTINEL_QUEUE to a private SQLite file. Start{" "}
          <code>uvicorn sentinel_agent:create_app --factory</code>. Run{" "}
          <code>python sentinel_agent.py requests</code> separately with the
          same queue and the API service key.
        </p>
        <p>
          For Staging Store, set SENTINEL_PROFILE to store on the API. Install
          the{" "}
          <a download href="/sentinel_store.sql">
            read-only view
          </a>{" "}
          and{" "}
          <a download href="/sentinel_store.py">
            order adapter
          </a>
          . Use a separate queue and Transactions key, plus
          SENTINEL_STORE_DSN_FILE and SENTINEL_ALIAS_FILE. Start{" "}
          <code>python sentinel_agent.py store</code>. Keep the alias secret
          stable and private.
        </p>
        <p>
          Download the{" "}
          <a href="/sentinel_connect.py" download>
            provider connector
          </a>
          ,{" "}
          <a href="/sentinel_stream.py" download>
            stream adapter
          </a>{" "}
          and{" "}
          <a href="/sentinel_outbox.py" download>
            queue helper
          </a>{" "}
          into one directory. Use Python 3.12 and set SENTINEL_INGEST and
          SENTINEL_KEY privately. Add <code>--buffer queue.db</code> for up to
          1,000 pending reports. Restart with the original settings to replay.
        </p>
        <p>
          For uncompressed OTLP/HTTP JSON or protobuf, use this server with
          /v1/traces, /v1/metrics or /v1/logs. Send the service key as a Bearer
          token. Use server spans with route templates, a single unlabelled
          gauge matching the custom metric name, or log severity numbers. Omit
          sensitive attributes and text at the source. Send at most 256 records
          and 256 KiB per request.
        </p>
      </details>
      {roots.length > 0 && (
        <details>
          <summary>Bulk onboarding</summary>
          <fieldset disabled={busy}>
            <label>
              Parent project
              <select
                value={parent}
                onChange={(e) => {
                  select(e.target.value);
                  preview(0);
                  tell("");
                }}
              >
                <option value="">Choose a project</option>
                {roots.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <p>
              Enter up to 20 lines. Use name, type, environment, and optionally
              metric name, provider and target. Types include api, server,
              delivery, logs and other. Environments include development,
              staging and production. Use aliases only and omit credentials.
            </p>
            <label>
              Service definitions
              <textarea
                value={input}
                onChange={(e) => {
                  edit(e.target.value);
                  preview(0);
                  tell("");
                }}
                placeholder={
                  "Checkout,api,production\nWorkers,server,staging,queue_depth\nCache,server,production,,docker,cache"
                }
              />
            </label>
            <button
              className="primary"
              onClick={submit}
              disabled={!input.trim() || !parent}
            >
              {count ? "Create " + count + " services" : "Preview services"}
            </button>
            {message && <p role="status">{message}</p>}
          </fieldset>
        </details>
      )}
    </article>
  );
}
export function MetricName({
  project,
  refresh,
}: {
  project: Project;
  refresh: () => void;
}) {
  const [name, edit] = useState(project.metric_name),
    [msg, tell] = useState("");
  return (
    <details>
      <summary>Define custom metric</summary>
      <label>
        Gauge name
        <input
          maxLength={48}
          value={name}
          onChange={(e) => edit(e.target.value)}
        />
      </label>
      <button
        className="outline"
        onClick={async () => {
          try {
            await api("projects/" + project.id + "/metric", { name });
            tell("Saved");
            refresh();
          } catch (e) {
            tell((e as Error).message);
          }
        }}
      >
        Save metric
      </button>
      {msg && <p role="status">{msg}</p>}
    </details>
  );
}
