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
        // State colours (DESIGN.md, "Colors"). wait.ink is the waiting colour for text (5.8 to 1 on white; wait itself is
        // 2.9 to 1, so it is for dots, fills and borders only); research marks the research stage of a project.
        signal: { live: "#2F7D4F", draft: "#64748B",
          wait: { DEFAULT: "#C98A0B", ink: "#8A5D00", tint: "#FFF8E8", line: "#F3C969", mark: "#FBE7B5" },
          fail: { DEFAULT: "#B5342B", dark: "#962A22" },
          research: { DEFAULT: "#7C5CC4", ink: "#5B3FA0", tint: "#EFE9FB" } },
        // The editor's page and the file colours of the Files tree (data files, code files).
        sheet: "#FCFCFB",
        filetype: { data: "#9A5B00", code: "#2D5B8A" },
      },
    },
  },
  plugins: [],
};
export default config;
