export const sections = ["overview","fleet","terminal","executions","templates","snapshots","security","byoc","observability","access","billing","settings"] as const;
export type Section = (typeof sections)[number];
export type RuntimeStatus = "RUNNING" | "PAUSED" | "STOPPED" | "FAILED" | "PROVISIONING" | "UNKNOWN";
export interface SandboxRecord { id: string; template: string; region: string; status: RuntimeStatus; cpu: number; memory: number; uptime: string; }
export interface TraceRecord { id: string; command: string; sandbox: string; status: "SUCCESS" | "FAILED" | "RUNNING"; duration: string; time: string; }