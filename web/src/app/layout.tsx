import type { Metadata } from "next";
import { headers } from "next/headers";
import type { ReactNode } from "react";
import { AuthProvider } from "@/lib/auth/auth-context";
import { QueryProvider } from "@/lib/query/provider";
import "./globals.css";

export const metadata: Metadata = {
  title: "PRAHARI — Financial Fraud & Mule Intelligence Console",
  description:
    "AI-powered APP scam prevention, mule-account graph intelligence, golden-hour fund tracing, and RBI draft SOP operations console (synthetic demonstration environment).",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  // Reading request headers makes every page dynamically rendered, which the per-request
  // CSP nonce (src/proxy.ts) requires: a prerendered page would ship scripts without it.
  await headers();
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen font-sans antialiased">
        <QueryProvider>
          <AuthProvider>{children}</AuthProvider>
        </QueryProvider>
      </body>
    </html>
  );
}
