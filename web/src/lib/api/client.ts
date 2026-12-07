import { z } from "zod";
import { ApiProblemError, parseProblemResponse } from "./errors";

export interface ApiClientConfig {
  baseUrl?: string;
  getToken: () => Promise<string | null> | string | null;
  getTenantCode?: () => string | null;
  onUnauthorized?: () => void;
  defaultTimeoutMs?: number;
  fetchImpl?: typeof fetch;
  useCookieProxy?: boolean;
}

export interface RequestOptions<T> {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  path: string;
  query?: Record<string, string | number | boolean | null | undefined>;
  body?: unknown;
  idempotencyKey?: string;
  tenantCode?: string | null;
  signal?: AbortSignal;
  timeoutMs?: number;
  schema?: z.ZodType<T>;
  retries?: number;
  responseType?: "json" | "text";
}

function generateUuidV4Fallback(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function buildUrl(
  baseUrl: string,
  path: string,
  query?: Record<string, string | number | boolean | null | undefined>,
): string {
  const cleanBase = baseUrl.replace(/\/+$/, "");
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  if (cleanBase.startsWith("/")) {
    const params = new URLSearchParams();
    if (query) {
      for (const [key, val] of Object.entries(query)) {
        if (val !== undefined && val !== null && val !== "") {
          params.set(key, String(val));
        }
      }
    }
    const qs = params.toString();
    return qs ? `${cleanBase}${cleanPath}?${qs}` : `${cleanBase}${cleanPath}`;
  }
  const url = new URL(`${cleanBase}${cleanPath}`);
  if (query) {
    for (const [key, val] of Object.entries(query)) {
      if (val !== undefined && val !== null && val !== "") {
        url.searchParams.set(key, String(val));
      }
    }
  }
  return url.toString();
}

function mergeSignals(timeoutMs: number, externalSignal?: AbortSignal): {
  signal: AbortSignal;
  cleanup: () => void;
} {
  const controller = new AbortController();
  const timer = setTimeout(() => {
    controller.abort(new DOMException(`Request timed out after ${timeoutMs}ms`, "AbortError"));
  }, timeoutMs);

  const onExternalAbort = () => {
    controller.abort(externalSignal?.reason);
  };
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  return {
    signal: controller.signal,
    cleanup: () => {
      clearTimeout(timer);
      externalSignal?.removeEventListener("abort", onExternalAbort);
    },
  };
}

export class PrahariApiClient {
  private readonly baseUrl: string;
  private readonly getToken: ApiClientConfig["getToken"];
  private readonly getTenantCode?: ApiClientConfig["getTenantCode"];
  private readonly onUnauthorized?: ApiClientConfig["onUnauthorized"];
  private readonly defaultTimeoutMs: number;
  private readonly fetchImpl: typeof fetch;
  private readonly useCookieProxy: boolean;

  constructor(config: ApiClientConfig) {
    this.baseUrl = config.baseUrl ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
    this.getToken = config.getToken;
    this.getTenantCode = config.getTenantCode;
    this.onUnauthorized = config.onUnauthorized;
    this.defaultTimeoutMs = config.defaultTimeoutMs ?? 15_000;
    this.fetchImpl = config.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.useCookieProxy = config.useCookieProxy ?? false;
  }

  async request<T = unknown>(opts: RequestOptions<T>): Promise<T> {
    const method = opts.method ?? "GET";
    const maxRetries = method === "GET" ? (opts.retries ?? 1) : 0;
    let attempt = 0;

    while (true) {
      try {
        return await this.executeOnce(opts);
      } catch (err) {
        const canRetry =
          attempt < maxRetries &&
          err instanceof ApiProblemError &&
          (err.status === 502 || err.status === 503 || err.status === 504);
        if (!canRetry || opts.signal?.aborted) {
          throw err;
        }
        attempt += 1;
        await new Promise((r) => setTimeout(r, 250 * attempt));
      }
    }
  }

  private async executeOnce<T>(opts: RequestOptions<T>): Promise<T> {
    const method = opts.method ?? "GET";
    const url = buildUrl(this.baseUrl, opts.path, opts.query);
    const token = await this.getToken();
    const tenantCode = opts.tenantCode !== undefined ? opts.tenantCode : this.getTenantCode?.();

    const headers = new Headers();
    headers.set("Accept", opts.responseType === "text" ? "text/csv,application/json" : "application/json");
    headers.set("X-Request-Id", generateUuidV4Fallback());

    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    if (tenantCode) {
      headers.set("X-Prahari-Tenant", tenantCode);
    }
    if (this.useCookieProxy && method !== "GET") {
      headers.set("X-Prahari-CSRF", "1");
    }
    if (opts.idempotencyKey) {
      headers.set("Idempotency-Key", opts.idempotencyKey);
    } else if (method === "POST" || method === "PUT") {
      headers.set("Idempotency-Key", generateUuidV4Fallback());
    }

    let bodyInit: BodyInit | undefined;
    if (opts.body !== undefined) {
      headers.set("Content-Type", "application/json");
      bodyInit = JSON.stringify(opts.body);
    }

    const { signal, cleanup } = mergeSignals(opts.timeoutMs ?? this.defaultTimeoutMs, opts.signal);
    try {
      const response = await this.fetchImpl(url, {
        method,
        headers,
        body: bodyInit,
        signal,
        credentials: this.useCookieProxy ? "same-origin" : "omit",
      });

      if (!response.ok) {
        const problem = await parseProblemResponse(response);
        if (problem.status === 401) {
          this.onUnauthorized?.();
        }
        throw problem;
      }

      if (opts.responseType === "text") {
        const textData = await response.text();
        return textData as unknown as T;
      }

      const jsonData: unknown = await response.json();
      if (opts.schema) {
        return opts.schema.parse(jsonData);
      }
      return jsonData as T;
    } catch (err) {
      if (err instanceof ApiProblemError) {
        throw err;
      }
      if (err instanceof DOMException && err.name === "AbortError") {
        throw new ApiProblemError({
          status: 408,
          code: "request_timeout",
          title: "Request Timeout",
          detail: err.message || "The request timed out or was cancelled.",
        });
      }
      if (err instanceof z.ZodError) {
        throw new ApiProblemError({
          status: 500,
          code: "response_schema_mismatch",
          title: "Response Schema Error",
          detail: `Backend response failed contract validation: ${err.issues.map((i) => i.path.join(".")).join(", ")}`,
        });
      }
      throw new ApiProblemError({
        status: 503,
        code: "network_error",
        title: "Backend Unavailable",
        detail: err instanceof Error ? err.message : "Failed to reach PRAHARI backend API.",
      });
    } finally {
      cleanup();
    }
  }

  get<T>(path: string, opts?: Omit<RequestOptions<T>, "method" | "path">): Promise<T> {
    return this.request({ ...opts, method: "GET", path });
  }

  post<T>(path: string, body?: unknown, opts?: Omit<RequestOptions<T>, "method" | "path" | "body">): Promise<T> {
    return this.request({ ...opts, method: "POST", path, body });
  }

  put<T>(path: string, body?: unknown, opts?: Omit<RequestOptions<T>, "method" | "path" | "body">): Promise<T> {
    return this.request({ ...opts, method: "PUT", path, body });
  }

  delete<T>(path: string, opts?: Omit<RequestOptions<T>, "method" | "path">): Promise<T> {
    return this.request({ ...opts, method: "DELETE", path });
  }
}
