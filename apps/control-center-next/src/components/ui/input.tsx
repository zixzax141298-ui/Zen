import * as React from "react";
import {cn} from "@/lib/utils";
export const Input=React.forwardRef<HTMLInputElement,React.InputHTMLAttributes<HTMLInputElement>>(({className,...props},ref)=><input ref={ref} className={cn("h-9 w-full rounded-md border border-border bg-black/20 px-3 text-sm text-zinc-200 outline-none placeholder:text-zinc-600 focus:border-violet-500/60 focus:ring-2 focus:ring-violet-500/10",className)} {...props}/>);
Input.displayName="Input";