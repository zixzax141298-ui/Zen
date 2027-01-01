import type { LucideIcon } from "lucide-react";
import { Activity, Boxes, ChartNoAxesCombined, CircleDollarSign, Command, FileClock, Gauge, KeyRound, Layers3, Network, ShieldCheck, SlidersHorizontal } from "lucide-react";
import type { Section } from "@/types";
export interface NavigationItem { id: Section; label: string; group: "OPERATIONS" | "TRUST & INFRA" | "SYSTEM"; icon: LucideIcon; }
export const navigation: NavigationItem[] = [
{id:"overview",label:"Command overview",group:"OPERATIONS",icon:Gauge},
{id:"fleet",label:"Sandbox fleet",group:"OPERATIONS",icon:Boxes},
{id:"terminal",label:"Operator terminal",group:"OPERATIONS",icon:Command},
{id:"executions",label:"Execution traces",group:"OPERATIONS",icon:Activity},
{id:"templates",label:"Runtime templates",group:"OPERATIONS",icon:Layers3},
{id:"snapshots",label:"Snapshots & recovery",group:"OPERATIONS",icon:FileClock},
{id:"security",label:"Security evidence",group:"TRUST & INFRA",icon:ShieldCheck},
{id:"byoc",label:"BYOC clusters",group:"TRUST & INFRA",icon:Network},
{id:"observability",label:"Logs & metrics",group:"TRUST & INFRA",icon:ChartNoAxesCombined},
{id:"access",label:"API & access",group:"TRUST & INFRA",icon:KeyRound},
{id:"billing",label:"Usage & billing",group:"TRUST & INFRA",icon:CircleDollarSign},
{id:"settings",label:"System settings",group:"SYSTEM",icon:SlidersHorizontal}
];
export const sectionTitles: Record<Section,string> = {
overview:"Command overview",fleet:"Sandbox fleet",terminal:"Operator terminal",executions:"Execution traces",templates:"Runtime templates",snapshots:"Snapshots & recovery",security:"Security evidence",byoc:"BYOC clusters",observability:"Logs & metrics",access:"API & access",billing:"Usage & billing",settings:"System settings"
};