import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

export default function nextConfig(phase: string): NextConfig {
  // Keep an open dev server's webpack chunks separate from static exports.
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    return { distDir: ".next-dev" };
  }
  return { output: "export" };
}
