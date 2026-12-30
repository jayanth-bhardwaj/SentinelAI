/** The ingest API validates these two outcomes against method, route and status. */
export type Outcome = {
  expected?: "signed_out" | "card_declined";
  status?: number;
  level?: string;
};

export function isError(r: Outcome) {
  return (
    (!r.expected && (r.status ?? 0) >= 400) ||
    r.level === "error" ||
    r.level === "critical"
  );
}

export function isLiveSource(origin: string, provider?: string) {
  return (
    ["api", "request", "metric", "log", "business", "security", "advisory"].includes(
      origin,
    ) || origin === provider
  );
}
