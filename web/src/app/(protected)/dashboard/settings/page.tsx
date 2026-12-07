"use client";

import { KeyRound, Moon, ShieldCheck, Sun } from "lucide-react";
import { useState } from "react";
import { PageHeader } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { createSupabaseBrowserClient, isSupabaseConfigured } from "@/lib/supabase/client";

export default function SettingsPage() {
  const { me } = useAuth();
  const [dark, setDark] = useState(
    typeof document !== "undefined" ? document.documentElement.classList.contains("dark") : false,
  );
  const [reduceMotion, setReduceMotion] = useState(
    typeof document !== "undefined" ? document.documentElement.classList.contains("reduce-motion") : false,
  );
  const [mfaSecret, setMfaSecret] = useState<{ factorId: string; uri: string } | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [mfaStatus, setMfaStatus] = useState<string | null>(null);
  const supabaseReady = isSupabaseConfigured();

  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
  };

  const toggleReducedMotion = () => {
    const next = !reduceMotion;
    setReduceMotion(next);
    document.documentElement.classList.toggle("reduce-motion", next);
  };

  const startMfaEnroll = async () => {
    setMfaStatus(null);
    const supabase = createSupabaseBrowserClient();
    if (!supabase) {
      setMfaStatus("Supabase Auth is not configured in this local environment.");
      return;
    }
    const { data, error } = await supabase.auth.mfa.enroll({ factorType: "totp" });
    if (error) {
      setMfaStatus(error.message);
      return;
    }
    setMfaSecret({ factorId: data.id, uri: data.totp.uri });
  };

  const verifyMfaEnroll = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!mfaSecret) return;
    const supabase = createSupabaseBrowserClient();
    if (!supabase) return;
    const { data: ch, error: chErr } = await supabase.auth.mfa.challenge({ factorId: mfaSecret.factorId });
    if (chErr) {
      setMfaStatus(chErr.message);
      return;
    }
    const { error: verErr } = await supabase.auth.mfa.verify({
      factorId: mfaSecret.factorId,
      challengeId: ch.id,
      code: mfaCode,
    });
    if (verErr) {
      setMfaStatus(verErr.message);
      return;
    }
    setMfaSecret(null);
    setMfaCode("");
    setMfaStatus("Authenticator TOTP factor enrolled and verified.");
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Preferences & Security"
        description="Manage operator profile context, theme, accessibility preferences, and two-factor authentication."
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-[var(--brand-teal)]" />
              <CardTitle>Authenticated Operator Profile</CardTitle>
            </div>
            <CardDescription>Authoritative session identity from <code className="font-mono">/v1/me</code>.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <dl className="space-y-2">
              <div className="flex justify-between">
                <dt className="text-[var(--ink-muted)]">Display Name</dt>
                <dd className="font-semibold">{me?.display_name}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[var(--ink-muted)]">Principal ID</dt>
                <dd className="font-mono">{me?.principal_id}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[var(--ink-muted)]">Institution</dt>
                <dd className="font-mono">{me?.tenant_code} ({me?.tenant_kind})</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Roles</dt>
                <dd className="mt-1 flex flex-wrap gap-1">
                  {me?.roles.map((r) => (
                    <span key={r} className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2 py-0.5 font-mono">
                      {r}
                    </span>
                  ))}
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Granted Permissions ({me?.permissions.length})</dt>
                <dd className="mt-1 flex flex-wrap gap-1">
                  {me?.permissions.map((p) => (
                    <span key={p} className="rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[10px]">
                      {p}
                    </span>
                  ))}
                </dd>
              </div>
            </dl>
          </CardContent>
        </Card>

        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Display & Accessibility Preferences</CardTitle>
              <CardDescription>Customize contrast theme and motion behaviour.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs font-semibold">Colour Theme</p>
                  <p className="text-[11px] text-[var(--ink-muted)]">Switch between light neutral and dark navy surfaces.</p>
                </div>
                <Button variant="outline" size="sm" onClick={toggleTheme}>
                  {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
                  {dark ? "Light Mode" : "Dark Navy"}
                </Button>
              </div>

              <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-3">
                <div>
                  <p className="text-xs font-semibold">Reduce Motion</p>
                  <p className="text-[11px] text-[var(--ink-muted)]">
                    Disables animations, timeline reveals, and optional 3D scenes.
                  </p>
                </div>
                <Button variant={reduceMotion ? "teal" : "outline"} size="sm" onClick={toggleReducedMotion}>
                  {reduceMotion ? "Reduced Motion: ON" : "Reduced Motion: OFF"}
                </Button>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <div className="flex items-center gap-2">
                <KeyRound className="h-4 w-4 text-[var(--brand-cyan)]" />
                <CardTitle>Two-Factor Authentication (TOTP MFA)</CardTitle>
              </div>
              <CardDescription>Enroll an authenticator app when Supabase Auth is active.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {!supabaseReady ? (
                <p className="text-xs text-[var(--ink-muted)]">
                  Supabase Auth is not configured in this local environment; MFA enrollment is available when connected to Supabase GoTrue.
                </p>
              ) : (
                <>
                  <Button size="sm" variant="outline" onClick={() => void startMfaEnroll()}>
                    Enroll TOTP Factor
                  </Button>
                  {mfaSecret && (
                    <form onSubmit={verifyMfaEnroll} className="space-y-2 rounded border border-[var(--border-subtle)] p-3">
                      <p className="text-[11px] font-mono break-all">OTP URI: {mfaSecret.uri}</p>
                      <Label htmlFor="enroll-mfa-code">6-Digit Verification Code</Label>
                      <Input
                        id="enroll-mfa-code"
                        value={mfaCode}
                        onChange={(e) => setMfaCode(e.target.value)}
                        maxLength={6}
                      />
                      <Button type="submit" size="sm">Verify & Activate</Button>
                    </form>
                  )}
                </>
              )}
              {mfaStatus && <p className="text-xs text-[var(--ink-secondary)]">{mfaStatus}</p>}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
