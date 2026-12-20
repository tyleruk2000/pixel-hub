/**
 * A small typed fetch wrapper for the PixelHub API.
 *
 * Every request is same-origin with the session cookie, and every request
 * that changes something sends JSON (the server refuses anything else as a
 * cross-site request defence). Errors are normalised into {@link ApiError}.
 */

export type Method = "GET" | "POST" | "PUT" | "DELETE";

/** Field path (e.g. `"color"`, `"location.latitude"`) → message. */
export type FieldErrors = Readonly<Record<string, string>>;

export class ApiError extends Error {
  readonly status: number;
  readonly fieldErrors: FieldErrors;
  /** Seconds, from `Retry-After` on 429 responses. */
  readonly retryAfter: number | null;

  constructor(status: number, message: string, fieldErrors: FieldErrors = {}, retryAfter: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.retryAfter = retryAfter;
  }
}

export type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

interface ValidationItem {
  readonly loc: readonly (string | number)[];
  readonly msg: string;
}

function isValidationItem(value: unknown): value is ValidationItem {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Record<string, unknown>;
  return Array.isArray(item.loc) && typeof item.msg === "string";
}

/** Strip the request envelope (`body`, and `config` for app configs) from a location. */
function fieldPath(loc: readonly (string | number)[], strip: readonly string[]): string {
  const parts = loc.map(String);
  let start = 0;
  while (start < parts.length && start < strip.length && parts[start] === strip[start]) start += 1;
  return parts.slice(start).join(".");
}

/** Turn an error response body into a message and per-field errors. */
export function parseErrorBody(status: number, body: unknown, strip: readonly string[] = ["body"]): {
  message: string;
  fieldErrors: FieldErrors;
} {
  const detail = typeof body === "object" && body !== null ? (body as Record<string, unknown>).detail : undefined;
  if (typeof detail === "string") return { message: detail, fieldErrors: {} };
  if (Array.isArray(detail)) {
    const fieldErrors: Record<string, string> = {};
    const items = detail.filter(isValidationItem);
    for (const item of items) {
      const path = fieldPath(item.loc, strip);
      fieldErrors[path] ??= item.msg.replace(/^Value error, /, "");
    }
    const first = items[0];
    const message =
      items.length === 1 && first ? `${fieldPath(first.loc, strip) || "Request"}: ${first.msg.replace(/^Value error, /, "")}` : "Some values are not valid.";
    return { message, fieldErrors };
  }
  return { message: statusMessage(status), fieldErrors: {} };
}

function statusMessage(status: number): string {
  if (status === 401) return "Management session expired. Please try again.";
  if (status === 403) return "Not allowed.";
  if (status === 404) return "Not found.";
  if (status === 413) return "That is too large.";
  if (status === 429) return "Too many attempts. Wait a moment.";
  if (status >= 500) return `PixelHub had a problem (HTTP ${status}).`;
  return `Request failed (HTTP ${status}).`;
}

export interface ClientOptions {
  readonly fetch?: FetchLike;
  /** Called on any 401 so management can reconnect. */
  readonly onUnauthorized?: () => void;
}

export interface RequestOptions {
  /** Leading location segments to strip from validation errors. */
  readonly strip?: readonly string[];
}

export class ApiClient {
  private readonly fetchImpl: FetchLike;
  private readonly onUnauthorized: (() => void) | undefined;

  constructor(options: ClientOptions = {}) {
    this.fetchImpl = options.fetch ?? ((input, init) => fetch(input, init));
    this.onUnauthorized = options.onUnauthorized;
  }

  async request<T>(method: Method, path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    const init: RequestInit = { method, credentials: "same-origin", cache: "no-store", headers };
    if (method !== "GET") {
      headers["Content-Type"] = "application/json";
      if (body !== undefined) init.body = JSON.stringify(body);
    }
    let response: Response;
    try {
      response = await this.fetchImpl(path, init);
    } catch {
      throw new ApiError(0, "Cannot reach PixelHub. Check the connection.");
    }
    const text = await response.text();
    let parsed: unknown = undefined;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = undefined;
      }
    }
    if (!response.ok) {
      if (response.status === 401) this.onUnauthorized?.();
      const { message, fieldErrors } = parseErrorBody(response.status, parsed, options.strip);
      const retry = Number(response.headers.get("Retry-After"));
      throw new ApiError(response.status, message, fieldErrors, Number.isFinite(retry) && retry > 0 ? retry : null);
    }
    return parsed as T;
  }

  get<T>(path: string): Promise<T> {
    return this.request<T>("GET", path);
  }
}
