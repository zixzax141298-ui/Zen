import type { LucideIcon } from "lucide-react";
import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";

export function MetricCard({
  label,
  value,
  unit,
  detail,
  icon: Icon,
  tone = "violet",
  trend,
}: {
  label: string;
  value: string;
  unit?: string;
  detail: string;
  icon: LucideIcon;
  tone?: "violet" | "emerald" | "amber" | "blue";
  trend?: "up" | "down";
}) {
  const tones = {
    violet: "border-violet-400/20 bg-violet-400/10 text-violet-200",
    emerald: "border-emerald-400/20 bg-emerald-400/10 text-emerald-200",
    amber: "border-amber-400/20 bg-amber-400/10 text-amber-200",
    blue: "border-sky-400/20 bg-sky-400/10 text-sky-200",
  };

  return (
    <Card className="min-h-[132px] border-white/[0.10] bg-[#111518] transition-colors hover:border-white/20">
      <CardContent className="flex h-full min-h-[132px] items-start justify-between gap-3 p-4">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold leading-5 text-zinc-300">{label}</p>
          <div className="mt-2 flex min-w-0 items-baseline gap-1.5">
            <span className="break-words font-mono text-[28px] font-semibold leading-none tracking-[-0.045em] text-white sm:text-[30px]">
              {value}
            </span>
            {unit && <span className="shrink-0 font-mono text-[12px] font-medium text-zinc-400">{unit}</span>}
          </div>
          <p className="mt-3 flex items-start gap-1.5 text-[10px] leading-4 text-zinc-400">
            {trend === "up" ? (
              <ArrowUpRight size={14} className="mt-px shrink-0 text-emerald-300" />
            ) : trend === "down" ? (
              <ArrowDownRight size={14} className="mt-px shrink-0 text-amber-300" />
            ) : null}
            <span>{detail}</span>
          </p>
        </div>
        <span className={"flex h-9 w-9 shrink-0 items-center justify-center rounded-md border " + tones[tone]}>
          <Icon size={17} strokeWidth={1.8} />
        </span>
      </CardContent>
    </Card>
  );
}