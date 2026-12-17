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

// Keep the ordinary HttpOnly session unless the browser or preview drops cookies.
// Restricted webviews may also deny storage, in which case the tab uses memory.
const tabKey = "sentinel.tab";
function readTab() {
  try {
    return sessionStorage.getItem(tabKey);
  } catch {
    return null;
  }
}
let tabToken = readTab();
function setTab(token: string | null) {
  tabToken = token;
  try {
    if (token) sessionStorage.setItem(tabKey, token);
    else sessionStorage.removeItem(tabKey);
  } catch {
    /* The in-memory value remains valid until the page reloads. */
  }
}

export function showSignIn() {
  try {
    return Boolean(localStorage.getItem("signed-out"));
  } catch {
    return false;
  }
}

export function forgetSession() {
  setTab(null);
  try {
    localStorage.setItem("signed-out", "1");
  } catch {
    /* Storage blocked */
  }
}

export async function api<T>(
  path: string,
  body?: unknown,
  probe?: string,
): Promise<T> {
  const response = await fetch("/api/" + path, {
    signal: AbortSignal.timeout(12000),
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    headers: {
      ...(tabToken ? { "X-Sentinel-Session": tabToken } : {}),
      ...(probe ? { "X-Sentinel-Probe": probe } : {}),
      ...(body === undefined
        ? {}
        : { "Content-Type": "application/json", "X-Sentinel": "1" }),
    },
    ...(body === undefined
      ? {}
      : { method: "POST", body: JSON.stringify(body) }),
  });
  if (!response.ok)
    throw new ApiError(
      (await response.json().catch(() => null))?.detail ||
        "Service unavailable. Try again.",
      response.status,
    );
  return response.json();
}

export async function signIn(
  path: "login" | "register" | "demo",
  body: unknown,
): Promise<Profile> {
  const { probe } = await api<{ probe: string }>("session-probe", {});
  const issued = await api<Profile & { tabToken?: string }>(path, body, probe);
  setTab(issued.tabToken ?? null);
  // Confirm the browser can actually use the new session before rendering private data.
  let verified: Profile;
  try {
    verified = await api<Profile>("me");
    if (verified.username !== issued.username || verified.demo !== issued.demo)
      throw new Error();
  } catch {
    forgetSession();
    throw new Error(
      "The session could not be verified. Open the preview in a new tab and retry.",
    );
  }
  try {
    localStorage.removeItem("signed-out");
  } catch {
    /* Storage blocked */
  }
  return verified;
}
