export type AssuranceState = "PROVEN" | "FAILED" | "UNKNOWN";
export type SandboxState = "PROVISIONING" | "RUNNING" | "PAUSED" | "STOPPED" | "FAILED" | "UNKNOWN";
export interface ApiError { code: string; message: string; requestId?: string }
export interface ApiEnvelope<T> { data: T; requestId?: string; generatedAt?: string }
export interface SessionDTO { authenticated: boolean; subject?: { id: string; displayName: string }; tenant?: { id: string; name: string }; roles?: string[] }
export interface OverviewDTO {
  generatedAt: string;
  sandboxes: { total: number; running: number; paused: number; stopped: number; failed: number };
  executions: { total24h: number; succeeded24h: number; failed24h: number; successRatePercent: number };
  resources: { cpuPercent: number | null; memoryPercent: number | null; activePids: number | null };
  assurance: { gates: Array<{ id: string; name: string; state: AssuranceState; evidenceRef?: string }> };
}
export interface SandboxDTO { id: string; name: string; template: string; region: string; state: SandboxState; resources: { cpuCores: number; memoryMiB: number; pidLimit: number; timeoutSeconds: number }; createdAt: string; updatedAt: string }
export interface ExecutionDTO { id: string; sandboxId: string; agentId: string; status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED"; createdAt: string; durationMs?: number; runtimeVersion?: string; policyDecision: "ALLOW" | "DENY" | "UNKNOWN"; evidenceState: AssuranceState }
export interface EvidenceDTO { id: string; executionId: string; kind: string; state: AssuranceState; createdAt: string; digest?: string }
export interface UsageDTO { periodStart: string; periodEnd: string; executionSeconds: number; cpuCoreSeconds: number; memoryMiBSeconds: number; storageMiB: number; networkBytes: number }
export type CollectionDTO<T> = { items: T[]; nextCursor?: string | null };
/** Customer DTOs intentionally contain no pricing, invoice, cost, or payment fields. */
