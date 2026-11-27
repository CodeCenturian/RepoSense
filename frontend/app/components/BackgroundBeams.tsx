"use client";

import { motion } from "framer-motion";

export default function BackgroundBeams() {
  return (
    <div className="fixed inset-0 -z-10 pointer-events-none overflow-hidden bg-[#040A08]">
      {/* Aceternity Style Radial Grid Mask */}
      <div
        className="absolute inset-0 opacity-[0.15]"
        style={{
          backgroundImage: `radial-gradient(rgba(212, 175, 55, 0.25) 1px, transparent 1px), radial-gradient(rgba(52, 211, 153, 0.2) 1px, transparent 1px)`,
          backgroundSize: `32px 32px`,
          backgroundPosition: `0 0, 16px 16px`,
          maskImage: `radial-gradient(ellipse at 50% 40%, black 40%, transparent 80%)`,
          WebkitMaskImage: `radial-gradient(ellipse at 50% 40%, black 40%, transparent 80%)`,
        }}
      />

      {/* Royal Gold Top Center Ambient Spotlight */}
      <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[500px] bg-gradient-to-b from-amber-500/12 via-emerald-600/08 to-transparent rounded-full blur-[140px] pointer-events-none" />

      {/* Forest Emerald Floating Glow Orb (Left) */}
      <motion.div
        animate={{
          x: [0, 30, 0],
          y: [0, -25, 0],
          scale: [1, 1.1, 1],
        }}
        transition={{
          duration: 12,
          repeat: Infinity,
          ease: "easeInOut",
        }}
        className="absolute top-1/3 -left-20 w-[550px] h-[550px] bg-emerald-600/10 rounded-full blur-[160px] pointer-events-none"
      />

      {/* Royal Gold Floating Glow Orb (Right) */}
      <motion.div
        animate={{
          x: [0, -35, 0],
          y: [0, 30, 0],
          scale: [1, 1.15, 1],
        }}
        transition={{
          duration: 14,
          repeat: Infinity,
          ease: "easeInOut",
        }}
        className="absolute bottom-1/4 -right-20 w-[600px] h-[600px] bg-amber-500/08 rounded-full blur-[170px] pointer-events-none"
      />

      {/* Ruby/Crimson Subtle Highlight (Bottom Center Accent) */}
      <div className="absolute bottom-0 left-1/2 -translate-x-1/2 w-[700px] h-[300px] bg-red-700/04 rounded-full blur-[150px] pointer-events-none" />

      {/* Top Subtle Light Line Accent */}
      <div className="absolute top-0 inset-x-0 h-[1px] bg-gradient-to-r from-transparent via-amber-500/30 to-transparent" />
    </div>
  );
}
