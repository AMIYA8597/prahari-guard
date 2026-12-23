"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { supabaseAuth } from "@/lib/auth/supabase-actions";
import { isSupabaseConfigured } from "@/lib/supabase/client";

function InvitationInner() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const tokenHash = searchParams.get("token_hash");
  const type = searchParams.get("type");
  const hasValidParams = Boolean(tokenHash && type === "invite");
  const [status, setStatus] = useState<"verifying" | "ready" | "error">(
    hasValidParams ? "verifying" : "error",
  );
  const [detail, setDetail] = useState(
    hasValidParams
      ? "Checking invitation token..."
      : "No valid Supabase invitation token_hash was found in the URL, or Supabase Auth is not configured.",
  );

  useEffect(() => {
    if (!isSupabaseConfigured() || !tokenHash || type !== "invite") {
      queueMicrotask(() => {
        setStatus("error");
        setDetail(
          "No valid Supabase invitation token_hash was found in the URL, or Supabase Auth is not configured.",
        );
      });
      return;
    }
    void supabaseAuth({ action: "invite_verify", token_hash: tokenHash }).then(
      () => {
        setStatus("ready");
        setDetail("Invitation verified. Update your password in Settings or proceed to Dashboard.");
      },
      (err: unknown) => {
        setStatus("error");
        setDetail(err instanceof Error ? err.message : "Invitation verification failed");
      },
    );
  }, [tokenHash, type]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas)] px-4">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>Invitation Acceptance</CardTitle>
          <CardDescription>Verify your institution operator invitation via Supabase Auth.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm text-[var(--ink-secondary)]">{detail}</p>
          <div className="flex gap-2">
            {status === "ready" ? (
              <Button onClick={() => router.replace("/dashboard")}>Continue to Dashboard</Button>
            ) : (
              <Button asChild>
                <Link href="/signin">Go to Sign In</Link>
              </Button>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

export default function InvitationPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-[var(--bg-canvas)]" />}>
      <InvitationInner />
    </Suspense>
  );
}
