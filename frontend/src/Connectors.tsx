import { useState, type ComponentType } from "react";
import {
  Download,
  Cloud,
  Boxes,
  GitBranch,
  FileCheck2,
  Database,
} from "lucide-react";
import { api, stamp } from "./data";
import type { Project, Kind, Connector } from "./guides";
import "./connectors.css";

const dbInfo = {
  icon: Database,
  field: "Database alias",
  placeholder: "orders-prod",
  pattern: /^[A-Za-z][A-Za-z0-9_-]{0,47}$/,
  needs:
    "Use a read-only monitoring account on the collector machine. Enter a short alias here. Never paste a connection string or password.",
  metrics: "Connection capacity used, check latency and failed probes",
};
const providers = {
  mysql: { ...dbInfo, name: "MySQL" },
  pgsql: { ...dbInfo, name: "PostgreSQL" },
  azure: {
    name: "Azure Monitor",
    icon: Cloud,
    field: "Resource group and VM",
    placeholder: "production:api-vm",
    pattern: /^[A-Za-z0-9][A-Za-z0-9_.-]{0,89}:[A-Za-z0-9][A-Za-z0-9_-]{0,48}$/,
    needs:
      "Use Azure CLI with the right subscription and permission to read VM metrics. Provider charges may apply.",
    metrics: "Average VM CPU utilization in five-minute intervals",
  },
  rds: {
    name: "Amazon RDS",
    icon: Database,
    field: "AWS region and DB instance ID",
    placeholder: "us-east-1:orders-prod",
    pattern: /^[a-z]{2}(?:-[a-z]+)+-[0-9]:[a-zA-Z][a-zA-Z0-9-]{0,62}$/,
    needs:
      "Use AWS CLI with cloudwatch:GetMetricStatistics for your RDS instance. Provider charges may apply.",
    metrics: "Average database CPU utilization in five-minute intervals",
  },
  github: {
    name: "GitHub Actions",
    icon: GitBranch,
    field: "Repository",
    placeholder: "owner/repository",
    pattern: /^[A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9_.-]{1,100}$/,
    needs:
      "Use GitHub CLI (gh) signed in with Actions read access. The collector skips cancelled, skipped and neutral results.",
    metrics: "Workflow results and approximate duration in seconds",
  },
  aws: {
    name: "AWS CloudWatch",
    icon: Cloud,
    field: "EC2 region and instance ID",
    placeholder: "us-east-1:i-0123456789abcdef0",
    pattern: /^[a-z]{2}(?:-[a-z]+)+-[0-9]:i-(?:[a-f0-9]{8}|[a-f0-9]{17})$/,
    needs:
      "Use AWS CLI with an authorized profile and cloudwatch:GetMetricStatistics. The collector reads the last two hours of EC2 CPU data. CloudWatch charges may apply.",
    metrics: "Average EC2 CPU utilization every five minutes",
  },
  docker: {
    name: "Docker",
    icon: Boxes,
    field: "Container name or ID",
    placeholder: "checkout-api",
    pattern: /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/,
    needs:
      "Run with Docker CLI on an authorized host. Check the current Docker context before collecting. Docker access is privileged.",
    metrics:
      "Container health, CPU share of the Docker host and memory use relative to the container limit",
  },
};
export const providerName = (origin: string) =>
  (
    ({
      request: "HTTP requests",
      business: "Business events",
      metric: "Metric stream",
      log: "Structured logs",
      security: "App security",
      advisory: "Dependency advisories",
      monitor: "Reporting monitor",
    }) as Record<string, string>
  )[origin] ||
  providers[origin.replace(/-log$/, "") as Connector["provider"]]?.name ||
  (origin === "api"
    ? "Ingest API"
    : origin === "website"
      ? "Website"
      : "Import");
