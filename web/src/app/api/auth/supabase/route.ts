import { NextResponse, type NextRequest } from "next/server";
import { z } from "zod";
import { verifySameOriginCsrf } from "@/lib/security/csrf";
import { createSupabaseServerClient } from "@/lib/supabase/server";

/**
 * Server-side Supabase Auth (BFF). The browser posts credentials and codes here; the Supabase
 * session is kept only in HttpOnly cookies set by the server client, and no token is ever
 * returned in a response body.
 */
const ActionSchema = z.discriminatedUnion("action", [
  z.object({
    action: z.literal("password"),
    email: z.string().email().max(254),
    password: z.string().min(1).max(256),
  }),
  z.object({ action: z.literal("mfa_verify"), code: z.string().regex(/^\d{6}$/) }),
  z.object({ action: z.literal("mfa_enroll") }),
  z.object({
    action: z.literal("mfa_enroll_verify"),
    factor_id: z.string().min(1).max(128),
    code: z.string().regex(/^\d{6}$/),
  }),
  z.object({
    action: z.literal("invite_verify"),
    token_hash: z.string().min(8).max(512),
  }),
  z.object({
    action: z.literal("signup"),
    email: z.string().email().max(254),
    password: z.string().min(12).max(256),
    display_name: z.string().min(1).max(120).optional(),
  }),
  z.object({ action: z.literal("signout") }),
]);

type Action = z.infer<typeof ActionSchema>;

function fail(detail: string, status: number) {
  return NextResponse.json({ detail }, { status });
}

export async function POST(request: NextRequest) {
  if (!verifySameOriginCsrf(request)) {
    return fail("CSRF origin validation failed", 403);
  }
  const parsed = ActionSchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) {
    return fail("Invalid auth request", 422);
  }
  const supabase = await createSupabaseServerClient();
  if (!supabase) {
    return fail("Supabase Auth is not configured", 503);
  }
  return handle(supabase, parsed.data);
}

type Client = NonNullable<Awaited<ReturnType<typeof createSupabaseServerClient>>>;

async function handle(supabase: Client, req: Action) {
  switch (req.action) {
    case "password": {
      const { error } = await supabase.auth.signInWithPassword({ email: req.email, password: req.password });
      if (error) return fail(error.message, 401);
      const { data: aal } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel();
      const mfaRequired = aal?.nextLevel === "aal2" && aal.currentLevel !== "aal2";
      return NextResponse.json({ ok: true, mfa_required: mfaRequired });
    }
    case "mfa_verify": {
      const { data: factors, error: listErr } = await supabase.auth.mfa.listFactors();
      if (listErr) return fail(listErr.message, 401);
      const totp = factors?.totp?.[0];
      if (!totp) return fail("No verified TOTP factor is enrolled for this account.", 409);
      const { data: challenge, error: chErr } = await supabase.auth.mfa.challenge({ factorId: totp.id });
      if (chErr || !challenge) return fail(chErr?.message ?? "MFA challenge failed", 401);
      const { error } = await supabase.auth.mfa.verify({
        factorId: totp.id,
        challengeId: challenge.id,
        code: req.code,
      });
      if (error) return fail(error.message, 401);
      return NextResponse.json({ ok: true });
    }
    case "mfa_enroll": {
      const { data, error } = await supabase.auth.mfa.enroll({ factorType: "totp" });
      if (error || !data) return fail(error?.message ?? "MFA enrollment failed", 400);
      // The TOTP secret and QR code are shown once so the user can add them to an authenticator.
      return NextResponse.json({ factor_id: data.id, uri: data.totp.uri });
    }
    case "mfa_enroll_verify": {
      const { data: ch, error: chErr } = await supabase.auth.mfa.challenge({ factorId: req.factor_id });
      if (chErr || !ch) return fail(chErr?.message ?? "MFA challenge failed", 400);
      const { error } = await supabase.auth.mfa.verify({
        factorId: req.factor_id,
        challengeId: ch.id,
        code: req.code,
      });
      if (error) return fail(error.message, 400);
      return NextResponse.json({ ok: true });
    }
    case "invite_verify": {
      const { error } = await supabase.auth.verifyOtp({ token_hash: req.token_hash, type: "invite" });
      if (error) return fail(error.message, 400);
      return NextResponse.json({ ok: true });
    }
    case "signup": {
      const { error } = await supabase.auth.signUp({
        email: req.email,
        password: req.password,
        options: req.display_name ? { data: { display_name: req.display_name } } : undefined,
      });
      if (error) return fail(error.message, 400);
      return NextResponse.json({ ok: true });
    }
    case "signout": {
      await supabase.auth.signOut();
      return NextResponse.json({ ok: true });
    }
  }
}
