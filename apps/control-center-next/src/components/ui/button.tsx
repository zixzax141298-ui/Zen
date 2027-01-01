"use client";
import * as React from "react";
import {Slot} from "@radix-ui/react-slot";
import {cva,type VariantProps} from "class-variance-authority";
import {cn} from "@/lib/utils";
const styles=cva("inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 disabled:pointer-events-none disabled:opacity-40",{variants:{variant:{default:"bg-violet-500 text-white hover:bg-violet-400",secondary:"border border-border bg-white/[0.03] text-zinc-200 hover:bg-white/[0.07]",ghost:"text-zinc-400 hover:bg-white/[0.06] hover:text-white",danger:"bg-red-500/10 text-red-300 hover:bg-red-500/20",outline:"border border-border text-zinc-200 hover:bg-white/[0.05]"},size:{default:"h-9 px-3",sm:"h-8 px-2.5 text-xs",icon:"h-9 w-9",lg:"h-10 px-5"}},defaultVariants:{variant:"default",size:"default"}});
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement>,VariantProps<typeof styles>{asChild?:boolean}
export const Button=React.forwardRef<HTMLButtonElement,ButtonProps>(({className,variant,size,asChild=false,...props},ref)=>{const Component=asChild?Slot:"button";return <Component ref={ref} className={cn(styles({variant,size,className}))} {...props}/>;});
Button.displayName="Button";