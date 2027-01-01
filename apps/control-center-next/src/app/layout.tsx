import type {Metadata,Viewport} from "next";
import "./globals.css";
export const metadata:Metadata={title:"ZEN Control Center",description:"The controlled intelligence infrastructure — ZEN execution control plane.",applicationName:"ZEN Control Center",robots:{index:false,follow:false}};
export const viewport:Viewport={themeColor:"#09090b",colorScheme:"dark",width:"device-width",initialScale:1};
export default function RootLayout({children}:{children:React.ReactNode}){return <html lang="en"><body>{children}</body></html>;}