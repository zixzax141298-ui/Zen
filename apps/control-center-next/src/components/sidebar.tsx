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
        aria-label="Close navigation overlay"
        onClick={onClose}
        className={cn("fixed inset-0 z-30 bg-black/75 backdrop-blur-sm lg:hidden", open ? "block" : "hidden")}
      />
      <aside className={cn(
        "fixed inset-y-0 left-0 z-40 flex w-[272px] flex-col border-r border-[#283033] bg-[#0d1113] transition-transform lg:translate-x-0",
        open ? "translate-x-0" : "-translate-x-full"
      )}>
        <div className="flex h-[76px] items-center justify-between border-b border-[#283033] px-5">
          <Link href="/overview" onClick={onClose} className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center border border-[#b7ef4a]/45 bg-[#b7ef4a]/10 font-mono text-lg font-bold text-[#b7ef4a]">
              Z<span className="text-white">/</span>
            </span>
            <span>
              <b className="block text-[15px] font-extrabold tracking-[0.13em] text-white">
                ZEN<span className="text-[#b7ef4a]">.CONTROL</span>
              </b>
              <small className="mt-0.5 block font-mono text-[10px] tracking-[0.16em] text-[#849093]">
                EXECUTION CONTROL PLANE
              </small>
            </span>
          </Link>
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={onClose} aria-label="Close navigation">
            <X size={18} />
          </Button>
        </div>

        <div className="mx-4 mt-4 flex items-center gap-3 border border-[#b7ef4a]/25 bg-[#b7ef4a]/[0.055] px-3 py-3">
          <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-[#b7ef4a]" />
          <div className="min-w-0 flex-1">
            <p className="text-[12px] font-bold tracking-[0.1em] text-[#d5f7a0]">PREVIEW ENVIRONMENT</p>
            <p className="mt-0.5 truncate font-mono text-[11px] text-[#9ba7a8]">BACKEND NOT CONNECTED</p>
          </div>
          <Badge variant="warning">DEMO</Badge>
        </div>

        <div className="flex-1 overflow-y-auto px-3 pb-4 pt-6">
          {groups.map((group) => (
            <div key={group} className="mb-7">
              <p className="mb-2.5 px-3 font-mono text-[11px] font-bold tracking-[0.17em] text-[#788588]">
                {group}
              </p>
              <nav aria-label={group}>
                {navigation.filter((item) => item.group === group).map((item) => {
                  const Icon = item.icon;
                  const active = pathname === "/" + item.id;
                  return (
                    <Link
                      key={item.id}
                      href={"/" + item.id}
                      onClick={onClose}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "group mb-1 flex min-h-[44px] items-center gap-3 border-l-2 px-3 text-[14px] font-semibold transition-colors",
                        active
                          ? "border-[#b7ef4a] bg-[#b7ef4a]/[0.085] text-white"
                          : "border-transparent text-[#a4afb0] hover:border-[#647276] hover:bg-white/[0.035] hover:text-white"
                      )}
                    >
                      <Icon size={17} strokeWidth={1.8} className={active ? "text-[#b7ef4a]" : "text-[#819093] group-hover:text-[#c5d0d0]"} />
                      <span className="flex-1">{item.label}</span>
                      {item.id === "security" && <span className="h-2 w-2 rounded-full bg-amber-400" />}
                    </Link>
                  );
                })}
              </nav>
            </div>
          ))}
        </div>

        <div className="border-t border-[#283033] p-4">
          <div className="mb-4 flex items-center gap-3 border border-[#283033] bg-white/[0.025] p-3">
            <span className="flex h-9 w-9 items-center justify-center border border-[#536064] bg-[#20282b] text-[12px] font-bold text-[#e0e8e7]">ZA</span>
            <div className="min-w-0 flex-1">
              <p className="text-[14px] font-bold text-[#e3e9e8]">Zen Admin</p>
              <p className="mt-0.5 font-mono text-[11px] text-[#879496]">LOCAL PREVIEW IDENTITY</p>
            </div>
            <Settings2 size={16} className="text-[#879496]" />
          </div>
          <div className="flex items-center justify-between px-1 text-[11px]">
            <span className="flex items-center gap-2 font-mono tracking-[0.08em] text-[#9ba7a8]">
              <Shield size={14} /> SECURITY POSTURE
            </span>
            <span className="font-mono font-bold text-amber-300">UNKNOWN</span>
          </div>
        </div>
      </aside>
    </>
  );
}
