export const guides = {
  api: {
    title: "Website or API",
    show: "Reachability, HTTP failures and response times",
    need: "Enter a public HTTPS address for automatic checks every minute. For private services, leave it blank and connect a collector.",
    next: "For checks from your own network, set SENTINEL_TARGET to your health endpoint.",
  },
  server: {
    title: "Server or container",
    show: "CPU load and memory pressure",
    need: "Run the collector on the host with Python and psutil, or export CPU and memory percentages from your monitoring tool.",
    next: "Use the host collector below. It measures the machine running it.",
  },
  delivery: {
    title: "Builds and deployments",
    show: "Failed builds, deployment outcomes and durations",
    need: "Add a reporting step to your CI pipeline or export its job history. A repository URL alone cannot reveal deployment results.",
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
export type Project = {
  id: number;
  name: string;
  description: string;
  kind: Kind;
  metric_name: string;
  created_at: number;
  key_active: boolean;
  website: string | null;
  next_check: number | null;
};
