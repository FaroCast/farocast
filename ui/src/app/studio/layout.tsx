import type { Metadata } from "next";
import { IBM_Plex_Mono, Public_Sans, Source_Serif_4 } from "next/font/google";
import { Suspense } from "react";
import Shell from "@/studio/Shell";
import "./studio.css";

// Public Sans for the interface, IBM Plex Mono for the editor, Source Serif 4 for reading a post in the preview.
const publicSans = Public_Sans({ subsets: ["latin"], variable: "--font-studio", display: "swap" });
const plexMono = IBM_Plex_Mono({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-code", display: "swap" });
const sourceSerif = Source_Serif_4({ subsets: ["latin"], variable: "--font-read", display: "swap" });

export const metadata: Metadata = { title: "Farocast Studio", description: "Plan, publish and track your writing." };

export default function StudioLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <div className={`${publicSans.variable} ${plexMono.variable} ${sourceSerif.variable}`}><Shell><Suspense fallback={null}>{children}</Suspense></Shell></div>;
}
