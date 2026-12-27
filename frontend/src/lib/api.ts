/** API base URL. Empty string = same origin (production nginx proxy). */
const BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

// ---------------------------------------------------------------- errors & tokens
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

interface TokenPair {
  access_token: string;
  refresh_token: string;
}

const KEY = "sq_tokens";

export const tokenStore = {
  get(): TokenPair | null {
    try {
      const raw = localStorage.getItem(KEY);
      return raw ? (JSON.parse(raw) as TokenPair) : null;
    } catch {
      return null;
    }
  },
  set(t: TokenPair) {
    try {
      localStorage.setItem(KEY, JSON.stringify(t));
    } catch {
      /* storage unavailable: session lasts until reload */
    }
  },
  clear() {
    try {
      localStorage.removeItem(KEY);
    } catch {
      /* ignore */
    }
  },
};

export const UNAUTHORIZED_EVENT = "sq:unauthorized";

async function errorMessage(r: Response): Promise<string> {
  const body = await r.json().catch(() => ({}));
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, "");
  if (r.status >= 500) return "The server hit an error. Please try again.";
  return `Request failed (${r.status})`;
}

async function refresh(): Promise<boolean> {
  const t = tokenStore.get();
  if (!t) return false;
  try {
    const r = await fetch(`${BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: t.refresh_token }),
    });
    if (!r.ok) return false;
    tokenStore.set(await r.json());
    return true;
  } catch {
    return false;
  }
}

/** fetch with bearer token; retries once after a refresh on 401; signs the user out if the session is dead. */
export async function apiFetch(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const t = tokenStore.get();
  const headers = new Headers(init.headers);
  if (t) headers.set("Authorization", `Bearer ${t.access_token}`);
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError("Can't reach the server. Check your connection and try again.", 0);
  }
  if (res.status === 401 && t) {
    if (retry && (await refresh())) return apiFetch(path, init, false);
    tokenStore.clear();
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  return res;
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await apiFetch(path, init);
  if (!r.ok) throw new ApiError(await errorMessage(r), r.status);
  return (await r.json()) as T;
}

const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const qs = (params: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};

// ---------------------------------------------------------------- auth
export interface Me {
  id: number;
  email: string;
  role: string;
  allowed_schemas: string[];
}

export async function login(email: string, password: string): Promise<void> {
  let r: Response;
  try {
    r = await fetch(`${BASE}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ username: email, password }),
    });
  } catch {
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  if (!r.ok) throw new Error(await errorMessage(r));
  tokenStore.set(await r.json());
}

export async function fetchMe(): Promise<Me | null> {
  try {
    const r = await apiFetch("/auth/me");
    return r.ok ? ((await r.json()) as Me) : null;
  } catch {
    return null;
  }
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await json("/auth/change-password", send("POST", {
    current_password: currentPassword,
    new_password: newPassword,
  }));
}

// ---------------------------------------------------------------- query + streaming
export interface Risk {
  score: number;
  level: "low" | "medium" | "high";
  reasons: string[];
}

export interface ChartSpec {
  type: "bar" | "line" | "scatter";
  x: string;
  y: string[];
}

export interface QueryResult {
  thread_id: string;
  status: "ok" | "error" | "rejected";
  question: string;
  sql: string | null;
  tables: string[];
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  elapsed_ms: number | null;
  warnings: string[];
  insight: string | null;
  chart: ChartSpec | null;
  risk: Risk | null;
  attempts: number;
  error: string | null;
}

export interface ApprovalRequest {
  type: "approval";
  question: string;
  sql: string;
  tables: string[];
  risk: Risk;
  attempts: number;
}

export interface StepEvent {
  node: string;
  [k: string]: unknown;
}

export type StreamEvent =
  | { event: "step"; data: StepEvent }
  | { event: "interrupt"; data: ApprovalRequest }
  | { event: "result"; data: QueryResult }
  | { event: "error"; data: { message: string } };

export async function submitQuery(question: string, conversationId?: string): Promise<string> {
  const r = await json<{ thread_id: string }>("/query", send("POST", { question, conversation_id: conversationId }));
  return r.thread_id;
}

