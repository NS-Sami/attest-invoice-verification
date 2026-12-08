/** API client.
 *
 * Every error surfaces as an `ApiError` carrying the RFC 7807 body, so callers
 * branch on a stable `type` string rather than parsing prose. Token refresh is
 * handled here and de-duplicated: a page that fires six requests on mount must
 * not perform six refreshes and race itself into a logout.
 */

import type {
  AuditEntry,
  DashboardStats,
  DocumentDetail,
  DocumentSummary,
  FieldPatchResponse,
  LineItemResponse,
  Organization,
  Page,
  Problem,
  TokenPair,
  UploadJob,
  User,
  Vendor,
} from "./types";

const BASE = "/api/v1";
const ACCESS_KEY = "attest.access";
const REFRESH_KEY = "attest.refresh";

export class ApiError extends Error {
  readonly problem: Problem;
  readonly status: number;

  constructor(problem: Problem) {
    super(problem.detail || problem.title);
    this.name = "ApiError";
    this.problem = problem;
    this.status = problem.status;
  }

  /** Field-level messages, for inline form errors. */
  get fieldErrors(): Record<string, string[]> {
    return this.problem.errors ?? {};
  }
}

export const tokens = {
  access: (): string | null => localStorage.getItem(ACCESS_KEY),
  refresh: (): string | null => localStorage.getItem(REFRESH_KEY),
  set(access: string, refresh?: string): void {
    localStorage.setItem(ACCESS_KEY, access);
    if (refresh) localStorage.setItem(REFRESH_KEY, refresh);
  },
  clear(): void {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();

export function onUnauthorized(listener: Listener): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

/** In-flight refresh, shared by every caller that hits a 401 at once. */
let refreshInFlight: Promise<boolean> | null = null;

async function refreshAccessToken(): Promise<boolean> {
  const refresh = tokens.refresh();
  if (!refresh) return false;

  refreshInFlight ??= (async () => {
    try {
      const response = await fetch(`${BASE}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refresh }),
      });
      if (!response.ok) return false;
      const body = (await response.json()) as { access_token: string };
      tokens.set(body.access_token);
      return true;
    } catch {
      return false;
    } finally {
      // Cleared on the next tick so concurrent callers all observe this result.
      queueMicrotask(() => {
        refreshInFlight = null;
      });
    }
  })();

  return refreshInFlight;
}

async function toProblem(response: Response): Promise<Problem> {
  try {
    const body = (await response.json()) as Partial<Problem>;
    return {
      type: body.type ?? "error",
      title: body.title ?? response.statusText,
      status: body.status ?? response.status,
      detail: body.detail ?? response.statusText,
      errors: body.errors ?? {},
    };
  } catch {
    return {
      type: "network_error",
      title: "Could not reach the server",
      status: response.status,
      detail:
        response.status === 0
          ? "Check your connection and try again."
          : response.statusText,
      errors: {},
    };
  }
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  formData?: FormData;
  signal?: AbortSignal;
  /**
   * Return the raw bytes instead of parsing the response.
   *
   * Needed by the exports: the JSON export legitimately responds with
   * `application/json`, and without this the client would parse it into an
   * object — which `URL.createObjectURL` then rejects, so the download
   * silently never happens.
   */
  raw?: boolean;
  /** Internal: prevents a refresh loop. */
  retried?: boolean;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, formData, signal, raw = false, retried = false } = options;

  const headers: Record<string, string> = {};
  const access = tokens.access();
  if (access) headers.Authorization = `Bearer ${access}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers,
      body: formData ?? (body === undefined ? undefined : JSON.stringify(body)),
      signal,
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiError({
      type: "network_error",
      title: "Could not reach the server",
      status: 0,
      detail: "Check your connection and try again.",
      errors: {},
    });
  }

  if (response.status === 401 && !retried && tokens.refresh()) {
    if (await refreshAccessToken()) {
      return request<T>(path, { ...options, retried: true });
    }
    tokens.clear();
    unauthorizedListeners.forEach((listener) => listener());
  }

  if (!response.ok) {
    const problem = await toProblem(response);
    if (problem.status === 401) {
      tokens.clear();
      unauthorizedListeners.forEach((listener) => listener());
    }
    throw new ApiError(problem);
  }

  if (response.status === 204) return undefined as T;
  if (raw) return (await response.blob()) as T;
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("json")) return (await response.blob()) as T;
  return (await response.json()) as T;
}

function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

// ── auth ──────────────────────────────────────────────────────────────────

export const auth = {
  async login(email: string, password: string): Promise<TokenPair> {
    const pair = await request<TokenPair>("/auth/login", {
      method: "POST",
      body: { email, password },
    });
    tokens.set(pair.access_token, pair.refresh_token);
    return pair;
  },

  async register(email: string, password: string, orgName: string): Promise<TokenPair> {
    const pair = await request<TokenPair>("/auth/register", {
      method: "POST",
      body: { email, password, org_name: orgName },
    });
    tokens.set(pair.access_token, pair.refresh_token);
    return pair;
  },

  me: (): Promise<{ user: User; organization: Organization }> => request("/auth/me"),

  logout(): void {
    tokens.clear();
  },
};

// ── documents ─────────────────────────────────────────────────────────────

export interface DocumentFilters {
  status?: string;
  doc_type?: string;
  vendor_id?: string;
  date_from?: string;
  date_to?: string;
  q?: string;
  ids?: string;
  page?: number;
  page_size?: number;
}

export const documents = {
  upload(files: File[], signal?: AbortSignal): Promise<{ jobs: UploadJob[] }> {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request("/documents", { method: "POST", formData: form, signal });
  },

  list: (filters: DocumentFilters = {}): Promise<Page<DocumentSummary>> =>
    request(`/documents${query(filters as Record<string, string>)}`),

  get: (id: string): Promise<DocumentDetail> => request(`/documents/${id}`),

  stats: (): Promise<DashboardStats> => request("/documents/stats"),

  audit: (id: string): Promise<AuditEntry[]> => request(`/documents/${id}/audit`),

  reprocess: (id: string): Promise<{ status: string }> =>
    request(`/documents/${id}/reprocess`, { method: "POST" }),

  approve: (id: string): Promise<{ approved_at: string }> =>
    request(`/documents/${id}/approve`, { method: "POST" }),

  dismissFlag: (id: string, code: string): Promise<DocumentDetail> =>
    request(`/documents/${id}/flags/dismiss`, { method: "POST", body: { code } }),

  remove: (id: string): Promise<void> => request(`/documents/${id}`, { method: "DELETE" }),

  fileUrl: (id: string): string => `${BASE}/documents/${id}/file`,

  pageUrl: (id: string, page: number): string => `${BASE}/documents/${id}/pages/${page}.png`,
};

// ── fields ────────────────────────────────────────────────────────────────

export const fields = {
  patch: (fieldId: string, value: string | null): Promise<FieldPatchResponse> =>
    request(`/fields/${fieldId}`, { method: "PATCH", body: { value } }),
};

export interface LineItemCells {
  description?: string | null;
  quantity?: string | null;
  unit_price?: string | null;
  amount?: string | null;
}

export const lineItems = {
  patch: (documentId: string, itemId: string, cells: LineItemCells): Promise<LineItemResponse> =>
    request(`/documents/${documentId}/line-items/${itemId}`, {
      method: "PATCH",
      body: cells,
    }),

  create: (documentId: string, cells: LineItemCells): Promise<LineItemResponse> =>
    request(`/documents/${documentId}/line-items`, { method: "POST", body: cells }),

  remove: (documentId: string, itemId: string): Promise<LineItemResponse> =>
    request(`/documents/${documentId}/line-items/${itemId}`, { method: "DELETE" }),
};

// ── vendors and exports ───────────────────────────────────────────────────

/**
 * Fetch a protected binary and return an object URL for it.
 *
 * Page images sit behind the same bearer auth as everything else, and an
 * `<img src>` cannot carry an Authorization header — the browser just issues an
 * anonymous GET and renders a broken image. The alternatives were putting a
 * token in the query string (it would leak into server logs, browser history
 * and Referer headers) or making the endpoint public (it serves other people's
 * invoices). Fetching the bytes with the header we already have and handing the
 * tag a blob URL costs one extra request and leaks nothing.
 *
 * The caller owns the returned URL and must `URL.revokeObjectURL` it.
 */
export async function authedObjectUrl(
  pathOrUrl: string,
  signal?: AbortSignal,
): Promise<string> {
  const path = pathOrUrl
    .replace(/^https?:\/\/[^/]+/, "")
    .replace(/^\/api\/v1/, "");
  const blob = await request<Blob>(path, { signal });
  return URL.createObjectURL(blob);
}

export const vendors = {
  list: (): Promise<Vendor[]> => request("/vendors"),
  get: (id: string): Promise<Vendor> => request(`/vendors/${id}`),
  documents: (id: string): Promise<Page<DocumentSummary>> =>
    request(`/vendors/${id}/documents`),
};

export interface ExportSelection {
  document_ids?: string[];
  doc_type?: string;
  vendor_id?: string;
}

async function download(
  path: string,
  selection: ExportSelection,
  filename: string,
): Promise<void> {
  // `raw` is load-bearing: the JSON export responds with application/json, and
  // the default parse would hand createObjectURL an object rather than bytes.
  const blob = await request<Blob>(path, { method: "POST", body: selection, raw: true });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  // Revoked on the next tick so the download has claimed the blob first.
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

export const exports = {
  csv: (selection: ExportSelection): Promise<void> =>
    download("/exports/csv", selection, "attest-export.csv"),
  json: (selection: ExportSelection): Promise<void> =>
    download("/exports/json", selection, "attest-export.json"),
};

export const api = { auth, documents, fields, lineItems, vendors, exports, tokens };
