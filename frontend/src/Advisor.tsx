import { Discovery } from "./Discovery";
import type { Project } from "./guides";
import { useState } from "react";
import { ArrowRight, Compass, Search, ArrowUpLeft } from "lucide-react";
import { guides, type Kind, type Connector } from "./guides";

// Deterministic suggestions. Typing stays local. Only explicit setup can initiate a check.
const matches: Record<Kind, RegExp> = {
  api: /\b(apis?|website|site|web|app|application|frontend|backend|http|endpoint|latency|uptime|url|django|react|fastapi|node|flask|wordpress|mobile)\b/i,
  server:
    /\b(host|servers?|linux|windows|cpu|memory|ram|disk|network|bandwidth|storage|ec2|vps|containers?|docker|pod|vm|cluster|infrastructure|kubernetes|database|mysql|postgres|postgresql|rds|cloud|aws|azure)\b/i,
  delivery:
    /\b(git|github|gitlab|repositories|repository|repo|code|ci|cd|builds?|releases?|deployment|deploy|pipeline|jenkins|actions)\b/i,
  logs: /\b(logs?|exceptions?|severity|events?|security|failed|failures?|errors?|crashes?|signin|authentication)\b/i,
  other:
    /\b(csv|excel|spreadsheet|sales|shop|orders?|sheet|revenue|model|ml|queue|count|dataset|reports?|data|finance|analytics|customers?|sensor)\b/i,
};
type Suggestion = { label: string; kind: Kind | "file"; url?: string };
const examples: { label: string; kind: Kind }[] = [
  { label: "Website uptime and response time", kind: "api" },
  { label: "Web API latency and HTTP errors", kind: "api" },
  { label: "Server CPU and memory usage", kind: "server" },
  { label: "Disk usage and network traffic", kind: "server" },
  { label: "Application logs and exceptions", kind: "logs" },
  { label: "GitHub Actions builds and deployments", kind: "delivery" },
  { label: "AWS EC2 CPU in CloudWatch", kind: "server" },
  { label: "CSV sales and order trends", kind: "other" },
  { label: "MySQL database connections and latency", kind: "server" },
  { label: "PostgreSQL database connections and latency", kind: "server" },
  { label: "Amazon RDS CPU in CloudWatch", kind: "server" },
  { label: "Azure VM CPU in Azure Monitor", kind: "server" },
  { label: "Docker container resources", kind: "server" },
  { label: "GitLab CI pipeline failures", kind: "delivery" },
  { label: "Authentication errors in JSON logs", kind: "logs" },
  { label: "Custom data from a spreadsheet", kind: "other" },
  { label: "Linux server resource usage", kind: "server" },
  { label: "Kubernetes pod restart count", kind: "other" },
  { label: "Prometheus metric or Redis usage", kind: "other" },
  { label: "Google Cloud VM CPU", kind: "server" },
  { label: "OpenTelemetry request traces", kind: "api" },
  { label: "Security events and package advisories", kind: "logs" },
  { label: "Python API response time", kind: "api" },
  { label: "WordPress site availability", kind: "api" },
  { label: "Windows server CPU and RAM", kind: "server" },
  { label: "Excel data exported to CSV", kind: "other" },
];
function suggestions(query: string, kinds: Kind[]): Suggestion[] {
  if (!query) return [];
  if (/^(?:https?:\/\/)?(?:www\.)?(?:github|gitlab)\.com\/[^ ]+$/i.test(query))
    return [
      { label: "Monitor repository builds and deployments", kind: "delivery" },
    ];
  if (
    !query.includes("/") &&
    /\.(csv|tsv|xlsx?|log|jsonl?|ndjson|txt)$/i.test(query)
  )
    return [{ label: "Inspect a data or log file", kind: "file" }];
  if (
    /^(?:https?:\/\/|(?:[\w-]+\.)+[a-z]{2,}(?:\/|$))/i.test(query) &&
    !/\s/.test(query)
  )
    return [{ label: "Set up website monitoring", kind: "api", url: query }];
  const terms = query
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(
      (t) =>
        t &&
        (query.length === 1 || !/^(a|i|to|the|for|and|my|on|is|with)$/.test(t)),
    );
  const ranked = examples
    .map((item) => {
      const label = item.label.toLowerCase();
      const score =
        (label.startsWith(query.toLowerCase()) ? 10 : 0) +
        terms.reduce(
          (n, t) => n + (label.split(" ").some((w) => w.startsWith(t)) ? 2 : 0),
          0,
        ) +
        Number(kinds.includes(item.kind));
      return { item, score };
    })
    .filter((r) => r.score > 0)
    .sort((a, b) => b.score - a.score);
  return ranked.length
    ? ranked.slice(0, 5).map((r) => r.item)
    : [{ label: "Explore custom data and measurements", kind: "other" }];
}

