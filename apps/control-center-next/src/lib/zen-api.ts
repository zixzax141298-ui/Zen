import type { ApiEnvelope, ApiError, CollectionDTO, ExecutionDTO, OverviewDTO, SandboxDTO, SessionDTO, EvidenceDTO, UsageDTO } from "@/lib/zen-api-contracts";
export type ApiResult<T> = { ok: true; status: number; data: T; requestId?: string } | { ok: false; status: number; error: ApiError };
async function get<T>(resource: string): Promise<ApiResult<T>> {
  try {
    const response = await fetch("/api/zen/v1/" + resource, { method: "GET", credentials: "same-origin", cache: "no-store", headers: { accept: "application/json" } });
    const body = await response.json().catch(() => null) as ApiEnvelope<T> | ApiError | null;
    if (!response.ok) {
      const error: ApiError = body && "code" in body ? body : { code: response.status === 503 ? "BACKEND_UNAVAILABLE" : "REQUEST_FAILED", message: "ZEN Control Plane did not return a usable response." };
      return { ok: false, status: response.status, error };
    }
    if (!body || !("data" in body)) return { ok: false, status: 502, error: { code: "INVALID_API_ENVELOPE", message: "The upstream response did not match the ZEN API envelope." } };
    return { ok: true, status: response.status, data: body.data, requestId: body.requestId };
  } catch {
    return { ok: false, status: 0, error: { code: "NETWORK_ERROR", message: "The same-origin ZEN API proxy could not be reached." } };
  }
}
export const zenApi = {
  session: () => get<SessionDTO>("session"),
  overview: () => get<OverviewDTO>("overview"),
  sandboxes: () => get<CollectionDTO<SandboxDTO>>("sandboxes"),
  executions: () => get<CollectionDTO<ExecutionDTO>>("executions"),
  evidence: () => get<CollectionDTO<EvidenceDTO>>("evidence"),
  usage: () => get<UsageDTO>("usage"),
};
