"use client";

import { useEffect } from "react";

// Farocast opens on Studio (the API also redirects / there when it serves the built UI).
export default function HomePage() {
  useEffect(() => { window.location.replace("/studio/"); }, []);
  return null;
}
