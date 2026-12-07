"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { KeyRound, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { createSupabaseBrowserClient, isSupabaseConfigured } from "@/lib/supabase/client";

const PasswordSignInSchema = z.object({
  email: z.string().email("Enter a valid operator email address"),
  password: z.string().min(6, "Password must be at least 6 characters"),
  tenantCode: z.string().max(32).optional(),
});

const TokenSignInSchema = z.object({
  accessToken: z.string().min(16, "Enter a valid JWT bearer token"),
  tenantCode: z.string().max(32).optional(),
});

function sanitizeNextPath(nextParam: string | null): string {
  if (!nextParam || !nextParam.startsWith("/") || nextParam.startsWith("//")) {
    return "/dashboard";
  }
  return nextParam;
}

function SignInFormInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { establishCookieSession, refreshSession } = useAuth();
  const supabaseReady = isSupabaseConfigured();

  const [mode, setMode] = useState<"supabase" | "jwt">(supabaseReady ? "supabase" : "jwt");
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const reason = searchParams.get("reason");
  const nextPath = sanitizeNextPath(searchParams.get("next"));

  const pwForm = useForm<z.infer<typeof PasswordSignInSchema>>({
    resolver: zodResolver(PasswordSignInSchema),
    defaultValues: { email: "", password: "", tenantCode: "" },
  });

  const jwtForm = useForm<z.infer<typeof TokenSignInSchema>>({
    resolver: zodResolver(TokenSignInSchema),
    defaultValues: { accessToken: "", tenantCode: "" },
  });

  const onPasswordSubmit = pwForm.handleSubmit(async (values) => {
    setServerError(null);
    setSubmitting(true);
    try {
      const supabase = createSupabaseBrowserClient();
      if (!supabase) {
        setServerError("Supabase Auth is not configured in environment variables. Use Operator JWT sign-in.");
        return;
      }
      const { data, error } = await supabase.auth.signInWithPassword({
        email: values.email,
        password: values.password,
      });
      if (error) {
        setServerError(error.message);
        return;
      }

      const { data: aalData } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel();
      if (aalData?.nextLevel === "aal2" && aalData.currentLevel !== "aal2") {
        router.push(`/mfa?next=${encodeURIComponent(nextPath)}`);
        return;
      }

      if (data.session?.access_token) {
        await refreshSession();
      }
      router.replace(nextPath);
    } catch (err) {
      setServerError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setSubmitting(false);
    }
  });

  const onTokenSubmit = jwtForm.handleSubmit(async (values) => {
    setServerError(null);
    setSubmitting(true);
    try {
      await establishCookieSession(values.accessToken.trim(), values.tenantCode?.trim() || undefined);
      router.replace(nextPath);
    } catch (err) {
      setServerError(err instanceof Error ? err.message : "Backend rejected token.");
    } finally {
      setSubmitting(false);
    }
  });

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-950 via-[#0b2545] to-slate-900 px-4 py-10">
      <div className="w-full max-w-md space-y-4">
        <div className="flex items-center justify-center gap-2.5 text-white">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-teal-600/20 border border-teal-400/40">
            <ShieldCheck className="h-5 w-5 text-teal-300" aria-hidden="true" />
          </div>
          <div>
            <p className="text-lg font-bold tracking-tight">PRAHARI</p>
            <p className="text-xs text-slate-300">Fraud Intelligence & SOP Console</p>
          </div>
        </div>

        <Card className="border-slate-700/60 shadow-2xl">
          <CardHeader>
            <CardTitle>Operator Sign In</CardTitle>
            <CardDescription>
              Authenticate against your institution workspace. Backend RBAC and tenant RLS enforce access.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {reason === "session_expired" && (
              <div
                role="status"
                className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
              >
                Your session expired or was invalidated (401). Please authenticate again to continue.
              </div>
            )}

            <div className="grid grid-cols-2 gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-1">
              <button
                type="button"
                onClick={() => {
                  setMode("supabase");
                  setServerError(null);
                }}
                className={`rounded px-3 py-1.5 text-xs font-medium cursor-pointer ${
                  mode === "supabase"
                    ? "bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs"
                    : "text-[var(--ink-muted)]"
                }`}
              >
                Supabase Auth
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("jwt");
                  setServerError(null);
                }}
                className={`rounded px-3 py-1.5 text-xs font-medium cursor-pointer ${
                  mode === "jwt"
                    ? "bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs"
                    : "text-[var(--ink-muted)]"
                }`}
              >
                Verified JWT Session
              </button>
            </div>

            {serverError && (
              <div
                role="alert"
                className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900 dark:border-red-800 dark:bg-red-950/60 dark:text-red-200"
              >
                {serverError}
              </div>
            )}

            {mode === "supabase" ? (
              <form onSubmit={onPasswordSubmit} className="space-y-3.5" noValidate>
                {!supabaseReady && (
                  <p className="rounded border border-slate-300 bg-slate-50 p-2.5 text-[11px] text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                    Supabase Auth env vars are not configured for this local workspace. Switch to{" "}
                    <strong>Verified JWT Session</strong> or configure <code className="font-mono">NEXT_PUBLIC_SUPABASE_URL</code>.
                  </p>
                )}
                <div className="space-y-1.5">
                  <Label htmlFor="signin-email">Work Email</Label>
                  <Input
                    id="signin-email"
                    type="email"
                    autoComplete="email"
                    {...pwForm.register("email")}
                    aria-invalid={Boolean(pwForm.formState.errors.email)}
                  />
                  {pwForm.formState.errors.email && (
                    <p className="text-xs text-red-700">{pwForm.formState.errors.email.message}</p>
                  )}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="signin-password">Password</Label>
                  <Input
                    id="signin-password"
                    type="password"
                    autoComplete="current-password"
                    {...pwForm.register("password")}
                    aria-invalid={Boolean(pwForm.formState.errors.password)}
                  />
                  {pwForm.formState.errors.password && (
                    <p className="text-xs text-red-700">{pwForm.formState.errors.password.message}</p>
                  )}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="signin-tenant">Institution Code (Optional)</Label>
                  <Input
                    id="signin-tenant"
                    placeholder="e.g. PRBA"
                    {...pwForm.register("tenantCode")}
                  />
                </div>
                <Button type="submit" className="w-full" disabled={submitting}>
                  {submitting ? "Signing in..." : "Sign In"}
                </Button>
              </form>
            ) : (
              <form onSubmit={onTokenSubmit} className="space-y-3.5" noValidate>
                <p className="text-[11px] text-[var(--ink-muted)]">
                  Verified directly against <code className="font-mono">GET /v1/me</code> and stored only in an{" "}
                  <code className="font-mono">HttpOnly</code> cookie (never <code className="font-mono">localStorage</code>).
                </p>
                <div className="space-y-1.5">
                  <Label htmlFor="signin-jwt">Bearer JWT</Label>
                  <Textarea
                    id="signin-jwt"
                    rows={3}
                    placeholder="eyJhbGciOi..."
                    className="font-mono text-xs"
                    {...jwtForm.register("accessToken")}
                    aria-invalid={Boolean(jwtForm.formState.errors.accessToken)}
                  />
                  {jwtForm.formState.errors.accessToken && (
                    <p className="text-xs text-red-700">{jwtForm.formState.errors.accessToken.message}</p>
                  )}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="signin-jwt-tenant">Institution Code (Multi-tenant)</Label>
                  <Input
                    id="signin-jwt-tenant"
                    placeholder="e.g. PRBA, PRBB, PRHUB, PLATFORM"
                    {...jwtForm.register("tenantCode")}
                  />
                </div>
                <Button type="submit" className="w-full" disabled={submitting}>
                  <KeyRound className="h-4 w-4" aria-hidden="true" />
                  {submitting ? "Verifying with backend..." : "Verify & Enter Console"}
                </Button>
              </form>
            )}

            <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-3 text-xs text-[var(--ink-muted)]">
              <Link href="/signup" className="hover:underline">
                Create / Activate Account
              </Link>
              <Link href="/" className="hover:underline">
                Back to Overview
              </Link>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export default function SignInPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-slate-950" />}>
      <SignInFormInner />
    </Suspense>
  );
}
