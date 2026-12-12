import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "MARKET MIND AI · Multi-Market Research Terminal",
  description:
    "Read-only multi-market research terminal for gold, forex, US and India markets. Verified provider observations only; explicit unavailable states are shown when provenance cannot be established.",
};

export const viewport: Viewport = {
  themeColor: "#05060a",
  colorScheme: "dark",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-void text-ink antialiased">{children}</body>
    </html>
  );
}
