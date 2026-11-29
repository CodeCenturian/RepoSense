import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "RepoSense — Codebase Intelligence",
  description: "Ask questions about public GitHub repositories and explore the source behind each answer.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className="h-full antialiased"
    >
      <body className="min-h-full">{children}</body>
    </html>
  );
}
