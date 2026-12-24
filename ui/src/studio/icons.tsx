// Line icons for Studio, drawn on a 20 by 20 grid with a 1.6 stroke so they sit evenly beside 14 px text.
import type { SVGProps } from "react";

const PATHS: Record<string, string> = {
  home: "M3.5 9 10 3.5 16.5 9v7.5h-4.5v-5h-4v5H3.5z",
  brainstorm: "M10 2.8a5 5 0 0 0-3 9v1.7h6v-1.7a5 5 0 0 0-3-9ZM7.8 16.2h4.4M8.6 18h2.8",
  projects: "M2.8 5.5h5l1.6 1.8h7.8v8.9H2.8zM2.8 5.5V4h5",
  explorer: "M3 3.5h5v4H3zM12 7.5h5v4h-5zM12 13.5h5v4h-5zM5.5 7.5v8h6.5M5.5 9.5h6.5",
  write: "M13.8 3.4 16.6 6.2 7.2 15.6 3.6 16.4 4.4 12.8zM12.2 5l2.8 2.8",
  images: "M3 4h14v12H3zM3 13.5l4-4 3 3 2.2-2.2L17 15M12.8 7.6a.9.9 0 1 0 .01 0",
  calendar: "M3.5 5h13v11.5h-13zM3.5 8.5h13M7 3v3.5M13 3v3.5",
  comments: "M3.5 4.5h13v8.5H9l-3.6 3v-3H3.5z",
  insights: "M3.5 16.5h13M5.5 13.5v-3M9 13.5V6.5M12.5 13.5v-5M16 13.5V4",
  logs: "M4 5h12M4 10h12M4 15h8",
  settings: "M10 7.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6ZM10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4",
  bell: "M5 13.5V9a5 5 0 0 1 10 0v4.5l1.5 1.5h-13zM8.3 17a1.9 1.9 0 0 0 3.4 0",
  refresh: "M16 10a6 6 0 1 1-1.8-4.3M16 3.5v3.5h-3.5",
  filter: "M3 5h14M5.5 10h9M8 15h4",
  plus: "M10 4v12M4 10h12",
  check: "M4.5 10.5 8.2 14 15.5 6.5",
  close: "M5 5l10 10M15 5 5 15",
  chevron: "M8 5l5 5-5 5",
  down: "M5 8l5 5 5-5",
  external: "M11 4h5v5M16 4l-7 7M14 11.5V16H4V6h4.5",
  clock: "M10 3.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM10 6.5V10l2.5 1.5",
  alert: "M10 3.5 17 16H3zM10 8v3.5M10 13.6v.1",
  reply: "M8 5 3.5 9.5 8 14M3.5 9.5h8a5 5 0 0 1 5 5v1",
  search: "M8.8 3.5a5.3 5.3 0 1 0 0 10.6 5.3 5.3 0 0 0 0-10.6ZM12.6 12.6 16.5 16.5",
  dot: "M10 8.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Z",
  menu: "M3.5 5.5h13M3.5 10h13M3.5 14.5h13",
  link: "M8.5 11.5a3 3 0 0 0 4.2 0l2.6-2.6a3 3 0 0 0-4.2-4.2l-1 1M11.5 8.5a3 3 0 0 0-4.2 0l-2.6 2.6a3 3 0 0 0 4.2 4.2l1-1",
  file: "M5 2.8h6.5L15 6.3v10.9H5zM11.3 2.8v3.7H15",
  guests: "M7.5 4a2.6 2.6 0 1 0 0 5.2 2.6 2.6 0 0 0 0-5.2ZM2.5 16a5 5 0 0 1 10 0M13.2 4.6a2.4 2.4 0 0 1 0 4.4M14.6 11.3a4.6 4.6 0 0 1 2.9 4.7",
  profile: "M10 3.2a3.1 3.1 0 1 0 0 6.2 3.1 3.1 0 0 0 0-6.2ZM3.8 16.8a6.2 6.2 0 0 1 12.4 0",
  video: "M3 5h10v10H3zM13 8.6l4-2.3v7.4l-4-2.3",
  agents: "M10 3.2a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 0 0 0-4.4ZM4.6 12.2a1.9 1.9 0 1 0 0 3.8 1.9 1.9 0 0 0 0-3.8ZM15.4 12.2a1.9 1.9 0 1 0 0 3.8 1.9 1.9 0 0 0 0-3.8ZM8.9 7.5l-3 4.8M11.1 7.5l3 4.8M6.6 14.1h6.8",
  clips: "M3 5.5h14v9H3zM6 5.5v9M14 5.5v9M3 8.5h3M3 11.5h3M14 8.5h3M14 11.5h3",
  library: "M3.5 3.5h3v13h-3zM6.5 5.5h3v11h-3zM11.2 5.3l2.8-.8 3 11.2-2.8.8zM3.5 13.5h3M6.5 13.5h3",
};

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 18, label, className = "", ...p }:
  { name: IconName; size?: number; label?: string } & SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 20 20" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={1.6}
      strokeLinecap="round" strokeLinejoin="round" role={label ? "img" : undefined} aria-label={label}
      aria-hidden={label ? undefined : true} className={`shrink-0 ${className}`} {...p}>
      <path d={PATHS[name]} />
    </svg>
  );
}
