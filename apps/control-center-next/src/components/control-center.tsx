"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { LucideIcon } from "lucide-react";
import {
  Activity, Boxes, ChevronRight, CircleAlert, Cloud, Cpu, Database, FileCheck,
  Fingerprint, Lock, Menu, Moon, Network, RefreshCw, Search, Server, ShieldCheck,
  Sun, UserCircle, X, ArrowUp,
} from "lucide-react";
import { navigation, sectionTitles } from "@/lib/navigation";
import { zenApi } from "@/lib/zen-api";
import type { OverviewDTO, SandboxDTO, SessionDTO, ExecutionDTO, EvidenceDTO, UsageDTO } from "@/lib/zen-api-contracts";
import type { Section } from "@/types";

type Theme = "light" | "dark";
type Language = "EN" | "ID" | "JA";
type Connection = "CHECKING" | "CONNECTED" | "UNAVAILABLE" | "ERROR";
const copy: Record<Language, { disconnected: string; refresh: string; noData: string; noDataDetail: string; signIn: string }> = {
  EN: { disconnected: "NOT CONNECTED", refresh: "Refresh", noData: "No connected data", noDataDetail: "Connect the ZEN Control Plane to populate this workspace with tenant-scoped records.", signIn: "Authentication unavailable" },
  ID: { disconnected: "BELUM TERHUBUNG", refresh: "Muat ulang", noData: "Belum ada data terhubung", noDataDetail: "Hubungkan ZEN Control Plane untuk mengisi ruang kerja dengan data tenant.", signIn: "Autentikasi belum tersedia" },
  JA: { disconnected: "未接続", refresh: "更新", noData: "接続データがありません", noDataDetail: "ZEN Control Plane を接続するとテナントデータが表示されます。", signIn: "認証は利用できません" },
};
const pageMeta: Record<Section, { eyebrow: string; description: string }> = {
  overview: { eyebrow: "COMMAND DECK / 01", description: "Operational state, execution activity and assurance evidence across your organization." },
  fleet: { eyebrow: "EXECUTION FABRIC / 02", description: "Inspect sandbox lifecycle, resource profiles and tenant-scoped execution environments." },
  terminal: { eyebrow: "OPERATOR WORKSPACE / 03", description: "An authenticated terminal surface. Browser-side shell execution is deliberately unavailable." },
  executions: { eyebrow: "FLIGHT RECORDER / 04", description: "Correlate agent identity, policy decisions, runtime outcomes, artifacts and evidence." },
  templates: { eyebrow: "RUNTIME CATALOG / 05", description: "Versioned runtime profiles and bounded resource presets supplied by the Control Plane." },
  snapshots: { eyebrow: "DURABLE WORKSPACE / 06", description: "Checkpoint inventory, integrity metadata and recovery lifecycle." },
  security: { eyebrow: "EXECUTION ASSURANCE / 07", description: "Policy preview, assurance gates and evidence passport. UI state is never enforcement proof." },
  byoc: { eyebrow: "CUSTOMER INFRASTRUCTURE / 08", description: "Bring Your Own Cloud registration, worker health and infrastructure topology." },
  observability: { eyebrow: "TELEMETRY / 09", description: "Runtime metrics, event timelines and correlated logs from connected sources." },
  access: { eyebrow: "IDENTITY & ACCESS / 10", description: "Agent identity, API key metadata, role assignments and access audit." },
  billing: { eyebrow: "RESOURCE USAGE / 11", description: "Non-financial operational consumption. Monetary amounts are intentionally excluded." },
  settings: { eyebrow: "ORGANIZATION / 12", description: "Workspace preferences, language, appearance and organization configuration." },
};
function updateCardPointer(event: React.PointerEvent<HTMLElement>) {
  if (event.pointerType !== "mouse" || !window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  const rect = event.currentTarget.getBoundingClientRect();
  if (!rect.width || !rect.height) return;

  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  const tiltX = ((y / rect.height) - 0.5) * -4;
  const tiltY = ((x / rect.width) - 0.5) * 4;

  event.currentTarget.style.setProperty("--zen-pointer-x", `${x}px`);
  event.currentTarget.style.setProperty("--zen-pointer-y", `${y}px`);
  event.currentTarget.style.setProperty("--zen-tilt-x", `${tiltX}deg`);
  event.currentTarget.style.setProperty("--zen-tilt-y", `${tiltY}deg`);
}

function resetCardPointer(event: React.PointerEvent<HTMLElement>) {
  event.currentTarget.style.setProperty("--zen-pointer-x", "50%");
  event.currentTarget.style.setProperty("--zen-pointer-y", "50%");
  event.currentTarget.style.setProperty("--zen-tilt-x", "0deg");
  event.currentTarget.style.setProperty("--zen-tilt-y", "0deg");
}

function updateMagneticButton(event: React.PointerEvent<HTMLButtonElement>) {
  if (event.pointerType !== "mouse" || !window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  const rect = event.currentTarget.getBoundingClientRect();
  const dx = (event.clientX - (rect.left + rect.width / 2)) * 0.14;
  const dy = (event.clientY - (rect.top + rect.height / 2)) * 0.14;
  const clamp = (value: number) => Math.max(-6, Math.min(6, value));

  event.currentTarget.style.setProperty("--zen-magnetic-x", `${clamp(dx)}px`);
  event.currentTarget.style.setProperty("--zen-magnetic-y", `${clamp(dy)}px`);
}

function resetMagneticButton(event: React.PointerEvent<HTMLButtonElement>) {
  event.currentTarget.style.setProperty("--zen-magnetic-x", "0px");
  event.currentTarget.style.setProperty("--zen-magnetic-y", "0px");
}

function Badge({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "sage" | "warn" | "gold" }) {
  return <span className={`zen-badge ${tone}`}>{children}</span>;
}
function Card({ title, subtitle, children, action }: { title: string; subtitle?: string; children: React.ReactNode; action?: React.ReactNode }) {
  return <section className="zen-card" onPointerMove={updateCardPointer} onPointerLeave={resetCardPointer}><div className="zen-card-head"><div><div className="zen-card-title">{title}</div>{subtitle && <div className="zen-card-subtitle">{subtitle}</div>}</div>{action}</div><div className="zen-card-body">{children}</div></section>;
}
function Empty({ label, detail }: { label: string; detail: string }) {
  return <div className="zen-empty"><div><Database size={23} strokeWidth={1.5} style={{ margin: "0 auto", opacity: .55 }} /><strong>{label}</strong><span>{detail}</span></div></div>;
}
function Metric({ label, value, detail, icon: Icon, warning = false }: { label: string; value: string; detail: string; icon: LucideIcon; warning?: boolean }) {
  return <div className="zen-card zen-metric" onPointerMove={updateCardPointer} onPointerLeave={resetCardPointer}><div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}><span className="zen-metric-label">{label}</span><Icon size={17} strokeWidth={1.6} style={{ color: warning ? "var(--terracotta)" : "var(--accent)" }} /></div><div className="zen-metric-value">{value}</div><div className="zen-metric-foot">{detail}</div></div>;
}
function Status({ value }: { value: string }) {
  const upper = value.toUpperCase();
  let tone: "neutral" | "sage" | "warn" | "gold" = "neutral";
  if (upper === "PROVEN") tone = "gold";
  else if (["RUNNING", "SUCCEEDED", "AUTHENTICATED"].includes(upper)) tone = "sage";
  else if (["FAILED", "DENY", "ERROR", "UNKNOWN"].includes(upper)) tone = "warn";
  else if (upper === "CONNECTED") tone = "sage";
  return <Badge tone={tone}>{value}</Badge>;
}
function SectionHeading({ section }: { section: Section }) {
  const meta = pageMeta[section];
  return <div style={{ marginBottom: 23 }}><div className="zen-eyebrow">{meta.eyebrow}</div><h1 className="zen-page-title">{sectionTitles[section]}</h1><p className="zen-page-description">{meta.description}</p></div>;
}
function TrustGraph() {
  const nodes = [
    { icon: Fingerprint, title: "Agent", sub: "Identity" },
    { icon: Lock, title: "Policy", sub: "Decision" },
    { icon: Boxes, title: "Sandbox", sub: "Boundary" },
    { icon: Cpu, title: "Runtime", sub: "Execution" },
    { icon: FileCheck, title: "Evidence", sub: "Attestation" },
  ];
  return <div className="zen-flow">{nodes.map(({ icon: Icon, title, sub }) => <div className="zen-flow-node" key={title}><Icon size={19} style={{ color: "var(--sage-strong)" }} /><b>{title}</b><small>{sub}</small></div>)}</div>;
}
function DataTable<T extends Record<string, unknown>>({ rows, columns }: { rows: T[]; columns: Array<{ key: keyof T; label: string }> }) {
  if (!rows.length) return <Empty label="No records returned" detail="The connected service has not supplied records for this view." />;
  return <div className="zen-table-wrap"><table className="zen-table"><thead><tr>{columns.map((column) => <th key={String(column.key)}>{column.label}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={String(row.id ?? index)}>{columns.map((column) => <td key={String(column.key)}>{String(row[column.key] ?? "—")}</td>)}</tr>)}</tbody></table></div>;
}
const endpointBySection: Partial<Record<Section, () => Promise<unknown>>> = {
  overview: () => zenApi.overview(),
  fleet: () => zenApi.sandboxes(),
  executions: () => zenApi.executions(),
  security: () => zenApi.evidence(),
  billing: () => zenApi.usage(),
};

export function ControlCenter({ section }: { section: Section }) {
  const [mobileNav, setMobileNav] = useState(false);
  const [theme, setTheme] = useState<Theme>("dark");
  const [language, setLanguage] = useState<Language>("EN");
  const [connection, setConnection] = useState<Connection>("CHECKING");
  const [session, setSession] = useState<SessionDTO | null>(null);
  const [overview, setOverview] = useState<OverviewDTO | null>(null);
  const [sandboxes, setSandboxes] = useState<SandboxDTO[]>([]);
  const [executions, setExecutions] = useState<ExecutionDTO[]>([]);
  const [evidence, setEvidence] = useState<EvidenceDTO[]>([]);
  const [usage, setUsage] = useState<UsageDTO | null>(null);
  const [query, setQuery] = useState("");
  const [policyAction, setPolicyAction] = useState("network.egress");
  const [policyNetwork, setPolicyNetwork] = useState("DENY");
  const [policySecret, setPolicySecret] = useState("NONE");
  const [policyCpu, setPolicyCpu] = useState("1");
  const [policyPreview, setPolicyPreview] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [showBackToTop, setShowBackToTop] = useState(false);
  const loadGeneration = useRef(0);
  const t = copy[language];
  const router = useRouter();

  useEffect(() => {
    const restore = window.setTimeout(() => {
      const storedTheme = window.localStorage.getItem("zenbox-theme");
      if (storedTheme === "dark" || storedTheme === "light") setTheme(storedTheme);
      const storedLanguage = window.localStorage.getItem("zenbox-language");
      if (storedLanguage === "EN" || storedLanguage === "ID" || storedLanguage === "JA") setLanguage(storedLanguage);
    }, 0);
    return () => window.clearTimeout(restore);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const targets = document.querySelectorAll<HTMLElement>(
      ".zen-content > .zen-grid, .zen-content > .zen-card, .zen-content > .zen-callout",
    );
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    if (reduceMotion || !("IntersectionObserver" in window) || !targets.length) return;

    targets.forEach((target) => target.classList.add("zen-reveal"));

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        });
      },
      { threshold: 0.08, rootMargin: "0px 0px -32px 0px" },
    );

    targets.forEach((target) => observer.observe(target));

    return () => {
      observer.disconnect();
      targets.forEach((target) => target.classList.remove("zen-reveal", "is-visible"));
    };
  }, [section, connection]);

  useEffect(() => {
    const updateScrollState = () => setShowBackToTop(window.scrollY > 480);
    updateScrollState();
    window.addEventListener("scroll", updateScrollState, { passive: true });

    return () => window.removeEventListener("scroll", updateScrollState);
  }, []);

  const chooseTheme = (nextTheme: Theme) => {
    setTheme(nextTheme);
    window.localStorage.setItem("zenbox-theme", nextTheme);
  };
  const chooseLanguage = (nextLanguage: Language) => {
    setLanguage(nextLanguage);
    window.localStorage.setItem("zenbox-language", nextLanguage);
  };

  const loadData = useCallback(async () => {
    const generation = ++loadGeneration.current;
    setRefreshing(true);
    setConnection("CHECKING");

    // Clear the active view before fetching so failed refreshes never leave
    // previously fetched records looking like current Control Plane data.
    if (section === "overview") setOverview(null);
    if (section === "fleet") setSandboxes([]);
    if (section === "executions") setExecutions([]);
    if (section === "security") setEvidence([]);
    if (section === "billing") setUsage(null);

    try {
      const endpoint = endpointBySection[section];
      const [sessionResult, result] = await Promise.all([
        zenApi.session(),
        endpoint ? endpoint() : Promise.resolve(null),
      ]);

      // A slower request from a previous section/refresh must not overwrite
      // the state produced by the most recent request.
      if (generation !== loadGeneration.current) return;

      setSession(sessionResult.ok ? sessionResult.data : null);
      if (endpoint && result) {
        const response = result as { ok: boolean; status?: number; data?: unknown };
        if (response.ok) {
          setConnection("CONNECTED");
          if (section === "overview") setOverview(response.data as OverviewDTO);
          if (section === "fleet") {
            const items = (response.data as { items?: SandboxDTO[] })?.items;
            setSandboxes(Array.isArray(items) ? items : []);
          }
          if (section === "executions") {
            const items = (response.data as { items?: ExecutionDTO[] })?.items;
            setExecutions(Array.isArray(items) ? items : []);
          }
          if (section === "security") {
            const items = (response.data as { items?: EvidenceDTO[] })?.items;
            setEvidence(Array.isArray(items) ? items : []);
          }
          if (section === "billing") setUsage(response.data as UsageDTO);
        } else {
          setConnection(response.status === 503 || response.status === 502 ? "UNAVAILABLE" : "ERROR");
        }
      } else {
        setConnection(sessionResult.ok ? "CONNECTED" : "UNAVAILABLE");
      }
    } finally {
      if (generation === loadGeneration.current) setRefreshing(false);
    }
  }, [section]);

  useEffect(() => {
    const initialLoad = window.setTimeout(() => { void loadData(); }, 0);
    return () => {
      window.clearTimeout(initialLoad);
      loadGeneration.current += 1;
    };
  }, [loadData]);
  const filteredSandboxes = useMemo(() => sandboxes.filter((item) => [item.id, item.name, item.template, item.region, item.state].join(" ").toLowerCase().includes(query.toLowerCase())), [sandboxes, query]);
  const filteredExecutions = useMemo(() => executions.filter((item) => [item.id, item.sandboxId, item.agentId, item.status].join(" ").toLowerCase().includes(query.toLowerCase())), [executions, query]);

  const renderOverview = () => {
    const gates = overview?.assurance.gates ?? [];
    return <>
      <div className="zen-grid zen-grid-4" style={{ marginBottom: 16 }}>
        <Metric label="Sandboxes running" value={overview ? String(overview.sandboxes.running).padStart(2, "0") : "—"} detail={overview ? `${overview.sandboxes.total} total in tenant` : "Awaiting Control Plane"} icon={Boxes} />
        <Metric label="Executions · 24h" value={overview ? String(overview.executions.total24h) : "—"} detail={overview ? `${overview.executions.failed24h} failed` : "No execution telemetry"} icon={Activity} />
        <Metric label="CPU utilization" value={overview?.resources.cpuPercent == null ? "—" : `${overview.resources.cpuPercent}%`} detail="Reported by connected runtime" icon={Cpu} />
        <Metric label="Trust evidence" value={gates.length ? `${gates.filter((gate) => gate.state === "PROVEN").length}/${gates.length}` : "—"} detail="Only independently verified gates" icon={ShieldCheck} warning={!gates.length} />
      </div>
      <div className="zen-grid zen-grid-2" style={{ marginBottom: 16 }}>
        <Card title="Execution Trust Graph" subtitle="Identity → policy → isolation → runtime → evidence"><TrustGraph /></Card>
        <Card title="Assurance gates" subtitle="G0–G5 · UNKNOWN is not PASS">
          {gates.length ? gates.map((gate) => <div className="zen-kv" key={gate.id}><span>{gate.id} · {gate.name}</span><Status value={gate.state} /></div>) : <Empty label={t.noData} detail="No assurance evidence has been received from a connected verifier." />}
        </Card>
      </div>
      <div className="zen-grid zen-grid-2">
        <Card title="Resource Guard" subtitle="Latest enforced resource telemetry">
          {overview ? <><div className="zen-kv"><span>CPU</span><b>{overview.resources.cpuPercent ?? "—"}%</b></div><div className="zen-kv"><span>Memory</span><b>{overview.resources.memoryPercent ?? "—"}%</b></div><div className="zen-kv"><span>Active PIDs</span><b>{overview.resources.activePids ?? "—"}</b></div></> : <Empty label={t.noData} detail={t.noDataDetail} />}
        </Card>
        <Card title="Recent activity" subtitle="Execution events correlated by trace ID"><Empty label={t.noData} detail="No events received. The dashboard does not generate synthetic production activity." /></Card>
      </div>
    </>;
  };
  const renderFleet = () => <>
    <div className="zen-card" style={{ marginBottom: 16 }}><div className="zen-card-body" style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
      <div style={{ flex: "1 1 240px", position: "relative" }}><Search size={14} style={{ position: "absolute", top: 12, left: 11, color: "var(--muted)" }} /><input className="zen-input" style={{ paddingLeft: 34 }} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search sandbox, template or region" /></div>
      <Badge tone="warn">LIFECYCLE COMMANDS DISABLED · API NOT CONNECTED</Badge>
    </div></div>
    <Card title="Sandbox fleet" subtitle="Tenant-scoped runtime inventory"><DataTable rows={filteredSandboxes as unknown as Array<Record<string, unknown>>} columns={[{ key: "id", label: "SANDBOX ID" }, { key: "name", label: "NAME" }, { key: "template", label: "TEMPLATE" }, { key: "region", label: "REGION" }, { key: "state", label: "STATE" }]} /></Card>
  </>;
  const renderExecutions = () => <>
    <div className="zen-card" style={{ marginBottom: 16 }}><div className="zen-card-body" style={{ display: "flex", gap: 12, flexWrap: "wrap" }}><input className="zen-input" style={{ maxWidth: 420 }} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Filter execution, sandbox or agent ID" /><Badge tone="warn">REPLAY DISABLED · ARTIFACT API NOT CONNECTED</Badge></div></div>
    <Card title="Execution Flight Recorder" subtitle="Trace, identity, policy, runtime outcome and evidence"><DataTable rows={filteredExecutions as unknown as Array<Record<string, unknown>>} columns={[{ key: "id", label: "TRACE ID" }, { key: "agentId", label: "AGENT" }, { key: "sandboxId", label: "SANDBOX" }, { key: "status", label: "OUTCOME" }, { key: "policyDecision", label: "POLICY" }, { key: "evidenceState", label: "EVIDENCE" }]} /></Card>
    <div className="zen-grid zen-grid-2" style={{ marginTop: 16 }}><Card title="Replay & compare" subtitle="Input, configuration, output and artifact comparison"><Empty label="Replay service unavailable" detail="Replay requires immutable execution inputs, retained artifacts and an authorized runtime replay endpoint." /></Card><Card title="Trace correlation" subtitle="Correlated event stream"><Empty label="No trace selected" detail="Select a trace after the execution API is connected." /></Card></div>
  </>;
  const renderSecurity = () => <>
    <Card title="Execution Trust Graph" subtitle="Trust boundaries are distinct from UI state"><TrustGraph /></Card>
    <div className="zen-grid zen-grid-2" style={{ marginTop: 16 }}>
      <Card title="Policy Preview & Impact Simulator" subtitle="Preview request shape only · does not execute workloads">
        <label className="zen-muted" style={{ display: "block", fontSize: 11, marginBottom: 5 }}>Requested action</label>
        <select className="zen-select" value={policyAction} onChange={(event) => { setPolicyAction(event.target.value); setPolicyPreview(false); }}><option value="workspace.read">workspace.read</option><option value="network.egress">network.egress</option><option value="sandbox.create">sandbox.create</option><option value="secret.read">secret.read</option></select>
        <div className="zen-grid zen-grid-2" style={{ marginTop: 12 }}>
          <div><label className="zen-muted" style={{ display: "block", fontSize: 11, marginBottom: 5 }}>Network scope</label><select className="zen-select" value={policyNetwork} onChange={(event) => { setPolicyNetwork(event.target.value); setPolicyPreview(false); }}><option value="DENY">Disabled</option><option value="ALLOWLIST">Allowlist</option></select></div>
          <div><label className="zen-muted" style={{ display: "block", fontSize: 11, marginBottom: 5 }}>Secret scope</label><select className="zen-select" value={policySecret} onChange={(event) => { setPolicySecret(event.target.value); setPolicyPreview(false); }}><option value="NONE">None</option><option value="REFERENCES">References only</option></select></div>
        </div>
        <label className="zen-muted" style={{ display: "block", fontSize: 11, margin: "12px 0 5px" }}>Requested CPU cores</label><input className="zen-input" type="number" min="0.1" max="16" step="0.1" value={policyCpu} onChange={(event) => { setPolicyCpu(event.target.value); setPolicyPreview(false); }} />
        <button className="zen-btn primary" style={{ marginTop: 14 }} onPointerMove={updateMagneticButton} onPointerLeave={resetMagneticButton} onClick={() => setPolicyPreview(true)}>Preview policy impact</button>
        {policyPreview && <div className="zen-callout" style={{ marginTop: 14 }}><b>DECISION: UNKNOWN</b><br />No policy decision service is connected. This preview does not authorize or execute the requested action.<div style={{ marginTop: 8, color: "var(--muted)" }}>Request: {policyAction} · network {policyNetwork} · secrets {policySecret} · CPU {policyCpu || "invalid"}</div></div>}
      </Card>
      <Card title="Evidence Passport" subtitle="Evidence records supplied by the connected service">
        {evidence.length ? evidence.map((item) => <div className="zen-kv" key={item.id}><span>{item.kind} · {item.executionId}<small style={{ display: "block", color: "var(--muted)" }}>{item.digest ? `Digest: ${item.digest}` : "No digest supplied"} · {item.createdAt}</small></span><Status value={item.state} /></div>) : <Empty label="No evidence records" detail="No execution evidence has been received. Missing evidence remains UNKNOWN." />}
        <div className="zen-callout" style={{ marginTop: 14 }}>Evidence records are displayed as received. A record or digest alone is not cryptographic attestation or proof of control enforcement.</div>
      </Card>
    </div>
    <div className="zen-grid zen-grid-3" style={{ marginTop: 16 }}>{["Process containment", "Filesystem isolation", "Network denial", "CPU / memory limits", "PID / time limits", "Process cleanup"].map((name) => <div className="zen-card zen-metric" key={name}><div className="zen-metric-label">{name}</div><div style={{ marginTop: 12 }}><Status value="UNKNOWN" /></div></div>)}</div>
  </>;
  const renderTemplates = () => <Card title="Runtime templates" subtitle="Versioned runtime profiles from the service catalog"><Empty label={t.noData} detail="No runtime template catalog is connected. Profiles are not fabricated in the customer workspace." /></Card>;
  const renderSnapshots = () => <Card title="Snapshots & recovery" subtitle="Checkpoint inventory and restore evidence"><Empty label={t.noData} detail="No checkpoint or recovery service is connected. Restore actions remain unavailable." /></Card>;
  const renderTerminal = () => <Card title="Operator terminal" subtitle="Authenticated server-side execution surface"><Empty label="Terminal unavailable" detail="A terminal requires an authenticated session, scoped execution token and connected sandbox. No browser shell simulator is provided." /><div className="zen-callout">Direct browser access to Docker, KVM, host sockets or privileged runtime APIs is prohibited by the product boundary.</div></Card>;
  const renderByoc = () => <div className="zen-grid zen-grid-2"><Card title="Registered clusters" subtitle="Customer-owned infrastructure"><Empty label={t.noData} detail="No BYOC agent registration or signed heartbeat has been received." /></Card><Card title="Cluster topology" subtitle="Control plane ↔ customer worker ↔ sandbox runtime"><div className="zen-flow" style={{ gridTemplateColumns: "repeat(3,minmax(0,1fr))" }}>{[{ icon: Cloud, label: "Control plane" }, { icon: Network, label: "BYOC agent" }, { icon: Server, label: "Runtime" }].map(({ icon: Icon, label }) => <div className="zen-flow-node" key={label}><Icon size={20} /><b>{label}</b><small>NOT CONNECTED</small></div>)}</div></Card></div>;
  const renderObservability = () => <div className="zen-grid zen-grid-2"><Card title="Resource telemetry" subtitle="CPU · memory · PID · duration"><Empty label="Telemetry unavailable" detail="Charts appear only after a connected metrics source returns timestamped samples." /></Card><Card title="Event timeline" subtitle="Correlated logs and lifecycle events"><Empty label="No events received" detail="No synthetic or fabricated logs are displayed." /></Card></div>;
  const renderAccess = () => <div className="zen-grid zen-grid-2"><Card title="Agent identities" subtitle="Tenant-scoped principals and capabilities"><Empty label={t.noData} detail="Identity registry is not connected." /></Card><Card title="API keys & roles" subtitle="Metadata only · secret values are never returned to browsers"><Empty label="Access service unavailable" detail="Key creation, rotation, revocation and RBAC changes require a connected authenticated control-plane API." /><div className="zen-callout" style={{ marginTop: 12 }}>No API key is generated, revealed, stored or simulated in this dashboard.</div></Card></div>;
  const renderUsage = () => <div className="zen-grid zen-grid-2">
    <Card title="Operational consumption" subtitle="Non-financial usage metrics only">
      {usage ? <><div className="zen-kv"><span>Period start</span><b>{usage.periodStart}</b></div><div className="zen-kv"><span>Period end</span><b>{usage.periodEnd}</b></div></> : <Empty label={t.noData} detail="No metering record has been received from the connected Control Plane." />}
    </Card>
    <Card title="Usage dimensions" subtitle="Customer-visible resource facts">
      <div className="zen-kv"><span>Execution duration</span><b>{usage?.executionSeconds ?? "—"} s</b></div>
      <div className="zen-kv"><span>CPU core-seconds</span><b>{usage?.cpuCoreSeconds ?? "—"}</b></div>
      <div className="zen-kv"><span>Memory MiB-seconds</span><b>{usage?.memoryMiBSeconds ?? "—"}</b></div>
      <div className="zen-kv"><span>Storage MiB</span><b>{usage?.storageMiB ?? "—"}</b></div>
      <div className="zen-kv"><span>Network bytes</span><b>{usage?.networkBytes ?? "—"}</b></div>
    </Card>
  </div>;
  const renderSettings = () => <div className="zen-grid zen-grid-2"><Card title="Appearance" subtitle="Local preference"><div className="zen-kv"><span>Theme</span><div className="zen-switch"><button aria-pressed={theme === "light"} onClick={() => chooseTheme("light")}>Light</button><button aria-pressed={theme === "dark"} onClick={() => chooseTheme("dark")}>Dark</button></div></div><div className="zen-kv"><span>Language</span><div className="zen-switch">{(["EN", "ID", "JA"] as const).map((value) => <button key={value} aria-pressed={language === value} onClick={() => chooseLanguage(value)}>{value}</button>)}</div></div></Card><Card title="Organization & session" subtitle="Session-aware identity boundary"><div className="zen-kv"><span>Organization</span><b>{session?.tenant?.name ?? "Unavailable"}</b></div><div className="zen-kv"><span>Identity</span><b>{session?.subject?.displayName ?? t.signIn}</b></div><div className="zen-kv"><span>Session state</span><Status value={session?.authenticated ? "AUTHENTICATED" : "UNKNOWN"} /></div><div className="zen-callout" style={{ marginTop: 14 }}>Login and logout are not simulated. They become available only after session and identity endpoints are implemented and reviewed.</div></Card></div>;

  const pageContent: Record<Section, () => React.ReactNode> = {
    overview: renderOverview, fleet: renderFleet, terminal: renderTerminal, executions: renderExecutions,
    templates: renderTemplates, snapshots: renderSnapshots, security: renderSecurity, byoc: renderByoc,
    observability: renderObservability, access: renderAccess, billing: renderUsage, settings: renderSettings,
  };
  const connectionTone = connection === "CONNECTED" ? "sage" : connection === "CHECKING" ? "neutral" : "warn";

  return <div className="zen-shell">
    <button className={`zen-mobile-overlay ${mobileNav ? "show" : ""}`} aria-label="Close navigation" onClick={() => setMobileNav(false)} />
    <aside className={`zen-sidebar ${mobileNav ? "open" : ""}`}>
      <div className="zen-brand"><div className="zen-logo" aria-hidden="true"><svg width="21" height="21" viewBox="0 0 24 24" fill="none"><path d="M4 5H20L8 19H20" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" /><path d="M4 19H8" stroke="currentColor" strokeWidth="2.2" /></svg></div><div><div style={{ fontWeight: 800, letterSpacing: ".12em", fontSize: 13 }}>ZENBOX</div><div className="zen-muted" style={{ font: "9px var(--font-mono)", letterSpacing: ".1em" }}>CONTROL CENTER</div></div><button className="zen-btn" style={{ marginLeft: "auto", padding: "0 7px" }} onClick={() => setMobileNav(false)} aria-label="Close menu"><X size={14} /></button></div>
      <div className="zen-connection-pill"><span className={`zen-status-dot ${connection === "CONNECTED" ? "connected" : "disconnected"}`} /><div><div style={{ fontSize: 10, fontWeight: 700, letterSpacing: ".06em" }}>CONTROL PLANE</div><div className="zen-muted" style={{ font: "9px var(--font-mono)" }}>{connection === "CONNECTED" ? "CONNECTED" : t.disconnected}</div></div></div>
      <nav className="zen-nav" aria-label="Main navigation">
        {(["OPERATIONS", "TRUST & INFRA", "SYSTEM"] as const).map((group) => <div className="zen-nav-group" key={group}><div className="zen-nav-label">{group}</div>{navigation.filter((item) => item.group === group).map((item) => {
          const Icon = item.icon;
          const active = item.id === section;
          return <Link key={item.id} href={`/${item.id}`} onClick={() => setMobileNav(false)} className={`zen-nav-link ${active ? "active" : ""}`} aria-current={active ? "page" : undefined}><Icon size={16} strokeWidth={1.7} /><span style={{ flex: 1 }}>{item.label}</span>{active && <ChevronRight size={13} />}</Link>;
        })}</div>)}
      </nav>
      <div style={{ padding: "14px 17px", borderTop: "1px solid var(--line)" }}><div className="zen-kv"><span className="zen-muted">SECURITY POSTURE</span><Status value="UNKNOWN" /></div><div className="zen-muted" style={{ fontSize: 9, marginTop: 7 }}>Isolate. Execute. Prove.</div></div>
    </aside>
    <main className="zen-main">
      <header className="zen-topbar">
        <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}><button className="zen-btn" onClick={() => setMobileNav(true)} aria-label="Open navigation" style={{ padding: "0 8px" }}><Menu size={15} /></button><span className="zen-muted" style={{ font: "10px var(--font-mono)", letterSpacing: ".1em" }}>ZENBOX /</span><span style={{ fontSize: 12, fontWeight: 650, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{sectionTitles[section]}</span></div>
        <div style={{ display: "flex", alignItems: "center", gap: 9 }}><Badge tone={connectionTone}>{connection === "CONNECTED" ? "CONNECTED" : connection === "CHECKING" ? "CHECKING" : t.disconnected}</Badge><button className="zen-btn" title={t.refresh} aria-label={t.refresh} disabled={refreshing} onClick={() => void loadData()}><RefreshCw size={14} /></button><div className="zen-switch"><button aria-pressed={theme === "light"} onClick={() => chooseTheme("light")} aria-label="Light theme"><Sun size={13} /></button><button aria-pressed={theme === "dark"} onClick={() => chooseTheme("dark")} aria-label="Dark theme"><Moon size={13} /></button></div><select className="zen-select" style={{ width: 65, minHeight: 30, padding: "0 6px" }} value={language} onChange={(event) => chooseLanguage(event.target.value as Language)} aria-label="Language"><option>EN</option><option>ID</option><option>JA</option></select><button className="zen-btn" title="Account" aria-label="Account session status" onClick={() => router.push("/settings")}><UserCircle size={15} /></button></div>
      </header>
      <div className="zen-content">
        <SectionHeading section={section} />
        {connection !== "CONNECTED" && <div className="zen-callout" style={{ marginBottom: 16, display: "flex", alignItems: "flex-start", gap: 9 }}><CircleAlert size={16} style={{ flex: "0 0 auto", marginTop: 1 }} /><div><b>{connection === "CHECKING" ? "Checking Control Plane connection" : "Control Plane not connected"}</b><div>{connection === "CHECKING" ? "Waiting for the session and service endpoint." : "No verified backend session/data is available. Runtime operations, authentication and enforcement remain unavailable."}</div></div></div>}
        {pageContent[section]()}
        <footer className="zen-footer"><span>ZENBOX CONTROL CENTER · FINAL MVP FOUNDATION</span><span>UNKNOWN ≠ PROVEN · CUSTOMER VIEW CONTAINS NO FINANCIAL DATA</span></footer>
      </div>
      {showBackToTop && (
        <button
          type="button"
          className="zen-back-to-top"
          aria-label="Back to top"
          title="Back to top"
          onClick={() => {
            const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
          }}
        >
          <ArrowUp size={16} />
        </button>
      )}
    </main>
  </div>;
}
