import type { SandboxRecord, TraceRecord } from "@/types";
export const sandboxFixtures: SandboxRecord[] = [
{id:"sbx-a91f20",template:"python-312-base",region:"id-jkt-lab",status:"RUNNING",cpu:1,memory:1,uptime:"00:18:42"},
{id:"sbx-b72d11",template:"node-20-agent",region:"sg-edge-01",status:"RUNNING",cpu:2,memory:2,uptime:"00:09:16"},
{id:"sbx-c43e08",template:"browser-agent",region:"id-jkt-lab",status:"PAUSED",cpu:1,memory:2,uptime:"01:02:31"},
{id:"sbx-d81a52",template:"python-311-data",region:"sg-edge-01",status:"RUNNING",cpu:1,memory:2,uptime:"00:31:08"},
{id:"sbx-e05f39",template:"base-minimal",region:"id-jkt-lab",status:"STOPPED",cpu:1,memory:1,uptime:"00:00:00"}
];
export const traceFixtures: TraceRecord[] = [
{id:"tr-8f31a2",command:"npm test",sandbox:"sbx-b72d11",status:"SUCCESS",duration:"2.14s",time:"21:03:18"},
{id:"tr-7d22c9",command:"analyze.py",sandbox:"sbx-a91f20",status:"SUCCESS",duration:"1.82s",time:"21:01:44"},
{id:"tr-6c11b8",command:"browser task",sandbox:"sbx-c43e08",status:"FAILED",duration:"8.42s",time:"20:58:09"},
{id:"tr-5a04e7",command:"parse_docs.py",sandbox:"sbx-d81a52",status:"SUCCESS",duration:"3.06s",time:"20:51:32"},
{id:"tr-4e98d1",command:"agent bootstrap",sandbox:"sbx-b72d11",status:"SUCCESS",duration:"0.94s",time:"20:44:11"}
];
export const evidenceFixtures = ["Runtime isolation","Filesystem isolation","Network isolation","CPU enforcement","Memory / OOM enforcement","PID enforcement","Process-tree termination","Secret isolation","Cleanup verification"].map(name => ({name,status:"UNKNOWN" as const,evidence:"No connected evidence source"}));
export const templateFixtures = [
{name:"base-minimal",runtime:"Linux base",cpu:"1 vCPU",memory:"1 GiB",description:"Minimal isolated base image"},
{name:"node-20-agent",runtime:"Node.js 20",cpu:"1 vCPU",memory:"1–2 GiB",description:"Node agent execution profile"},
{name:"python-312-base",runtime:"Python 3.12",cpu:"1 vCPU",memory:"1–2 GiB",description:"General Python execution profile"},
{name:"browser-agent",runtime:"Chromium target",cpu:"2 vCPU",memory:"2 GiB",description:"Browser automation profile"},
{name:"python-311-data",runtime:"Python 3.11",cpu:"2 vCPU",memory:"2–4 GiB",description:"Data processing profile"}
];