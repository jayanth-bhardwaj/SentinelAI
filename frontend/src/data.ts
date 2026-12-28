import type { Project } from "./guides";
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
  projects: Project[];
  invitations?: { id: number; owner: string; name: string; expires: number }[];
  notifications?: import("./Incidents").Alert[];
  at: number;
  services: Service[];
  series: Reading[];
  runs: Run[];
  events: { id: number; at: number; action: string }[];
};
export type Workspace = Snapshot & { profile: Profile };
export const utc = (at: number) =>
  new Date(at * 1000).toISOString().slice(11, 19);
export const stamp = (at: number) =>
  new Date(at * 1000).toISOString().slice(0, 19).replace("T", " ") + " UTC";
export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

// Keep the ordinary HttpOnly session unless the browser or preview drops cookies.
// Restricted webviews may also deny storage, in which case the tab uses memory.
const tabKey = "sentinel.tab";
let restrictedFrame = false;
function readTab() {
  try {
    return sessionStorage.getItem(tabKey);
  } catch {
    restrictedFrame = window.top !== window.self;
    return null;
  }
}
const preview =
  window.top !== window.self ||
  location.hostname.endsWith(".preview.chatgpt.site");
export const directSignIn =
  new URLSearchParams(location.search).get("signin") === "1";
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

export function forgetSession() {
  setTab(null);
}

export async function api<T>(
  path: string,
  body?: unknown,
  auth?: {
    probe?: string;
    tab?: boolean;
    remove?: boolean;
    download?: boolean;
  },
): Promise<T> {
  const response = await fetch("/api/" + path, {
    signal: AbortSignal.timeout(
      path.endsWith("/copilot") ||
        path.endsWith("/models") ||
        path.includes("/analytics")
        ? 45000
        : 12000,
    ),
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    headers: {
      ...(tabToken ? { "X-Sentinel-Session": tabToken } : {}),
      ...(auth?.probe ? { "X-Sentinel-Probe": auth.probe } : {}),
      ...(restrictedFrame
        ? { "X-Sentinel-Mode": "frame" }
        : auth?.tab
          ? { "X-Sentinel-Mode": "tab" }
          : {}),
      ...(body === undefined
        ? {}
        : { "Content-Type": "application/json", "X-Sentinel": "1" }),
    },
    ...(body === undefined
      ? {}
      : {
          method: auth?.remove ? "DELETE" : "POST",
          body: JSON.stringify(body),
        }),
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new ApiError(
      typeof detail === "string"
        ? detail
        : detail?.message || "Service unavailable. Try again.",
      response.status,
      detail?.code,
    );
  }
  if (auth?.download) return (await response.blob()) as T;
  return response.json();
}

// A preview relay can answer with its own 401. Only treat the application's
// rejection as an expired session. Never discard a valid tab on a relay error.
export function sessionRejected(error: unknown) {
  return (
    error instanceof ApiError &&
    error.status === 401 &&
    error.code === "session_required"
  );
}

export async function loadWorkspace(
  minutes = 15,
  retry = true,
): Promise<Workspace> {
  try {
    return await api<Workspace>("workspace", { minutes });
  } catch (error) {
    if (!retry || !(error instanceof ApiError) || error.status !== 401)
      throw error;
    await new Promise((resolve) => setTimeout(resolve, 300));
    return api<Workspace>("workspace", { minutes });
  }
}

export async function signIn(
  path: "login" | "register" | "demo",
  body: unknown,
): Promise<Workspace> {
  // An embedded preview may pass a probe cookie and drop a session cookie later.
  const mode = preview
    ? { tab: true }
    : await api<{ probe: string }>("session-probe", {});
  const issued = await api<Profile & { tabToken?: string }>(path, body, mode);
  setTab(issued.tabToken ?? null);
  let workspace: Workspace;
  try {
    workspace = await loadWorkspace();
    const verified = workspace.profile;
    if (verified.username !== issued.username || verified.demo !== issued.demo)
      throw new Error();
  } catch (error) {
    if (sessionRejected(error)) forgetSession();
    throw new Error(
      "Sign-in succeeded, but the dashboard could not load. Reload to reconnect or open the preview in a new tab.",
    );
  }
  return workspace;
}
