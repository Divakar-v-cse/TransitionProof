// One place for every HTTP call. Components never build URLs by hand: if the API moves,
// this file moves, and the compiler finds the rest.
const BASE = import.meta.env.VITE_API_BASE ?? "/api/v1";
const TOKEN_KEY = "tp.access_token";

export type Role = "admin" | "engineer" | "viewer";

export interface User {
  id: number;
  username: string;
  email: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface Project {
  id: number;
  project_name: string;
  cloud_provider: string;
  database_type: string;
  application_name: string | null;
  migration_date: string | null;
  owner_username: string | null;
  description: string | null;
  status: string;
  owner_id: number;
  source_environment: string | null;
  target_environment: string | null;
  created_at: string;
  updated_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const tokenStore = {
  get: (): string | null => localStorage.getItem(TOKEN_KEY),
  set: (token: string): void => localStorage.setItem(TOKEN_KEY, token),
  clear: (): void => localStorage.removeItem(TOKEN_KEY),
};

export const UNAUTHORIZED_EVENT = "tp:unauthorized";

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  formData?: FormData;
  signal?: AbortSignal;
}

function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const url = `${BASE}${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;

  let body: BodyInit | undefined;
  if (options.formData) {
    // Never set Content-Type for FormData: the browser must add the multipart boundary.
    body = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.query), {
      method: options.method ?? "GET",
      headers,
      body,
      signal: options.signal,
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "Cannot reach the API. Check that the backend is running.");
  }

  // A 401 on the login/register endpoints is a rejected password, not an expired
  // session. Treating it as the latter replaced the server's "Email or password is
  // incorrect." with "Your session expired", which is both wrong and confusing on the
  // sign-in form itself.
  const isCredentialCheck = path.startsWith("/auth/login") || path.startsWith("/auth/register");

  if (response.status === 401 && !isCredentialCheck) {
    tokenStore.clear();
    window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    throw new ApiError(401, "unauthorized", "Your session expired. Please sign in again.");
  }

  if (response.status === 204) return undefined as T;

  const isJson = (response.headers.get("content-type") ?? "").includes("application/json");
  const payload: unknown = isJson ? await response.json().catch(() => null) : await response.text();

  if (!response.ok) {
    const record = (payload ?? {}) as Record<string, unknown>;
    // The backend's canonical error envelope is {"error": {code, message, details,
    // request_id, timestamp}}. Reading only FastAPI's {"detail": ...} shape made every
    // 4xx surface as the generic "Request failed." - which is exactly what a short
    // password looked like on the deployed site.
    const envelope = record.error;
    const detail = record.detail;
    let message = "Request failed.";
    let code = typeof record.code === "string" ? record.code : `http_${response.status}`;
    let details: unknown = detail ?? null;

    if (envelope && typeof envelope === "object" && !Array.isArray(envelope)) {
      const err = envelope as Record<string, unknown>;
      if (typeof err.message === "string" && err.message.trim()) message = err.message;
      if (typeof err.code === "string") code = err.code;
      details = err.details ?? null;
      // A validation error carries one entry per bad field. The first message says
      // what to fix, so show it with its field name instead of the generic sentence.
      if (Array.isArray(err.details) && err.details.length > 0) {
        const first = err.details[0] as Record<string, unknown>;
        if (typeof first.message === "string") {
          const field = typeof first.field === "string" ? first.field.split(".").pop() ?? "" : "";
          message = field ? `${field}: ${first.message}` : first.message;
        }
      }
    } else if (typeof detail === "string") {
      message = detail;
    } else if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const obj = detail as Record<string, unknown>;
      if (typeof obj.message === "string") message = obj.message;
      if (typeof obj.code === "string") code = obj.code;
      details = obj;
    } else if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as Record<string, unknown>;
      if (typeof first.msg === "string") message = first.msg;
      code = "validation_error";
    }
    throw new ApiError(response.status, code, message, details);
  }

  return payload as T;
}

/**
 * Authenticated file download through the configured API base.
 *
 * A plain <a href="/api/v1/..."> only works when the frontend and API share an origin (the
 * Vite proxy). On a separately hosted frontend the relative path hits the static site and
 * returns index.html - the download "succeeds" with the wrong bytes. Going through the same
 * BASE + bearer header as every other call fixes that.
 */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const token = tokenStore.get();
  let response: Response;
  try {
    response = await fetch(buildUrl(path), {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the API. Check that the backend is running.");
  }
  if (!response.ok) {
    let message = `Download failed with status ${response.status}`;
    try {
      const payload = (await response.json()) as { error?: { message?: string } };
      if (payload?.error?.message) message = payload.error.message;
    } catch {
      // non-JSON error body: keep the status message
    }
    throw new ApiError(response.status, `http_${response.status}`, message);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}