export function Advisor({
  start,
  created,
}: {
  created: (services: Project[]) => void;
  start: (kind: Kind | "file", url?: string, source?: Connector) => void;
}) {
  const [text, type] = useState(""),
    [requested, show] = useState(false),
    [focused, focus] = useState(false),
    [index, highlight] = useState(-1),
    [choice, choose] = useState<Kind>();
  const [savedRepo, remember] = useState("");
  const query = text.trim();
  const repo =
    query
      .match(
        /^(?:https?:\/\/)?(?:www\.)?github\.com\/([a-z0-9-]+\/[a-z0-9_.-]+)\/?$/i,
      )?.[1]
      ?.replace(/\.git$/i, "") || savedRepo;
  function hint(k: Kind): Connector | undefined {
    if (k === "delivery" && (repo || /github/i.test(query)))
      return { provider: "github", target: repo };
    if (k === "server" && /\brds\b/i.test(query))
      return { provider: "rds", target: "" };
    if (k === "server" && /azure/i.test(query))
      return { provider: "azure", target: "" };
    if (k === "server" && /mysql/i.test(query))
      return { provider: "mysql", target: "" };
    if (k === "server" && /postgres/i.test(query))
      return { provider: "pgsql", target: "" };
    if (k === "server" && /docker/i.test(query))
      return { provider: "docker", target: "" };
    if (k === "server" && /aws|ec2|cloudwatch/i.test(query))
      return { provider: "aws", target: "" };
  }
  const matchesInput = (Object.keys(matches) as Kind[]).filter((k) =>
    matches[k].test(query.replace(/https?:\/\//gi, "")),
  );
  const options = suggestions(query, matchesInput);
  const url = options[0]?.url;
  const chosen: Kind[] = url
    ? ["api"]
    : choice
      ? [choice]
      : options.length === 1 && options[0].kind === "delivery"
        ? ["delivery"]
        : matchesInput.length
          ? matchesInput
          : ["other"];
  const file =
    /\b(files?|report|json|jsonl|csv|spreadsheet|excel|logs?|dataset)\b/i.test(
      text,
    );
  const open = focused && options.length > 0;
  function dismiss() {
    focus(false);
    highlight(-1);
  }
  function select(item?: Suggestion) {
    dismiss();
    if (!item && options.length === 1 && options[0].kind === "file") {
      start("file");
      return;
    }
    if (item?.kind === "file") {
      start("file");
      return;
    }
    if (item?.url) {
      start("api", item.url);
      return;
    }
    if (item) {
      remember(repo);
      type(item.label);
      choose(item.kind);
    }
    show(true);
  }
  return (
    <div className="advisor">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (query) select(open ? options[index] : undefined);
        }}
      >
        <div className="search-field">
          <Compass size={19} />
          <input
            aria-label="Describe your work"
            autoComplete="off"
            maxLength={512}
            role="combobox"
            aria-autocomplete="list"
            aria-controls="setup-options"
            aria-expanded={open}
            aria-activedescendant={
              open && index >= 0 ? "setup-" + index : undefined
            }
            placeholder="Describe your work or enter a website"
            value={text}
            onChange={(e) => {
              remember("");
              type(e.target.value);
              choose(undefined);
              show(false);
              focus(true);
              highlight(-1);
            }}
            onFocus={() => focus(true)}
            onClick={() => focus(true)}
            onBlur={dismiss}
            onKeyDown={(e) => {
              if (e.key === "Escape") dismiss();
              if (
                options.length &&
                (e.key === "ArrowDown" || e.key === "ArrowUp")
              ) {
                e.preventDefault();
                focus(true);
                const next =
                  e.key === "ArrowDown"
                    ? (index + 1) % options.length
                    : index <= 0
                      ? options.length - 1
                      : index - 1;
                highlight(next);
              }
            }}
          />
          <div
            role="listbox"
            aria-label="Monitoring suggestions"
            id="setup-options"
            hidden={!open}
          >
            {options.map((o, i) => {
              const at = o.label.toLowerCase().indexOf(query.toLowerCase());
              return (
                <div
                  key={o.label}
                  id={"setup-" + i}
                  role="option"
                  aria-selected={i === index}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => select(o)}
                >
                  <Search size={16} />
                  <span>
                    {at < 0 ? (
                      o.label
                    ) : (
                      <>
                        {o.label.slice(0, at)}
                        <strong>{o.label.slice(at, at + query.length)}</strong>
                        {o.label.slice(at + query.length)}
                      </>
                    )}
                  </span>
                  <ArrowUpLeft size={15} />
                </div>
              );
            })}
          </div>
        </div>
        <button type="submit" disabled={!query} className="primary">
          Suggest setup <ArrowRight size={15} />
        </button>
      </form>
      <Discovery key={repo} repo={repo} created={created} />
      {requested && (
        <article className="card pad" aria-live="polite">
          <h2>Suggested monitoring plan</h2>
          <p>
            Based on keywords in your description. Nothing was sent or
            connected.
          </p>
          {chosen.length > 1 && (
            <p>
              Start with one service. Open Operations → Add service for each
              extra source and link dependencies in Controls.
            </p>
          )}
          {/kubernetes|prometheus|redis|google cloud|opentelemetry|security|advisories/i.test(
            query,
          ) && (
            <p>
              After setup, open Operations → Services to download the stream
              collector. Use a separate service key for each resource.
            </p>
          )}
          {chosen.map((k) => (
            <section key={k}>
              <div className="between">
                <h3>{guides[k].title}</h3>
                <button className="link" onClick={() => start(k, url, hint(k))}>
                  Set up <ArrowRight size={14} />
                </button>
              </div>
              <p>
                <strong>{guides[k].show}.</strong> {guides[k].need}
              </p>
            </section>
          ))}
          {file && (
            <button className="link" onClick={() => start("file")}>
              Inspect an export to see which fields are usable{" "}
              <ArrowRight size={14} />
            </button>
          )}
        </article>
      )}
    </div>
  );
}
