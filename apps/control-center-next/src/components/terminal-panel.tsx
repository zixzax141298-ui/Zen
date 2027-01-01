"use client";
import {useEffect,useRef} from "react";
import "@xterm/xterm/css/xterm.css";
import {Card,CardContent,CardHeader,CardTitle} from "@/components/ui/card";
const commands:Record<string,string[]>={help:["Available preview commands:","  help       Show this help","  status     Show demo control-plane state","  fleet      List local fixture sandboxes","  evidence   Show security evidence posture","  clear      Clear terminal","No shell, subprocess, network or user-code execution is available."],status:["CONTROL PLANE : DISCONNECTED","DATA SOURCE    : LOCAL FIXTURES","RUNTIME        : UNKNOWN","SECURITY       : UNKNOWN","MODE           : DEMO"],fleet:["sbx-a91f20 RUNNING python-312-base","sbx-b72d11 RUNNING node-20-agent","sbx-c43e08 PAUSED browser-agent","sbx-d81a52 RUNNING python-311-data","sbx-e05f39 STOPPED base-minimal"],evidence:["Runtime isolation       UNKNOWN","Filesystem isolation     UNKNOWN","Network isolation        UNKNOWN","Resource enforcement     UNKNOWN","Process cleanup          UNKNOWN","No independent evidence source connected."]};
export function TerminalPanel(){
const host=useRef<HTMLDivElement>(null);
useEffect(()=>{
const container=host.current;
if(!container)return;
let disposed=false;
let cleanup=()=>{};
void Promise.all([import("@xterm/xterm"),import("@xterm/addon-fit")]).then(([terminalModule,fitModule])=>{
if(disposed)return;
const terminal=new terminalModule.Terminal({cursorBlink:true,convertEol:true,fontFamily:"ui-monospace, monospace",fontSize:11,lineHeight:1.45,theme:{background:"#09090b",foreground:"#d4d4d8",cursor:"#a78bfa",selectionBackground:"#6d28d966"}});
const fit=new fitModule.FitAddon();
terminal.loadAddon(fit);terminal.open(container);fit.fit();
terminal.writeln("\\x1b[38;5;141mZEN OPERATOR TERMINAL\\x1b[0m  \\x1b[90mLOCAL PREVIEW / NO BACKEND\\x1b[0m");
terminal.writeln("\\x1b[90mType help to inspect the read-only command allowlist.\\x1b[0m");
let input="";
const prompt=()=>terminal.write("\\r\\n\\x1b[38;5;141mzen-preview\\x1b[0m:\\x1b[90m~\\x1b[0m$ ");
prompt();
const listener=terminal.onData(data=>{for(const char of data){if(char==="\\r"){const command=input.trim().toLowerCase();if(command==="clear")terminal.clear();else if(Object.prototype.hasOwnProperty.call(commands,command))commands[command].forEach(line=>terminal.writeln(line));else if(command)terminal.writeln("\\x1b[33mCommand not allowed. Type help.\\x1b[0m");input="";prompt();}else if(char==="\\u007f"){if(input.length){input=input.slice(0,-1);terminal.write("\\b \\b");}}else if(char>=" "&&char<="~"&&input.length<80){input+=char;terminal.write(char);}}});
const observer=new ResizeObserver(()=>fit.fit());observer.observe(container);
cleanup=()=>{observer.disconnect();listener.dispose();terminal.dispose();};
}).catch(()=>{
if(!disposed)container.textContent="Terminal preview failed to initialize. No command was executed.";
});
return ()=>{disposed=true;cleanup();};
},[]);
return <Card className="overflow-hidden"><CardHeader className="flex-row items-center justify-between border-b border-border py-3"><div><CardTitle>Operator terminal</CardTitle><p className="mt-1 text-[10px] text-zinc-600">Allowlisted local preview commands only</p></div><span className="font-mono text-[9px] text-amber-400">● DISCONNECTED</span></CardHeader><CardContent className="p-3"><div ref={host} className="h-[340px] w-full overflow-hidden rounded-md border border-zinc-800 bg-[#09090b] p-2"/></CardContent></Card>;
}