"use client";

import { useMemo, useState } from "react";
import { UsageCharts } from "@/components/usage-charts";
import { Badge } from "@/components/ui/badge";
import type { SandboxRecord } from "@/types";

type Props = {
  fleet: SandboxRecord[];
  onRefresh: () => void;
};

const gates = [
  ["G0", "Runtime path"],
  ["G1", "Resource enforcement"],
  ["G2", "Workload isolation"],
  ["G3", "Lifecycle cleanup"],
  ["G4", "Control plane & billing"],
  ["G5", "Pilot readiness"],
] as const;

function State({ value }: { value: string }) {
  const color =
    value === "RUNNING" ? "text-emerald-400" :
    value === "FAILED" ? "text-red-400" :
    value === "PAUSED" ? "text-yellow-400" : "text-[#8f8f8f]";
  return <span className={`font-mono text-[11px] font-medium ${color}`}>{value}</span>;
}

function Metric({
  label, value, note,
}: {
  label: string;
  value: string;
  note: string;
}) {
  return (
    <div className="min-w-0 p-3 sm:p-4">
      <p className="font-mono text-[10px] uppercase tracking-[0.12em] text-[#8f8f8f]">{label}</p>
      <p className="mt-2 font-mono text-[25px] leading-none tracking-tight text-[#ededed] sm:text-[28px]">{value}</p>
      <p className="mt-2 text-[11px] leading-4 text-[#777]">{note}</p>
    </div>
  );
}

