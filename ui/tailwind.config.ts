import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/studio/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      fontFamily: { studio: ["var(--font-studio)", "system-ui", "sans-serif"] },
      colors: {
        background: "var(--background)",
        foreground: "var(--foreground)",
        // Studio tokens; the design system and its rules are in DESIGN.md at the repository root
        ink: { DEFAULT: "#13243A", soft: "#2A3B52", muted: "#5B6B7F" },
        paper: "#F3F5F7",
        line: "#D8DEE5",
        sea: { DEFAULT: "#0E7470", dark: "#0A5956", tint: "#E3F1F0" },
        signal: { live: "#2F7D4F", wait: "#C98A0B", fail: "#B5342B", draft: "#64748B" },
      },
    },
  },
  plugins: [],
};
export default config;
