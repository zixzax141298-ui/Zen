"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const usage = Array.from({ length: 24 }, (_, index) => ({
  time: `${String(index).padStart(2, "0")}:00`,
  cpu: Math.round(26 + Math.sin(index / 2.4) * 12 + (index % 5) * 2),
  memory: Math.round(42 + Math.cos(index / 3.1) * 8 + (index % 4)),
}));

export function UsageCharts() {
  return (
    <Card className="min-w-0 overflow-hidden rounded-none border-[#262626] bg-[#0a0a0a] shadow-none">
      <CardHeader className="flex-row items-center justify-between gap-3 border-b border-[#262626] px-3 py-3 sm:px-4">
        <div className="min-w-0">
          <CardTitle className="text-[13px] font-semibold text-[#ededed]">Resource utilization</CardTitle>
          <p className="mt-1 font-mono text-[10px] text-[#777]">SYNTHETIC SERIES / LAST 24 HOURS</p>
        </div>
        <div className="shrink-0 text-right font-mono text-[10px] leading-5">
          <span className="text-[#a78bfa]">CPU</span>
          <span className="px-2 text-[#555]">/</span>
          <span className="text-[#999]">RAM</span>
        </div>
      </CardHeader>
      <CardContent className="h-[190px] min-w-0 p-2 pt-3 sm:h-[220px] sm:px-3">
        <div className="h-full min-w-0 w-full">
          <ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={0}>
            <AreaChart data={usage} margin={{ top: 6, right: 8, left: -24, bottom: 0 }}>
              <defs>
                <linearGradient id="zenCpuFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#8b5cf6" stopOpacity={0.16} />
                  <stop offset="100%" stopColor="#8b5cf6" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#242424" strokeDasharray="2 5" vertical={false} />
              <XAxis
                dataKey="time"
                tick={{ fill: "#777", fontSize: 9, fontFamily: "var(--font-jetbrains-mono)" }}
                tickLine={false}
                axisLine={false}
                interval={5}
              />
              <YAxis
                domain={[0, 100]}
                unit="%"
                tick={{ fill: "#777", fontSize: 9, fontFamily: "var(--font-jetbrains-mono)" }}
                tickLine={false}
                axisLine={false}
                width={34}
              />
              <Tooltip
                contentStyle={{
                  background: "#0a0a0a",
                  border: "1px solid #262626",
                  borderRadius: 0,
                  color: "#ededed",
                  fontFamily: "var(--font-jetbrains-mono)",
                  fontSize: 10,
                }}
              />
              <Area
                type="monotone"
                dataKey="cpu"
                name="CPU"
                stroke="#8b5cf6"
                strokeWidth={1.35}
                fill="url(#zenCpuFill)"
                dot={false}
                activeDot={{ r: 3, fill: "#8b5cf6", stroke: "#000", strokeWidth: 1 }}
              />
              <Area
                type="monotone"
                dataKey="memory"
                name="RAM"
                stroke="#777"
                strokeWidth={1}
                fill="transparent"
                dot={false}
                activeDot={{ r: 2, fill: "#aaa", stroke: "#000", strokeWidth: 1 }}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </CardContent>
    </Card>
  );
}