export function OverviewDashboard({ fleet, onRefresh }: Props) {
  const [selectedId, setSelectedId] = useState(fleet[0]?.id ?? "");
  const selected = useMemo(
    () => fleet.find((item) => item.id === selectedId) ?? fleet[0] ?? null,
    [fleet, selectedId],
  );
  const regions = useMemo(() => {
    const grouped = new Map<string, SandboxRecord[]>();
    for (const item of fleet) {
      const items = grouped.get(item.region) ?? [];
      items.push(item);
      grouped.set(item.region, items);
    }
    return [...grouped.entries()];
  }, [fleet]);

  return (
    <div className="space-y-4">
      <div className="flex min-h-9 items-center justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-[19px] font-semibold tracking-tight text-[#ededed] sm:text-[21px]">Command overview</h1>
          <p className="mt-0.5 font-mono text-[10px] text-[#777]">EXECUTION CONTROL / LOCAL FIXTURE</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Badge variant="warning">DEMO DATA</Badge>
          <button
            type="button"
            onClick={onRefresh}
            className="min-h-11 border border-[#262626] px-3 font-mono text-[10px] text-[#bdbdbd] transition-colors hover:border-[#8b5cf6] hover:text-white"
          >
            REFRESH
          </button>
        </div>
      </div>

      <section aria-label="Summary metrics" className="grid grid-cols-2 divide-x divide-y divide-[#262626] border border-[#262626] bg-[#0a0a0a] sm:divide-y-0">
        <Metric label="Active sandboxes" value="03 / 05" note="Local fixture records" />
        <Metric label="Execution success" value="98.4%" note="Illustrative 24h sample" />
        <Metric label="CPU utilization" value="34%" note="Synthetic telemetry" />
        <Metric label="Estimated usage" value="$12.84" note="Billing not connected" />
      </section>

      <section className="border border-[#262626] bg-[#0a0a0a]">
        <div className="flex items-center justify-between border-b border-[#262626] px-3 py-3 sm:px-4">
          <div>
            <h2 className="text-[13px] font-semibold text-[#ededed]">Selected sandbox</h2>
            <p className="mt-0.5 font-mono text-[10px] text-[#777]">LOCAL FIXTURE / READ-ONLY DETAILS</p>
          </div>
          <State value={selected?.status ?? "UNKNOWN"} />
        </div>
        {selected ? (
          <div className="grid gap-4 p-3 sm:grid-cols-[minmax(0,1.1fr)_minmax(180px,.9fr)] sm:p-4">
            <div className="grid min-w-0 grid-cols-2 gap-x-4 gap-y-3">
              <div className="col-span-2 min-w-0">
                <p className="font-mono text-[10px] text-[#777]">SANDBOX ID</p>
                <p className="mt-1 break-all font-mono text-[14px] text-[#ededed]">{selected.id}</p>
              </div>
              <div className="min-w-0">
                <p className="font-mono text-[10px] text-[#777]">REGION</p>
                <p className="mt-1 break-words font-mono text-[11px] text-[#c4c4c4]">{selected.region}</p>
              </div>
              <div className="min-w-0">
                <p className="font-mono text-[10px] text-[#777]">TEMPLATE</p>
                <p className="mt-1 break-words font-mono text-[11px] text-[#c4c4c4]">{selected.template}</p>
              </div>
              <div>
                <p className="font-mono text-[10px] text-[#777]">CPU</p>
                <p className="mt-1 font-mono text-[12px] text-[#ededed]">{selected.cpu} vCPU</p>
              </div>
              <div>
                <p className="font-mono text-[10px] text-[#777]">RAM</p>
                <p className="mt-1 font-mono text-[12px] text-[#ededed]">{selected.memory} GiB</p>
              </div>
            </div>
            <div className="space-y-4 border-t border-[#262626] pt-3 sm:border-l sm:border-t-0 sm:pl-4 sm:pt-0">
              <div>
                <div className="mb-2 flex justify-between font-mono text-[10px]">
                  <span className="text-[#8f8f8f]">CPU ALLOCATION</span>
                  <span className="text-[#d4d4d4]">{selected.cpu} vCPU</span>
                </div>
                <div className="h-1 bg-[#262626]">
                  <div className="h-1 bg-[#8b5cf6]" style={{ width: `${Math.min(100, selected.cpu * 25)}%` }} />
                </div>
              </div>
              <div>
                <div className="mb-2 flex justify-between font-mono text-[10px]">
                  <span className="text-[#8f8f8f]">RAM ALLOCATION</span>
                  <span className="text-[#d4d4d4]">{selected.memory} GiB</span>
                </div>
                <div className="h-1 bg-[#262626]">
                  <div className="h-1 bg-[#777]" style={{ width: `${Math.min(100, selected.memory * 25)}%` }} />
                </div>
              </div>
              <p className="font-mono text-[10px] text-[#777]">UPTIME / {selected.uptime}</p>
              <p className="border-l-2 border-yellow-500/70 pl-2 text-[10px] leading-4 text-[#a3a3a3]">
                Runtime enforcement and live telemetry remain UNKNOWN.
              </p>
            </div>
          </div>
        ) : (
          <p className="p-4 text-xs text-[#8f8f8f]">No sandbox fixture is available.</p>
        )}
      </section>

      <section className="border border-[#262626] bg-[#0a0a0a]">
        <div className="border-b border-[#262626] px-3 py-3 sm:px-4">
          <h2 className="text-[13px] font-semibold text-[#ededed]">Sandbox fleet</h2>
          <p className="mt-0.5 font-mono text-[10px] text-[#777]">SELECT A ROW TO INSPECT / FIXTURE STATE ONLY</p>
        </div>

        <div className="divide-y divide-[#202020] md:hidden">
          {fleet.map((item) => (
            <button
              type="button"
              key={item.id}
              onClick={() => setSelectedId(item.id)}
              aria-pressed={selected?.id === item.id}
              className={`flex min-h-11 w-full items-center justify-between gap-3 px-3 py-3 text-left ${
                selected?.id === item.id ? "bg-[#8b5cf6]/10" : "hover:bg-white/[0.025]"
              }`}
            >
              <span className="min-w-0">
                <span className="block truncate font-mono text-[11px] text-[#dedede]">{item.id}</span>
                <span className="mt-1 block truncate text-[10px] text-[#777]">{item.template} · {item.region}</span>
              </span>
              <span className="shrink-0 text-right">
                <State value={item.status} />
                <span className="mt-1 block font-mono text-[10px] text-[#777]">{item.cpu} CPU / {item.memory} GiB</span>
              </span>
            </button>
          ))}
        </div>

        <div className="hidden overflow-x-auto md:block">
          <table className="w-full table-fixed text-left">
            <thead>
              <tr className="border-b border-[#262626] font-mono text-[10px] text-[#777]">
                <th className="w-[23%] px-4 py-3 font-normal">SANDBOX ID</th>
                <th className="w-[27%] px-4 py-3 font-normal">TEMPLATE</th>
                <th className="w-[20%] px-4 py-3 font-normal">REGION</th>
                <th className="w-[15%] px-4 py-3 font-normal">STATE</th>
                <th className="w-[15%] px-4 py-3 font-normal">CPU / RAM</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#202020]">
              {fleet.map((item) => (
                <tr
                  key={item.id}
                  onClick={() => setSelectedId(item.id)}
                  className={`cursor-pointer text-[11px] hover:bg-white/[0.025] ${
                    selected?.id === item.id ? "bg-[#8b5cf6]/10" : ""
                  }`}
                >
                  <td className="truncate px-4 py-3 font-mono text-[#dedede]">{item.id}</td>
                  <td className="truncate px-4 py-3 text-[#a3a3a3]">{item.template}</td>
                  <td className="truncate px-4 py-3 font-mono text-[#a3a3a3]">{item.region}</td>
                  <td className="px-4 py-3"><State value={item.status} /></td>
                  <td className="px-4 py-3 font-mono text-[#a3a3a3]">{item.cpu} / {item.memory} GiB</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <UsageCharts />

      <section className="border border-[#262626] bg-[#0a0a0a]">
        <div className="border-b border-[#262626] px-3 py-3 sm:px-4">
          <h2 className="text-[13px] font-semibold text-[#ededed]">Topology by region</h2>
          <p className="mt-0.5 font-mono text-[10px] text-[#777]">LOCAL FIXTURE PLACEMENT / NOT LIVE DISCOVERY</p>
        </div>
        <div className="divide-y divide-[#202020]">
          {regions.map(([region, items]) => (
            <div key={region} className="grid gap-2 px-3 py-3 sm:grid-cols-[150px_1fr] sm:px-4">
              <p className="font-mono text-[11px] text-[#bdbdbd]">{region}</p>
              <div className="flex flex-wrap gap-2">
                {items.map((item) => (
                  <button
                    type="button"
                    key={item.id}
                    onClick={() => setSelectedId(item.id)}
                    className="min-h-11 border border-[#262626] px-3 py-2 text-left hover:border-[#8b5cf6]"
                  >
                    <span className="block font-mono text-[10px] text-[#dedede]">{item.id}</span>
                    <span className="mt-1 block"><State value={item.status} /></span>
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="border border-[#262626] bg-[#0a0a0a]">
        <div className="border-b border-[#262626] px-3 py-3 sm:px-4">
          <h2 className="text-[13px] font-semibold text-[#ededed]">Trust Gates</h2>
          <p className="mt-0.5 font-mono text-[10px] text-[#777]">EVIDENCE STATUS / UNKNOWN IS NOT PASS</p>
        </div>
        <div className="grid grid-cols-1 divide-y divide-[#202020] sm:grid-cols-2 sm:divide-x sm:divide-y-0">
          {gates.map(([id, label]) => (
            <div key={id} className="flex min-h-11 items-center gap-3 px-3 py-2.5 sm:px-4">
              <span className="w-7 font-mono text-[11px] text-[#8b5cf6]">{id}</span>
              <span className="min-w-0 flex-1 text-[11px] text-[#bdbdbd]">{label}</span>
              <span className="font-mono text-[10px] text-yellow-400">UNKNOWN</span>
            </div>
          ))}
        </div>
      </section>

      <p className="font-mono text-[10px] leading-5 text-[#666]">
        DEMO DATA · LOCAL FIXTURE · NO RUNTIME API · UNKNOWN ≠ PROVEN
      </p>
    </div>
  );
}
