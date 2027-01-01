"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { X, Shield, Settings2 } from "lucide-react";
import { navigation } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const pathname = usePathname();
  const groups = ["OPERATIONS", "TRUST & INFRA", "SYSTEM"] as const;

  return (
    <>
      <button
        type="button"
        aria-label="Close navigation overlay"
        onClick={onClose}
        className={cn("fixed inset-0 z-30 bg-black/80 lg:hidden", open ? "block" : "hidden")}
      />
      <aside
        aria-label="Primary navigation"
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-[252px] max-w-[85vw] flex-col border-r border-[#262626] bg-[#050505] transition-transform duration-200 lg:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex min-h-[60px] items-center justify-between border-b border-[#262626] px-4">
          <Link href="/overview" onClick={onClose} className="flex min-h-11 items-center gap-3">
            <span className="flex h-8 w-8 items-center justify-center border border-[#8b5cf6]/60 font-mono text-[15px] font-bold text-[#a78bfa]">
              Z/
            </span>
            <span>
              <b className="block text-[13px] font-semibold tracking-[0.1em] text-[#ededed]">
                ZEN<span className="text-[#a78bfa]">.CONTROL</span>
              </b>
              <small className="mt-0.5 block font-mono text-[9px] tracking-[0.1em] text-[#777]">
                EXECUTION CONTROL
              </small>
            </span>
          </Link>
          <Button variant="ghost" size="icon" className="min-h-11 min-w-11 lg:hidden" onClick={onClose} aria-label="Close navigation">
            <X size={17} />
          </Button>
        </div>

        <div className="mx-3 mt-3 flex min-h-11 items-center gap-2 border border-[#262626] px-3">
          <span className="h-1.5 w-1.5 shrink-0 bg-yellow-400" />
          <span className="min-w-0 flex-1 font-mono text-[10px] text-[#999]">BACKEND NOT CONNECTED</span>
          <Badge variant="warning">DEMO</Badge>
        </div>

        <div className="flex-1 overflow-y-auto px-2 pb-3 pt-5">
          {groups.map((group) => (
            <div key={group} className="mb-5">
              <p className="mb-2 px-3 font-mono text-[9px] font-medium tracking-[0.15em] text-[#666]">{group}</p>
              <nav aria-label={group}>
                {navigation.filter((item) => item.group === group).map((item) => {
                  const Icon = item.icon;
                  const active = pathname === `/${item.id}`;
                  return (
                    <Link
                      key={item.id}
                      href={`/${item.id}`}
                      onClick={onClose}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "group mb-0.5 flex min-h-11 items-center gap-3 border-l-2 px-3 text-[12px] transition-colors",
                        active
                          ? "border-[#8b5cf6] bg-[#8b5cf6]/10 text-white"
                          : "border-transparent text-[#999] hover:bg-white/[0.035] hover:text-white",
                      )}
                    >
                      <Icon size={15} strokeWidth={1.7} className={active ? "text-[#a78bfa]" : "text-[#777]"} />
                      <span className="min-w-0 flex-1">{item.label}</span>
                      {item.id === "security" && <span className="h-1.5 w-1.5 bg-yellow-400" />}
                    </Link>
                  );
                })}
              </nav>
            </div>
          ))}
        </div>

        <div className="border-t border-[#262626] p-3">
          <div className="mb-3 flex min-h-11 items-center gap-3 border border-[#262626] px-3">
            <span className="flex h-7 w-7 items-center justify-center border border-[#333] font-mono text-[10px] text-[#bbb]">ZA</span>
            <div className="min-w-0 flex-1">
              <p className="text-[11px] text-[#ddd]">Zen Admin</p>
              <p className="font-mono text-[9px] text-[#666]">LOCAL PREVIEW IDENTITY</p>
            </div>
            <Settings2 size={14} className="text-[#777]" />
          </div>
          <div className="flex items-center justify-between px-1 font-mono text-[9px]">
            <span className="flex items-center gap-2 text-[#888]"><Shield size={12} /> SECURITY POSTURE</span>
            <span className="text-yellow-400">UNKNOWN</span>
          </div>
        </div>
      </aside>
    </>
  );
}
