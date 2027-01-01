"use client";
import {Button} from "@/components/ui/button";
export default function ErrorPage({reset}:{error:Error&{digest?:string};reset:()=>void}){
return <main className="flex min-h-screen items-center justify-center bg-[#09090b] p-6"><section className="w-full max-w-md rounded-lg border border-border bg-[#121214] p-6"><p className="font-mono text-[10px] tracking-widest text-red-400">CONTROL PLANE / ERROR</p><h1 className="mt-3 text-lg font-semibold text-white">Something went wrong</h1><p className="mt-2 text-sm leading-6 text-zinc-500">The page could not be rendered. No runtime operation was attempted.</p><Button className="mt-5" onClick={()=>reset()}>Try again</Button></section></main>;
}