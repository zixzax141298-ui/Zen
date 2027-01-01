"use client";

import { useMemo, useState } from "react";
import { Activity, ArrowDown, CheckCircle2, CircleAlert, LockKeyhole, Network, ShieldCheck, Workflow, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

type Action = "workspace.read" | "network.egress" | "sandbox.create" | "secret.read";
type Principal = "agent" | "operator";
type Decision = "ALLOW" | "DENY";

const actionLabels: Record<Action, string> = {
  "workspace.read": "Read workspace files",
  "network.egress": "Outbound network request",
  "sandbox.create": "Create sandbox",
  "secret.read": "Read secret reference",
};

function evaluatePolicy(principal: Principal, action: Action): { decision: Decision; rule: string; reason: string } {
  if (action === "workspace.read") return { decision: "ALLOW", rule: "POL-WORKSPACE-READ", reason: "Read-only workspace access is allowed for the assigned agent scope." };
  if (action === "network.egress") return { decision: "DENY", rule: "POL-NETWORK-DENY-DEFAULT", reason: "Outbound network is denied by default; no explicit destination grant exists." };
  if (action === "sandbox.create" && principal === "operator") return { decision: "ALLOW", rule: "POL-OPERATOR-PROVISION", reason: "Operator principal has the preview provisioning permission." };
  if (action === "sandbox.create") return { decision: "DENY", rule: "POL-AGENT-NO-PROVISION", reason: "Agent principal cannot provision new sandboxes." };
  return { decision: "DENY", rule: "POL-SECRET-EXPLICIT-GRANT", reason: "No scoped secret reference or approved grant is present." };
}

function Topology() {
  return (
    <div className="relative overflow-hidden border border-[#303b3e] bg-[#0a1012] p-3 sm:p-5">
      <div className="pointer-events-none absolute inset-0 zen-blueprint-grid opacity-70" />
      <div className="relative mb-3 flex items-center justify-between">
        <p className="font-mono text-[11px] font-bold tracking-[0.16em] text-[#b7ef4a]">POLICY DECISION PATH / 2D MAP</p>
        <span className="font-mono text-[10px] text-[#899799]">LOCAL MODEL</span>
      </div>
      <svg viewBox="0 0 720 178" role="img" aria-label="Governance flow from agent identity through policy engine and runtime enforcement to audit evidence" className="relative z-10 h-auto w-full">
        <defs>
          <pattern id="zen-dots" width="12" height="12" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="1" fill="#536064" /></pattern>
          <linearGradient id="zen-line" x1="0" x2="1"><stop stopColor="#b7ef4a" /><stop offset="1" stopColor="#a78bfa" /></linearGradient>
        </defs>
        <rect width="720" height="178" fill="url(#zen-dots)" opacity=".23" />
        <path d="M142 83 H190 M322 83 H370 M502 83 H550" stroke="url(#zen-line)" strokeWidth="2" strokeDasharray="5 5" fill="none" />
        {[166,346,526].map((x) => <path key={x} d={`M${x} 78 l5 5 -5 5`} stroke="#b7ef4a" strokeWidth="2" fill="none" />)}
        {[
          { x: 12, title: "IDENTITY", sub: "principal / tenant", color: "#a78bfa" },
          { x: 192, title: "POLICY", sub: "rules / scope", color: "#b7ef4a" },
          { x: 372, title: "ENFORCE", sub: "runtime gate", color: "#b7ef4a" },
          { x: 552, title: "EVIDENCE", sub: "decision / audit", color: "#a78bfa" },
        ].map((node) => (
          <g key={node.title}>
            <rect x={node.x} y="43" width="132" height="80" rx="3" fill="#11191c" stroke={node.color} strokeOpacity=".75" />
            <path d={`M${node.x} 56 H${node.x + 132}`} stroke={node.color} strokeOpacity=".8" />
            <circle cx={node.x + 16} cy="43" r="3" fill={node.color} />
            <text x={node.x + 12} y="76" fill="#f3f6f4" fontSize="13" fontWeight="800" letterSpacing="1.1">{node.title}</text>
            <text x={node.x + 12} y="99" fill="#a2afb0" fontSize="10" fontFamily="monospace">{node.sub}</text>
          </g>
        ))}
        <text x="12" y="157" fill="#7e8c8e" fontSize="10" fontFamily="monospace">DECISION MUST BE ENFORCED BEFORE WORKLOAD EXECUTION</text>
      </svg>
    </div>
  );
}

export function GovernancePanel() {
  const [principal, setPrincipal] = useState<Principal>("agent");
  const [action, setAction] = useState<Action>("network.egress");
  const result = useMemo(() => evaluatePolicy(principal, action), [principal, action]);

  return (
    <section className="space-y-4">
      <div className="flex flex-col gap-2 border-l-[3px] border-[#b7ef4a] pl-4">
        <p className="font-mono text-[11px] font-bold tracking-[0.2em] text-[#b7ef4a]">ZEN GOVERNANCE / CONTROL LOGIC</p>
        <h2 className="text-2xl font-black tracking-[-0.04em] text-white sm:text-3xl">Policy decision system</h2>
        <p className="max-w-3xl text-sm leading-6 text-[#a8b3b4]">Inspect how identity, policy rules, enforcement boundaries and audit evidence fit together. The evaluator below is a local demonstration, not a connected authorization service.</p>
      </div>
      <Topology />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(300px,.8fr)]">
        <Card className="border-[#303b3e] bg-[#101619]">
          <CardHeader className="border-b border-[#293438]">
            <div className="flex items-center justify-between gap-3">
              <CardTitle className="text-base font-extrabold tracking-wide text-white">POLICY EVALUATOR</CardTitle>
              <Badge variant="warning">LOCAL SIMULATION</Badge>
            </div>
            <p className="text-xs text-[#899799]">Change the principal and requested action to inspect the deterministic preview decision.</p>
          </CardHeader>
          <CardContent className="space-y-4 pt-5">
            <label className="block space-y-2">
              <span className="font-mono text-[11px] font-bold tracking-wider text-[#aab5b6]">PRINCIPAL</span>
              <select value={principal} onChange={(event) => setPrincipal(event.target.value as Principal)} className="h-11 w-full border border-[#3a474a] bg-[#0a1012] px-3 text-sm font-semibold text-white outline-none focus:border-[#b7ef4a]">
                <option value="agent">AI Agent / scoped identity</option>
                <option value="operator">ZEN Operator / admin identity</option>
              </select>
            </label>
            <label className="block space-y-2">
              <span className="font-mono text-[11px] font-bold tracking-wider text-[#aab5b6]">REQUESTED ACTION</span>
              <select value={action} onChange={(event) => setAction(event.target.value as Action)} className="h-11 w-full border border-[#3a474a] bg-[#0a1012] px-3 text-sm font-semibold text-white outline-none focus:border-[#b7ef4a]">
                {Object.entries(actionLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <div className={`border p-4 ${result.decision === "ALLOW" ? "border-emerald-400/40 bg-emerald-400/[0.06]" : "border-rose-400/40 bg-rose-400/[0.06]"}`}>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  {result.decision === "ALLOW" ? <CheckCircle2 className="text-emerald-300" size={20} /> : <XCircle className="text-rose-300" size={20} />}
                  <span className="font-mono text-xs font-bold tracking-[0.16em] text-[#aab5b6]">POLICY DECISION</span>
                </div>
                <strong className={`text-2xl font-black tracking-wider ${result.decision === "ALLOW" ? "text-emerald-300" : "text-rose-300"}`}>{result.decision}</strong>
              </div>
              <p className="mt-3 text-sm leading-6 text-[#e0e7e5]">{result.reason}</p>
              <p className="mt-3 break-all font-mono text-[11px] text-[#9aa7a8]">RULE ID / {result.rule}</p>
            </div>
          </CardContent>
        </Card>
        <Card className="border-[#303b3e] bg-[#101619]">
          <CardHeader><CardTitle className="text-base font-extrabold tracking-wide text-white">GOVERNANCE CHECKS</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            {[
              { label: "Identity context", state: "PREVIEW", detail: "Local principal selector", icon: LockKeyhole },
              { label: "Policy evaluation", state: "SIMULATED", detail: "Deterministic local rules", icon: Workflow },
              { label: "Runtime enforcement", state: "UNKNOWN", detail: "No enforcement adapter connected", icon: ShieldCheck },
              { label: "Audit persistence", state: "UNKNOWN", detail: "No durable audit service connected", icon: Activity },
            ].map((item) => {
              const Icon = item.icon;
              return <div key={item.label} className="flex items-start gap-3 border border-[#2b3639] bg-[#0b1113] p-3">
                <Icon size={17} className="mt-0.5 shrink-0 text-[#b7ef4a]" />
                <div className="min-w-0 flex-1"><p className="text-sm font-bold text-[#e7ecea]">{item.label}</p><p className="mt-1 text-xs text-[#8e9b9d]">{item.detail}</p></div>
                <span className="shrink-0 font-mono text-[10px] font-bold text-amber-300">{item.state}</span>
              </div>;
            })}
            <div className="border-l-2 border-amber-400 bg-amber-400/[0.06] p-3 text-xs leading-5 text-amber-100/90">
              <CircleAlert size={15} className="mb-1 inline-block" /> A policy decision is not proof of runtime enforcement. Missing evidence remains UNKNOWN.
            </div>
          </CardContent>
        </Card>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {[
          { code: "G0", title: "Runtime identity", note: "Principal binding" },
          { code: "G1", title: "Resource limits", note: "CPU / RAM / PID / time" },
          { code: "G2", title: "Isolation", note: "Network / filesystem / tenant" },
          { code: "G3", title: "Lifecycle safety", note: "Cancel / kill / cleanup" },
          { code: "G4", title: "Control plane", note: "Auth / quota / audit" },
          { code: "G5", title: "Customer assurance", note: "Evidence / onboarding" },
        ].map((gate) => <div key={gate.code} className="border border-[#303b3e] bg-[#101619] p-3">
          <div className="flex items-center justify-between"><span className="font-mono text-lg font-black text-[#b7ef4a]">{gate.code}</span><span className="font-mono text-[10px] font-bold text-amber-300">UNKNOWN</span></div>
          <p className="mt-2 text-sm font-extrabold text-white">{gate.title}</p>
          <p className="mt-1 text-xs text-[#94a1a3]">{gate.note}</p>
        </div>)}
      </div>
    </section>
  );
}
