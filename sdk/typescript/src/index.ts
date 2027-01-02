export interface CreateExecutionInput {
  runtime: string;
  runtime_version: string;
  source: string;
  idempotency_key: string;
  limits?: Record<string, number>;
  egress?: string[];
}

export interface Execution {
  execution_id: string;
  outcome: string;
  lifecycle: string;
  resources: string;
  evidence: string;
  policy_digest: string;
  exit_code?: number | null;
  stdout?: string;
  stderr?: string;
  error_code?: string | null;
}

export interface ApiKeyMetadata {
  key_id: string;
  expires_at: number;
  created_at: number;
  revoked: boolean;
  replacement_key_id?: string | null;
  scopes: string[];
}

export interface CreatedApiKey {
  key_id: string;
  api_key: string;
  scopes?: string[];
  warning: string;
}

export class ZenboxAPIError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;

  constructor(status: number, code: string, message: string, requestId?: string) {
    super(`${code}: ${message}`);
    this.name = "ZenboxAPIError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export class ZenboxTransportError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ZenboxTransportError";
  }
}

export interface ZenboxOptions {
  apiKey: string;
  baseUrl: string;
  timeoutMs?: number;
}

const MAX_RESPONSE_BYTES = 2 * 1024 * 1024;
const MAX_API_KEY_TTL_SECONDS = 30 * 24 * 60 * 60;
const MAX_KEY_ROTATION_OVERLAP_SECONDS = 24 * 60 * 60;
const API_KEY_SCOPES = new Set([
  "executions:create",
  "executions:read",
  "executions:cancel",
  "api_keys:manage",
]);

async function readLimitedResponse(response: Response): Promise<string> {
  const reader = response.body?.getReader();
  if (!reader) return "";

  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_RESPONSE_BYTES) {
        await reader.cancel().catch(() => undefined);
        throw new ZenboxTransportError("ZENBOX API response exceeded the SDK size limit");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }

  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    throw new ZenboxTransportError("ZENBOX API returned invalid UTF-8");
  }
}

export class Zenbox {
  private readonly apiKey: string;
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(options: ZenboxOptions) {
    if (!options.apiKey || /\s/.test(options.apiKey)) {
      throw new TypeError("apiKey must be a non-empty token without whitespace");
    }

    const parsed = new URL(options.baseUrl);
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname);
    if (
      !["https:", "http:"].includes(parsed.protocol) ||
      (parsed.protocol !== "https:" && !loopback) ||
      parsed.username ||
      parsed.password ||
      parsed.search ||
      parsed.hash
    ) {
      throw new TypeError("baseUrl must be HTTPS (HTTP is allowed only on loopback)");
    }

    const timeoutMs = options.timeoutMs ?? 15_000;
    if (!Number.isSafeInteger(timeoutMs) || timeoutMs <= 0) {
      throw new TypeError("timeoutMs must be a positive safe integer");
    }

    this.apiKey = options.apiKey;
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async createExecution(input: CreateExecutionInput): Promise<Execution> {
    if (
      typeof input.idempotency_key !== "string" ||
      input.idempotency_key.length < 8 ||
      input.idempotency_key.length > 128
    ) {
      throw new TypeError("idempotency_key must contain 8 to 128 characters");
    }

    const { idempotency_key, ...body } = input;
    return this.request<Execution>("POST", "/v1/executions", {
      body,
      headers: { "Idempotency-Key": idempotency_key },
    });
  }

  listApiKeys(): Promise<{ items: ApiKeyMetadata[] }> {
    return this.request<{ items: ApiKeyMetadata[] }>("GET", "/v1/api-keys");
  }