export function valid(source?: Connector) {
  return (
    !!source &&
    providers[source.provider].pattern.test(source.target) &&
    !/(?:^|\/)\.{1,2}$/.test(source.target)
  );
}
export function ConnectorFields({
  kind,
  source,
  edit,
}: {
  kind: Kind;
  source?: Connector;
  edit: (s?: Connector) => void;
}) {
  const options: Connector["provider"][] =
    kind === "server"
      ? ["mysql", "pgsql", "aws", "rds", "azure", "docker"]
      : ["github"];
  const info = source && providers[source.provider];
  return (
    <>
      <label>
        Data source
        <select
          value={source?.provider || ""}
          onChange={(e) =>
            edit(
              e.target.value
                ? {
                    provider: e.target.value as Connector["provider"],
                    target: "",
                  }
                : undefined,
            )
          }
        >
          <option value="">Manual import or custom API</option>
          {options.map((k) => (
            <option key={k} value={k}>
              {providers[k].name}
            </option>
          ))}
        </select>
      </label>
      {source && info && (
        <>
          <label>
            {info.field}
            <input
              required
              maxLength={140}
              autoComplete="off"
              spellCheck={false}
              placeholder={info.placeholder}
              value={source.target}
              onChange={(e) =>
                edit({
                  ...source,
                  target:
                    source.provider === "github"
                      ? e.target.value
                          .trim()
                          .replace(/^https?:\/\/(www\.)?github\.com\//i, "")
                          .replace(/\/$/, "")
                          .replace(/\.git$/, "")
                      : e.target.value.trim(),
                })
              }
            />
          </label>
          {!!source.target && !valid(source) && (
            <p role="alert">Use the format {info.placeholder}.</p>
          )}
          <p>
            {info.metrics}.{" "}
            {source.provider === "github"
              ? "For private repositories, use the local connector."
              : info.needs}
          </p>
          <p className="callout">
            Use one resource per project. The saved resource name cannot be
            changed. Keep credentials on the collector machine.
          </p>
        </>
      )}
    </>
  );
}

type Summary = {
  provider: string;
  target: string;
  records: Record<string, unknown>[];
};
function safeReport(text: string, source: Connector): Summary {
  const { provider, target, records } = JSON.parse(text);
  if (provider !== source.provider || target !== source.target)
    throw Error("The report belongs to a different resource.");
  if (!Array.isArray(records) || !records.length || records.length > 30)
    throw Error("Choose a connector report with 1–30 readings.");
  for (const r of records) {
    if (
      !r ||
      typeof r !== "object" ||
      !Number.isInteger(r.timestamp) ||
      typeof r.event_id !== "string" ||
      !/^(run-\d+-\d+|stats-\d+|db-\d+|cpu-\d+)$/.test(r.event_id)
    )
      throw Error("Invalid connector reading.");
    for (const [key, v] of Object.entries(r)) {
      if (key === "event_id") continue;
      if (
        key === "level" &&
        ["ok", "error", "warning"].includes(String(v)) &&
        typeof v === "string"
      )
        continue;
      if (
        ![
          "timestamp",
          "cpu_pct",
          "memory_pct",
          "value",
          "db_pct",
          "latency_ms",
        ].includes(key) ||
        typeof v !== "number" ||
        !Number.isFinite(v)
      )
        throw Error(
          "Unexpected data in this report. Use the downloaded connector.",
        );
    }
  }
  return { provider, target, records };
}

function ValidateSample({ source, pid }: { source: Connector; pid: number }) {
  const [feedback, show] = useState("");
  return (
    <details>
      <summary>Check a local report before saving</summary>
      <p>
        Run the downloaded{" "}
        <a href="/sentinel_connect.py" download>
          connector
        </a>{" "}
        on the collector host. This checks the sample format, resource and
        freshness without saving it. Live access stays on the host.
      </p>
      <code>
        python sentinel_connect.py {source.provider} {source.target}
      </code>
      <label>
        Validate JSON report
        <input
          type="file"
          accept=".json"
          onChange={async (e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            try {
              if (file.size > 32768)
                throw Error("Choose a report under 32 KB.");
              const report = safeReport(await file.text(), source);
              const r = await api<{
                samples: number;
                fresh: boolean;
                failure: boolean;
              }>("projects/" + pid + "/validate-connector", report);
              show(
                r.samples +
                  " samples · " +
                  (r.fresh
                    ? "Recent"
                    : "Older than 15 minutes or future dated") +
                  " · " +
                  (r.failure ? "Includes a failure" : "No failure reported"),
              );
            } catch (e) {
              show(
                e instanceof SyntaxError
                  ? "Check the JSON report."
                  : (e as Error).message,
              );
            }
          }}
        />
      </label>
      <p role="status">{feedback}</p>
    </details>
  );
}

export function Connection({
  project: p,
  save,
  disabled,
  Box,
  last,
}: {
  project: Project;
  save: (path: string, data: unknown) => void;
  disabled: boolean;
  Box: ComponentType<{ value: string }>;
  last?: { received: number; origin: string };
}) {
  const [fetching, wait] = useState(false);
  const [choice, choose] = useState<Connector>(),
    [report, set] = useState<Summary>(),
    [error, warn] = useState("");
  if (!p.connector)
    return (
      <form
        className="card pad"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid(choice)) save("connector", choice);
        }}
      >
        <h2>Connect a data source</h2>
        <ConnectorFields kind={p.kind} source={choice} edit={choose} />
        {choice && valid(choice) && (
          <ValidateSample
            key={choice.provider + choice.target}
            source={choice}
            pid={p.id}
          />
        )}
        {choice && (
          <button className="primary" disabled={disabled || !valid(choice)}>
            Save data source
          </button>
        )}
      </form>
    );
  const { provider, target } = p.connector;
  const info = providers[provider],
    Icon = info.icon,
    command = "python sentinel_connect.py " + provider + " " + target;
  async function fetchRuns() {
    warn("");
    set(undefined);
    wait(true);
    try {
      set(await api<Summary>("projects/" + p.id + "/public-runs", {}));
    } catch (e) {
      warn(
        e instanceof TypeError || e instanceof DOMException
          ? "Could not reach GitHub. Try the local connector below."
          : (e as Error).message,
      );
    } finally {
      wait(false);
    }
  }
  async function inspect(file?: File) {
    warn("");
    set(undefined);
    if (!file) return;
    try {
      if (file.size > 32768)
        throw Error("Choose a connector report under 32 KB.");
      set(safeReport(await file.text(), p.connector!));
    } catch (e) {
      warn(
        e instanceof SyntaxError
          ? "Choose the JSON report generated by this connector."
          : (e as Error).message,
      );
    }
  }
  const collector = (
    <>
      {provider === "github" && <p>{info.needs}</p>}
      <h3>1. Download the connector</h3>
      <a href="/sentinel_connect.py" download className="link">
        <Download size={16} />
        Download sentinel_connect.py
      </a>
      <p>
        Use Python 3.11 or newer on an authorized machine. Credentials stay on
        that machine.
      </p>
      {(provider === "mysql" || provider === "pgsql") && (
        <>
          <h3>Configure the local database probe</h3>
          <Box
            value={
              provider === "pgsql"
                ? 'python -m pip install "psycopg[binary]"'
                : 'python -m pip install "PyMySQL[rsa]"'
            }
          />
          <p>
            Set <code>SENTINEL_DB_ALIAS</code> to <b>{target}</b>. Supply{" "}
            <code>SENTINEL_DB_HOST</code>, <code>SENTINEL_DB_NAME</code>,{" "}
            <code>SENTINEL_DB_USER</code> and <code>SENTINEL_DB_PASSWORD</code>{" "}
            through the collector’s environment. For a remote server, set{" "}
            <code>SENTINEL_DB_CA</code> to a trusted certificate file. Use{" "}
            <code>SENTINEL_DB_PORT</code> for a custom port.
          </p>
          <p>
            Each check includes connection setup and reads aggregate session
            counts and the configured limit. Failed checks can also indicate a
            permission or configuration problem.
          </p>
        </>
      )}
      <h3>2. Collect a snapshot</h3>
      <Box value={command} />
      <p>
        Run this command in the download folder. For later snapshots add{" "}
        <code>--out next.json</code> to use a new file.
      </p>
      <h3>3. Review and import</h3>
      <label className="connector-drop">
        <FileCheck2 size={18} />
        Choose sentinel-{provider}.json
        <input
          type="file"
          aria-label="Choose connector report"
          accept=".json"
          disabled={disabled || fetching}
          onChange={(e) => {
            void inspect(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </label>
    </>
  );
  return (
    <article className="card pad provider">
      <div className="between">
        <h2 className="flex">
          <Icon size={20} />
          {info.name}
        </h2>
        <small>
          {last ? "Last received " + stamp(last.received) : "Waiting for data"}
        </small>
      </div>
      <p className="resource">{target}</p>
      <p>
        {info.metrics}.{" "}
        {provider === "github"
          ? "For private repositories, use the local connector."
          : info.needs}
      </p>
      {provider === "github" && (
        <div className="public-runs">
          <h3>Public repository</h3>
          <p>
            Request the latest 30 completed runs from GitHub via SentinelAI
            without signing in. Only the repository name is sent to GitHub.
            Review the measurements before saving.
          </p>
          <button
            className="primary"
            disabled={disabled || fetching}
            onClick={fetchRuns}
          >
            {fetching ? "Contacting GitHub…" : "Fetch public runs"}
          </button>
        </div>
      )}
      {provider === "github" && (
        <details open={false}>
          <summary>Private repository or local collector</summary>
          {collector}
        </details>
      )}
      {provider !== "github" && collector}
      {error && <p role="alert">{error}</p>}
      {report && (
        <>
          <p>
            {report.records.length} readings · {report.target}
          </p>
          {provider === "github" && (
            <p>
              {report.records.filter((r) => r.level === "ok").length} successful
              · {report.records.filter((r) => r.level === "error").length}{" "}
              failed
            </p>
          )}
          <code className="sample">{JSON.stringify(report.records[0])}</code>
          <button
            className="primary"
            disabled={disabled}
            onClick={() => save("report", report)}
          >
            Import snapshot
          </button>
        </>
      )}
      <p>Snapshots are historical. They never open or resolve incidents.</p>

      <details>
        <summary>Continuous reporting and alerts</summary>
        <p>
          Use a reachable HTTPS deployment. Create a project key below and
          provide SENTINEL_KEY via a secret manager. Set SENTINEL_INGEST to that
          deployment’s /api/ingest URL. The private cloud preview requires
          browser access and cannot accept unattended delivery.
        </p>
        <Box value={command + " --push --watch"} />
        <p>
          Runs every{" "}
          {["aws", "azure", "rds"].includes(provider)
            ? "five minutes"
            : "minute"}{" "}
          until interrupted. During a temporary delivery outage, the connector
          holds one report in memory and pauses sampling until it can send it.
          Use Ctrl+C to stop.{" "}
          {provider === "github"
            ? "GitHub projects default to an alert on the first failed run."
            : ""}
        </p>
      </details>
    </article>
  );
}
