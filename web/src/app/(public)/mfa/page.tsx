"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";

const MfaSchema = z.object({
  code: z.string().regex(/^\d{6}$/, "Enter the 6-digit authenticator code"),
});

function MfaChallengeInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { refreshSession } = useAuth();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const nextParam = searchParams.get("next");
  const safeNext = nextParam && nextParam.startsWith("/") && !nextParam.startsWith("//") ? nextParam : "/dashboard";

  const form = useForm<z.infer<typeof MfaSchema>>({
    resolver: zodResolver(MfaSchema),
    defaultValues: { code: "" },
  });

  const onSubmit = form.handleSubmit(async ({ code }) => {
    setErrorMsg(null);
    setSubmitting(true);
    try {
      const supabase = createSupabaseBrowserClient();
      if (!supabase) {
        setErrorMsg("Supabase Auth is not configured.");
        return;
      }
      const { data: factors, error: listErr } = await supabase.auth.mfa.listFactors();
      if (listErr) {
        setErrorMsg(listErr.message);
        return;
      }
      const totp = factors.totp[0];
      if (!totp) {
        setErrorMsg("No verified TOTP factor is enrolled for this user.");
        return;
      }
      const { data: challenge, error: chErr } = await supabase.auth.mfa.challenge({ factorId: totp.id });
      if (chErr) {
        setErrorMsg(chErr.message);
        return;
      }
      const { error: verErr } = await supabase.auth.mfa.verify({
        factorId: totp.id,
        challengeId: challenge.id,
        code,
      });
      if (verErr) {
        setErrorMsg(verErr.message);
        return;
      }
      await refreshSession();
      router.replace(safeNext);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "MFA verification failed");
    } finally {
      setSubmitting(false);
    }
  });

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-950 via-[#0b2545] to-slate-900 px-4">
      <Card className="w-full max-w-md border-slate-700/60 shadow-2xl">
        <CardHeader>
          <div className="flex items-center gap-2 text-amber-600 dark:text-amber-400">
            <ShieldAlert className="h-5 w-5" aria-hidden="true" />
            <span className="text-xs font-semibold uppercase tracking-wider">Two-Factor Challenge</span>
          </div>
          <CardTitle>Verify Authenticator Code</CardTitle>
          <CardDescription>
            Enter the 6-digit TOTP code from your authenticator app to elevate to AAL2.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {errorMsg && (
            <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-xs text-red-900">
              {errorMsg}
            </div>
          )}
          <form onSubmit={onSubmit} className="space-y-3.5" noValidate>
            <div className="space-y-1.5">
              <Label htmlFor="mfa-code">6-Digit Code</Label>
              <Input
                id="mfa-code"
                inputMode="numeric"
                maxLength={6}
                placeholder="123456"
                className="font-mono tracking-widest"
                {...form.register("code")}
              />
              {form.formState.errors.code && (
                <p className="text-xs text-red-700">{form.formState.errors.code.message}</p>
              )}
            </div>
            <Button type="submit" className="w-full" disabled={submitting}>
              {submitting ? "Verifying..." : "Verify & Continue"}
            </Button>
          </form>
          <div className="text-center text-xs">
            <Link href="/signin" className="text-[var(--ink-muted)] hover:underline">
              Cancel and return to sign in
            </Link>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

export default function MfaPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-slate-950" />}>
      <MfaChallengeInner />
    </Suspense>
  );
}
