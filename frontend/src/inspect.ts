import Papa from "papaparse";

export const signals = {
  timestamp: "Timestamp",
  status: "HTTP status",
  latency_ms: "Latency (ms)",
  level: "Severity or result",
  cpu_pct: "CPU (%)",
  memory_pct: "Memory (%)",
  db_pct: "DB connections (%)",
  disk_pct: "Disk (%)",
  net_rx_bytes_s: "Network in (B/s)",
  net_tx_bytes_s: "Network out (B/s)",
  value: "Custom number",
};
export const metrics = [
  "latency_ms",
  "cpu_pct",
  "memory_pct",
  "db_pct",
  "disk_pct",
  "net_rx_bytes_s",
  "net_tx_bytes_s",
  "value",
] as const;
export type Metric = (typeof metrics)[number];
export const units = {
  latency_ms: " ms",
  cpu_pct: "%",
  memory_pct: "%",
  db_pct: "%",
  disk_pct: "%",
  net_rx_bytes_s: " B/s",
  net_tx_bytes_s: " B/s",
  value: "",
  failures: "",
};
export type Field = keyof typeof signals;
export type Mapping = Partial<Record<Field, string>>;
export type Reading = Partial<Record<Exclude<Field, "level">, number>> & {
  level?: string;
  category?: string;
};
export type Scan = {
  name: string;
  rows: Record<string, unknown>[];
  columns: string[];
  mapping: Mapping;
};
const aliases: Record<Field, string[]> = {
  timestamp: [
    "timestamp",
    "observedat",
    "time",
    "datetime",
    "createdat",
    "date",
    "ts",
    "eventtime",
  ],
  status: [
    "status",
    "statuscode",
    "httpstatus",
    "httpstatuscode",
    "responsecode",
    "httpcode",
  ],
  latency_ms: [
    "latency",
    "latencyms",
    "durationms",
    "responsetimems",
    "elapsedms",
    "requestms",
  ],
  level: [
    "level",
    "severity",
    "loglevel",
    "result",
    "outcome",
    "conclusion",
    "state",
  ],
  cpu_pct: ["cpu", "cpuusage", "cpupct", "cpupercent", "cpuusagepercent"],
  memory_pct: [
    "memory",
    "mem",
    "memoryusage",
    "memorypct",
    "memorypercent",
    "mempercent",
    "ramusage",
  ],
  db_pct: ["dbpct", "dbconnectionspercent", "dbconnectionspct"],
  disk_pct: ["diskpct", "diskusagepercent", "diskpercent", "diskusedpct"],
  net_rx_bytes_s: ["netrxbytess", "networkinbs", "bytesreceivedpersecond"],
  net_tx_bytes_s: ["nettxbytess", "networkoutbs", "bytessentpersecond"],
  value: ["value", "count", "amount"],
};
const fields = Object.keys(signals) as Field[];
const levels: Record<string, string> = {
  ok: "ok",
  pass: "ok",
  passed: "ok",
  success: "ok",
  healthy: "ok",
  up: "ok",
  debug: "info",
  info: "info",
  notice: "info",
  warn: "warning",
  warning: "warning",
  degraded: "warning",
  fail: "error",
  failed: "error",
  failure: "error",
  down: "error",
  error: "error",
  fatal: "critical",
  critical: "critical",
};
const clean = (name: string) => name.toLowerCase().replace(/[^a-z0-9]/g, "");
function parseField(key: Field, raw: unknown): number | string | undefined {
  if (typeof raw !== "number" && typeof raw !== "string") return;
  const text = String(raw).trim();
  if (!text) return;
  if (key === "level")
    return Object.hasOwn(levels, text.toLowerCase())
      ? levels[text.toLowerCase()]
      : undefined;
  if (key === "timestamp") {
    let seconds = NaN;
    if (/^\d{10}(\.\d+)?$/.test(text)) seconds = Number(text);
    else if (/^\d{13}$/.test(text)) seconds = Number(text) / 1000;
    else if (
      /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2}))?$/i.test(
        text,
      )
    )
      seconds = Date.parse(text) / 1000;
    return seconds >= 0 && seconds <= Date.now() / 1000 + 300
      ? Math.floor(seconds)
      : undefined;
  }
  const n = Number(
    text.replace(
      key === "latency_ms" ? /\s*ms$/i : key.endsWith("_pct") ? /%$/ : /^$/,
      "",
    ),
  );
  if (
    text === "%" ||
    text.toLowerCase() === "ms" ||
    !Number.isFinite(n) ||
    Math.abs(n) > 1e15
  )
    return;
  if (key === "status" && (!Number.isInteger(n) || n < 100 || n > 599)) return;
  if (key.startsWith("net_") && n < 0) return;
  if (key === "latency_ms" && (n < 0 || n > 86400000)) return;
  if (key.endsWith("_pct") && (n < 0 || n > 100)) return;
  return n;
}
const classes: [string, RegExp][] = [
  ["timeout", /\b(timeout|timed out|deadline exceeded)\b/i],
  [
    "access",
    /\b(unauthorized|forbidden|access denied|permission denied|authentication failed)\b/i,
  ],
  [
    "capacity",
    /\b(out of memory|disk full|no space left|quota exceeded|too many connections)\b/i,
  ],
  ["database", /\b(sql|mysql|postgresql|database|deadlock|db)\b/i],
  [
    "connection",
    /\b(connection (reset|refused|failed)|econnreset|econnrefused|dns|broken pipe)\b/i,
  ],
  ["availability", /\b(unavailable|bad gateway|offline)\b/i],
  ["exception", /exception\b|traceback|panic\b/i],
];
function category(text: string) {
  return classes.find(([, pattern]) => pattern.test(text))?.[0];
}
function parseLog(line: string) {
  const status = line.match(/"\s+([1-5]\d\d)\s+(?:\d+|-)/)?.[1];
  const level = line.match(
    /\b(info|debug|warning|warn|error|critical|fatal)\b/i,
  )?.[1];
  const timestamp = line.match(
    /\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)/,
  )?.[0];
  return { status, level, timestamp, category: category(line) };
}
export async function inspect(file: File): Promise<Scan> {
  if (file.size > 2 * 1024 * 1024)
    throw Error(
      "Choose a file under 2 MB with up to 1,000 rows. Use the ingest API for a continuous stream.",
    );
  const ext = file.name.split(".").pop()?.toLowerCase() || "";
  if (["xlsx", "xls", "ods"].includes(ext))
    throw Error(
      "Export the relevant worksheet as CSV. Include column names, a measurement and a timestamp for trends.",
    );
  if (
    ["zip", "py", "js", "ts", "java", "go", "rs", "html", "ipynb"].includes(ext)
  )
    throw Error(
      "Source files cannot show runtime health. Choose Website or API for response checks, or Deployments for build results. Keep the code in your repository.",
    );
  if (!["csv", "tsv", "json", "jsonl", "ndjson", "log", "txt"].includes(ext))
    throw Error(
      "This format cannot be measured directly. Export a CSV or JSON table with dates and a numeric value, or choose a project type to see the setup steps.",
    );
  const content = (await file.text()).replace(/^\uFEFF/, "").trim();
  if (!content || content.includes("\0"))
    throw Error("Choose a non-empty text file.");
  let rows: unknown;
  if (["csv", "tsv"].includes(ext)) {
    const result = Papa.parse(content, {
      header: true,
      delimiter: ext === "tsv" ? "\t" : ",",
      skipEmptyLines: "greedy",
      preview: 1001,
      transformHeader: (v: string) => v.trim(),
    });
    if (result.errors.length)
      throw Error(
        "Check the header, quotes and column counts. Save as comma-separated CSV or tab-separated TSV.",
      );
    rows = result.data;
  } else if (
    ext === "json" ||
    ext === "jsonl" ||
    ext === "ndjson" ||
    content.startsWith("{") ||
    (content.startsWith("[") && ext === "txt" && content.startsWith("[{"))
  ) {
    try {
      if (ext === "json" || content.startsWith("[")) {
        const data = JSON.parse(content);
        rows = Array.isArray(data)
          ? data
          : (data?.records ?? data?.events ?? data?.data ?? [data]);
      } else
        rows = content
          .split(/\r?\n/)
          .slice(0, 1001)
          .map((s) => JSON.parse(s));
    } catch {
      throw Error(
        "Check the JSON syntax. Use a flat array of objects or one JSON object per line in a JSONL file.",
      );
    }
  } else rows = content.split(/\r?\n/).slice(0, 1001).map(parseLog);
  if (
    !Array.isArray(rows) ||
    !rows.length ||
    rows.some((r) => !r || typeof r !== "object" || Array.isArray(r))
  )
    throw Error("Use a table of records with named columns.");
  if (rows.length > 1000)
    throw Error(
      "This file has over 1,000 records. Split it into smaller batches or use the API.",
    );
  const columns = [...new Set(rows.flatMap((r) => Object.keys(r)))].filter(
    (k) =>
      k &&
      k.length <= 96 &&
      !/(password|secret|apikey|authorization|token|cookie|credential|privatekey|^id$)/.test(
        clean(k),
      ),
  );
  if (columns.length > 80)
    throw Error("Choose up to 80 columns. Remove private fields first.");
  const mapping: Mapping = {};
  for (const key of fields) {
    const col = columns.find(
      (c) =>
        aliases[key].includes(clean(c)) &&
        rows.some((r) => parseField(key, r[c]) !== undefined),
    );
    if (col) mapping[key] = col;
  }
  if (!mapping.level && !mapping.status)
    mapping.level = columns.find(
      (c) =>
        clean(c) === "status" &&
        rows.some((r) => parseField("level", r[c]) !== undefined),
    );
  if (!mapping.value && !fields.some((k) => k !== "timestamp" && mapping[k])) {
    mapping.value = columns.find(
      (c) =>
        !Object.values(mapping).includes(c) &&
        rows.every((r) => parseField("value", r[c]) !== undefined),
    );
  }
  return { name: file.name, columns, mapping, rows };
}

export function projectRows(scan: Scan) {
  const records: Reading[] = [];
  let invalid = 0;
  for (const source of scan.rows) {
    const row: Reading = {};
    for (const key of fields) {
      const col = scan.mapping[key];
      if (!col || !Object.hasOwn(source, col)) continue;
      const val = parseField(key, source[col]);
      if (val !== undefined) Object.assign(row, { [key]: val });
      else if (source[col] != null && source[col] !== "") invalid++;
    }
    if (Object.keys(row).some((k) => k !== "timestamp")) {
      if (
        row.level === "error" ||
        row.level === "critical" ||
        row.level === "warning" ||
        (row.status ?? 0) >= 400
      ) {
        const message = [
          source.message,
          source.msg,
          source.error,
          source.exception,
        ]
          .filter((v) => typeof v === "string")
          .join(" ");
        const tag =
          classes.find(([k]) => k === source.category)?.[0] ??
          category(message);
        if (tag) row.category = tag;
      }
      records.push(row);
    }
  }
  return { records, invalid };
}
