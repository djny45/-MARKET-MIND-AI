import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { ApiProvider } from "@/components/ApiProvider";

export const metadata: Metadata = {
  title: "AETHER // Sovereign Prime — MARKET-MIND-AI Research Terminal",
  description:
    "Read-only multi-market research terminal (AETHER Sovereign Prime layout) for gold, forex, US and India markets. Verified provider observations only; explicit unavailable states are shown when provenance cannot be established. No order execution.",
};

export const viewport: Viewport = {
  themeColor: "#040507",
  colorScheme: "dark",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-void text-ink antialiased">
        <ApiProvider>{children}</ApiProvider>
      </body>
    </html>
  );
}
