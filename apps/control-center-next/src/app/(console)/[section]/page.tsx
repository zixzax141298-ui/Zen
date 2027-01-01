import {notFound} from "next/navigation";
import {ControlCenter} from "@/components/control-center";
import {sections,type Section} from "@/types";
export function generateStaticParams(){return sections.map(section=>({section}));}
export default async function SectionPage({params}:{params:Promise<{section:string}>}){
const {section}=await params;
if(!sections.includes(section as Section))notFound();
return <ControlCenter section={section as Section}/>;
}