  createApiKey(input: {
    scopes: string[];
    ttl_seconds: number;
  }): Promise<CreatedApiKey> {
    if (
      !Array.isArray(input.scopes) ||
      input.scopes.length === 0 ||
      input.scopes.some((scope) => typeof scope !== "string" || !API_KEY_SCOPES.has(scope)) ||
      new Set(input.scopes).size !== input.scopes.length
    ) {
      throw new TypeError("scopes must be a unique non-empty string list");
    }
    if (
      !Number.isFinite(input.ttl_seconds) ||
      input.ttl_seconds <= 0 ||
      input.ttl_seconds > MAX_API_KEY_TTL_SECONDS
    ) {
      throw new TypeError("ttl_seconds must be a finite positive number");
    }
    return this.request<CreatedApiKey>("POST", "/v1/api-keys", { body: input });
  }

  rotateApiKey(
    keyId: string,
    input: { ttl_seconds: number; overlap_seconds?: number },
  ): Promise<CreatedApiKey> {
    if (
      !Number.isFinite(input.ttl_seconds) ||
      input.ttl_seconds <= 0 ||
      input.ttl_seconds > MAX_API_KEY_TTL_SECONDS
    ) {
      throw new TypeError("ttl_seconds must be finite and within the supported lifetime");
    }
    if (
      input.overlap_seconds !== undefined &&
      (!Number.isFinite(input.overlap_seconds) ||
        input.overlap_seconds < 0 ||
        input.overlap_seconds > MAX_KEY_ROTATION_OVERLAP_SECONDS)
    ) {
      throw new TypeError("overlap_seconds must be a finite non-negative number");
    }
    return this.request<CreatedApiKey>("POST", `${this.apiKeyPath(keyId)}/rotate`, {
      body: input,
    });
  }

  revokeApiKey(keyId: string): Promise<{ key_id: string; revoked: true }> {
    return this.request<{ key_id: string; revoked: true }>("DELETE", this.apiKeyPath(keyId));
  }

  private apiKeyPath(keyId: string): string {
    if (!/^[0-9a-f]{16}$/.test(keyId)) {
      throw new TypeError("keyId must be a 16-character lowercase hex identifier");
    }
    return `/v1/api-keys/${keyId}`;
  }

  getExecution(executionId: string): Promise<Execution> {
    return this.request<Execution>("GET", this.executionPath(executionId));
  }

  cancelExecution(executionId: string): Promise<Execution> {
    return this.request<Execution>("POST", `${this.executionPath(executionId)}/cancel`);
  }

  private executionPath(executionId: string): string {
    if (!executionId || executionId.length > 128) {
      throw new TypeError("executionId must be a non-empty identifier");
    }
    return `/v1/executions/${encodeURIComponent(executionId)}`;
  }

  private async request<T>(
    method: string,
    path: string,
    options: { body?: unknown; headers?: Record<string, string> } = {},
  ): Promise<T> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        method,
        signal: controller.signal,
        headers: {
          Accept: "application/json",
          Authorization: `Bearer ${this.apiKey}`,
          ...(options.body === undefined ? {} : { "Content-Type": "application/json" }),
          ...options.headers,
        },
        ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }),
      });

      const requestId = response.headers.get("X-Request-ID") ?? undefined;
      const raw = await readLimitedResponse(response);

      let payload: unknown;
      try {
        payload = JSON.parse(raw);
      } catch {
        throw new ZenboxTransportError("ZENBOX API returned invalid JSON");
      }

      if (!response.ok) {
        const error =
          typeof payload === "object" && payload !== null && "error" in payload
            ? (payload as { error?: { code?: string; message?: string } }).error
            : undefined;
        throw new ZenboxAPIError(
          response.status,
          error?.code ?? "API_ERROR",
          error?.message ?? "request failed",
          requestId,
        );
      }

      if (typeof payload !== "object" || payload === null || Array.isArray(payload)) {
        throw new ZenboxTransportError("ZENBOX API returned an invalid response object");
      }
      return payload as T;
    } catch (error) {
      if (error instanceof ZenboxAPIError || error instanceof ZenboxTransportError) {
        throw error;
      }
      throw new ZenboxTransportError("ZENBOX API request failed");
    } finally {
      clearTimeout(timer);
    }
  }
}
