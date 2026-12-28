export const guides = {
  api: {
    title: "Website or API",
    show: "Reachability, HTTP failures and response times",
    need: "Enter a public HTTPS address for automatic checks every minute. For private services, leave it blank and connect a collector.",
    next: "For checks from your own network, set SENTINEL_TARGET to your health endpoint.",
  },
  server: {
    title: "Server or container",
    show: "CPU, memory, disk, network and database performance",
    need: "Choose a database, cloud or container connector, or use the host collector. Add additional resources in Operations.",
    next: "Use a separate service per machine. The host collector samples CPU, memory, disk space and incoming and outgoing network traffic.",
  },
  delivery: {
    title: "Builds and deployments",
    show: "Failed builds, deployment outcomes and durations",
    need: "Use the GitHub Actions connector with read access, send CI outcomes to the ingest API or export job history.",
    next: "Map the job result to level (ok or error), elapsed time to latency_ms and run ID to event_id. Send a record from each completed job.",
  },
  logs: {
    title: "Logs and events",
    show: "Severity counts, failures and event history",
    need: "Export structured logs as CSV or JSON, or import text logs with recognizable severity labels. Include UTC timestamps to see trends.",
    next: "Send timestamp and level from your logging pipeline. Keep raw log messages and secrets outside SentinelAI.",
  },
  other: {
    title: "Custom data",
    show: "A numeric measure over time, such as orders or queue depth",
    need: "Choose a meaningful number and its unit. Export a CSV with one measurement per row or report a value from your application.",
    next: "Send your numeric measurement as value. Include Unix seconds in timestamp to preserve the observation time.",
  },
};
export type Kind = keyof typeof guides;
export type Connector = {
  provider: "github" | "aws" | "docker" | "mysql" | "pgsql" | "rds" | "azure";
  target: string;
};
export type Project = {
  parent_id?: number | null;
  interval?: number;
  environment?: string;
  shared?: boolean;
  connector: Connector | null;
  id: number;
  name: string;
  description: string;
  kind: Kind;
  metric_name: string;
  created_at: number;
  retention: number;
  retention_days?: number;
  permission?: "owner" | "viewer" | "responder" | "contributor";
  key_active: boolean;
  website: string | null;
  next_check: number | null;
};