/** Parse a text/event-stream body. Uses fetch (not EventSource) so the Authorization header is sent. */
async function readSSE(res: Response, onEvent: (e: StreamEvent) => void): Promise<void> {
  if (!res.ok) throw new ApiError(await errorMessage(res), res.status);
  if (!res.body) throw new Error("No response body");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.indexOf("\n\n")) !== -1) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) onEvent({ event, data: JSON.parse(data) } as StreamEvent);
    }
  }
}

export async function streamThread(threadId: string, onEvent: (e: StreamEvent) => void): Promise<void> {
  await readSSE(await apiFetch(`/stream/${encodeURIComponent(threadId)}`), onEvent);
}

export async function resumeThread(
  threadId: string,
  action: "approve" | "reject" | "edit",
  sql: string | undefined,
  onEvent: (e: StreamEvent) => void,
): Promise<void> {
  await readSSE(await apiFetch("/resume", send("POST", { thread_id: threadId, action, sql })), onEvent);
}

// ---------------------------------------------------------------- schema
export interface SchemaTable {
  schema_name: string;
  name: string;
  comment: string;
  columns: { name: string; type: string }[];
}

export const fetchSchema = () => json<SchemaTable[]>("/schema");

// ---------------------------------------------------------------- history
export interface HistoryItem {
  id: number;
  thread_id: string;
  user_id: number;
  user_email: string | null;
  question: string;
  sql: string | null;
  status: string;
  row_count: number | null;
  error: string | null;
  created_at: string;
}

export interface Page<T> {
  total: number;
  items: T[];
}

export const fetchHistory = (p: {
  scope: "mine" | "all";
  status?: string;
  q?: string;
  limit: number;
  offset: number;
}) => json<Page<HistoryItem>>(`/history${qs(p)}`);

// ---------------------------------------------------------------- admin
export interface AdminUser {
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface Grant {
  schema_name: string;
  table_name: string;
}

export interface AdminRole {
  id: number;
  name: string;
  description: string;
  user_count: number;
  permissions: Grant[];
}

export interface CatalogTable {
  schema_name: string;
  name: string;
  comment: string;
}

export interface AuditEntry {
  id: number;
  created_at: string;
  user_id: number | null;
  user_email: string | null;
  action: string;
  ip: string | null;
  detail: Record<string, unknown>;
}

export const adminUsers = () => json<AdminUser[]>("/admin/users");
export const adminCreateUser = (b: { email: string; password: string; full_name: string; role: string }) =>
  json<AdminUser>("/admin/users", send("POST", b));
export const adminPatchUser = (id: number, b: Partial<{ role: string; is_active: boolean; password: string }>) =>
  json<AdminUser>(`/admin/users/${id}`, send("PATCH", b));
export const adminRoles = () => json<AdminRole[]>("/admin/roles");
export const adminSetPermissions = (roleId: number, permissions: Grant[]) =>
  json<AdminRole>(`/admin/roles/${roleId}/permissions`, send("PUT", { permissions }));
export const adminCatalog = () => json<CatalogTable[]>("/admin/catalog");
export const adminAudit = (p: { action?: string; limit: number; offset: number }) =>
  json<Page<AuditEntry>>(`/admin/audit${qs(p)}`);
export const adminAuditActions = () => json<string[]>("/admin/audit/actions");

// ---------------------------------------------------------------- target database
export interface DatabaseConfig {
  source: "environment" | "saved";
  host: string | null;
  port: number | null;
  database: string | null;
  username: string | null;
  has_password: boolean;
  ssl_mode: "prefer" | "require" | "disable";
  schemas: string[];
  revision: string;
  updated_at: string | null;
}

export interface DatabaseInput {
  host: string;
  port: number;
  database: string;
  username: string;
  password: string;
  schemas: string;
  ssl_mode: "prefer" | "require" | "disable";
}

export interface DatabaseProbe {
  ok: boolean;
  error: string | null;
  server_version: string | null;
  current_user: string | null;
  database: string | null;
  tables: string[];
  read_only: boolean;
  write_reasons: string[];
}

export const userDatabase = () => json<DatabaseConfig>("/database");
export const userTestDatabase = (b: DatabaseInput) => json<DatabaseProbe>("/database/test", send("POST", b));
export const userSaveDatabase = (b: DatabaseInput) => json<DatabaseConfig>("/database", send("PUT", b));
export const userResetDatabase = () => json<DatabaseConfig>("/database", { method: "DELETE" });
