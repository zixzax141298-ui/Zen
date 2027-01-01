import type { Config } from "tailwindcss";
const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: { extend: {
    colors: { background: "hsl(var(--background))", foreground: "hsl(var(--foreground))", panel: "hsl(var(--panel))", border: "hsl(var(--border))", primary: "hsl(var(--primary))" },
    fontFamily: { sans: ["var(--font-sans)", "Inter", "ui-sans-serif", "system-ui"], mono: ["var(--font-mono)", "JetBrains Mono", "ui-monospace", "monospace"] }
  }},
  plugins: []
};
export default config;