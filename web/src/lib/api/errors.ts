import { z } from "zod";

export const ValidationFieldErrorSchema = z.object({
  loc: z.array(z.union([z.string(), z.number()])).optional(),
  msg: z.string(),
  type: z.string().optional(),
});

export const ProblemJsonSchema = z.object({
  type: z.string().optional(),
  title: z.string().optional(),
  status: z.number().optional(),
  detail: z.string().optional(),
  instance: z.string().optional(),
  errors: z.array(ValidationFieldErrorSchema).optional(),
});

export type ProblemJson = z.infer<typeof ProblemJsonSchema>;

export class ApiProblemError extends Error {
  readonly status: number;
  readonly code: string;
  readonly title: string;
  readonly detail: string;
  readonly instance?: string;
  readonly requestId?: string;
  readonly retryAfterSeconds?: number;
  readonly fieldErrors: Array<{ loc: Array<string | number>; msg: string; type?: string }>;

  constructor(params: {
    status: number;
    code: string;
    title: string;
    detail: string;
    instance?: string;
    requestId?: string;
    retryAfterSeconds?: number;
    fieldErrors?: Array<{ loc: Array<string | number>; msg: string; type?: string }>;
  }) {
    super(params.detail || params.title);
    this.name = "ApiProblemError";
    this.status = params.status;
    this.code = params.code;
    this.title = params.title;
    this.detail = params.detail;
    this.instance = params.instance;
    this.requestId = params.requestId;
    this.retryAfterSeconds = params.retryAfterSeconds;
    this.fieldErrors = params.fieldErrors ?? [];
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isForbidden(): boolean {
    return this.status === 403;
  }

  get isNotFound(): boolean {
    return this.status === 404;
  }

  get isConflict(): boolean {
    return this.status === 409;
  }

  get isValidation(): boolean {
    return this.status === 422;
  }

  get isRateLimited(): boolean {
    return this.status === 429;
  }
}

export async function parseProblemResponse(response: Response): Promise<ApiProblemError> {
  const requestId = response.headers.get("X-Request-Id") ?? undefined;
  const retryAfterRaw = response.headers.get("Retry-After");
  const retryAfterSeconds = retryAfterRaw ? Number.parseInt(retryAfterRaw, 10) : undefined;

  let rawJson: unknown = null;
  try {
    rawJson = await response.json();
  } catch {
    // Response may be empty or plain text on proxy/502 errors
  }

  const parsed = ProblemJsonSchema.safeParse(rawJson);
  if (parsed.success && (parsed.data.title || parsed.data.detail || parsed.data.type)) {
    const data = parsed.data;
    const typeSlug = data.type?.split(":").pop() ?? `http_${response.status}`;
    return new ApiProblemError({
      status: data.status ?? response.status,
      code: typeSlug,
      title: data.title ?? response.statusText ?? "Request Failed",
      detail: data.detail ?? response.statusText ?? "An unexpected API error occurred.",
      instance: data.instance,
      requestId,
      retryAfterSeconds: Number.isFinite(retryAfterSeconds) ? retryAfterSeconds : undefined,
      fieldErrors: (data.errors ?? []).map((e) => ({
        loc: e.loc ?? [],
        msg: e.msg,
        type: e.type,
      })),
    });
  }

  return new ApiProblemError({
    status: response.status,
    code: `http_${response.status}`,
    title: response.statusText || "HTTP Error",
    detail: `Request failed with status ${response.status}.`,
    requestId,
    retryAfterSeconds: Number.isFinite(retryAfterSeconds) ? retryAfterSeconds : undefined,
  });
}

export function formatApiErrorMessage(err: unknown): string {
  if (err instanceof ApiProblemError) {
    if (err.status === 401) return "Your session has expired or is unauthenticated. Please sign in again.";
    if (err.status === 403) return err.detail || "You do not have permission to perform this action.";
    if (err.status === 404) return err.detail || "Resource not found within your authorised institution scope.";
    if (err.status === 409) return err.detail || "State conflict or concurrent update detected. Refresh and retry.";
    if (err.status === 429) {
      return err.retryAfterSeconds
        ? `Rate limit exceeded. Retry after ${err.retryAfterSeconds}s.`
        : "Rate limit exceeded. Please wait briefly before retrying.";
    }
    if (err.fieldErrors.length > 0) {
      return `${err.detail}: ${err.fieldErrors.map((e) => `${e.loc.join(".") || "field"} — ${e.msg}`).join("; ")}`;
    }
    return err.detail;
  }
  if (err instanceof DOMException && err.name === "AbortError") {
    return "Request was cancelled or timed out.";
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "An unexpected error occurred.";
}
