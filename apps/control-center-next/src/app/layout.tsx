import type { Metadata, Viewport } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "ZENBOX Control Center",
  description: "The controlled intelligence infrastructure. Isolate. Execute. Prove.",
  applicationName: "ZENBOX",
  robots: { index: false, follow: false },
};
export const viewport: Viewport = { themeColor: "#09090F", width: "device-width", initialScale: 1 };
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en" suppressHydrationWarning><body>{children}</body></html>;
}
