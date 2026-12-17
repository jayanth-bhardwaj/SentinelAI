export type Profile = { username: string; role: string; demo: boolean };
export type Status = "Healthy" | "Degraded" | "Offline";
export type Service = {
  service: string;
  status: Status;
  rps: number;
  cpu: number;
  latency: number | null;
  memory: number;
  error: number;
};
export type Reading = {
  at: number;
  rps: number;
  latency: number;
  error: number;
  cpu: number;
  inbound: number;
  outbound: number;
};
export type Run = {
  id: number;
  service: string;
  scenario: string;
  started: number;
  stopped: number | null;
  evidence: Service;
  recovery: Service | null;
};
export type Snapshot = {
  at: number;
  services: Service[];
  series: Reading[];
  runs: Run[];
  events: { id: number; at: number; action: string }[];
};
export const utc = (at: number) =>
  new Date(at * 1000).toISOString().slice(11, 19);
export const stamp = (at: number) =>
  new Date(at * 1000).toISOString().slice(0, 19).replace("T", " ") + " UTC";
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch("/api/" + path, {
    signal: AbortSignal.timeout(12000),
    ...(body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Sentinel": "1" },
          body: JSON.stringify(body),
        }),
  });
  if (!response.ok)
    throw new ApiError(
      (await response.json().catch(() => null))?.detail ||
        "Service unavailable. Try again.",
      response.status,
    );
  return response.json();
}
