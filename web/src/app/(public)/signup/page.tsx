"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";

const SignUpSchema = z.object({
  email: z.string().email("Enter a valid email address"),
  password: z.string().min(10, "Password must be at least 10 characters"),
  displayName: z.string().min(2, "Display name is required"),
});

export default function SignUpPage() {
  const [message, setMessage] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const form = useForm<z.infer<typeof SignUpSchema>>({
    resolver: zodResolver(SignUpSchema),
    defaultValues: { email: "", password: "", displayName: "" },
  });

  const onSubmit = form.handleSubmit(async (values) => {
    setErrorMsg(null);
    setMessage(null);
    setSubmitting(true);
    try {
      const supabase = createSupabaseBrowserClient();
      if (!supabase) {
        setErrorMsg("Supabase Auth is not configured in this local environment.");
        return;
      }
      const { error } = await supabase.auth.signUp({
        email: values.email,
        password: values.password,
        options: {
          data: { display_name: values.displayName },
        },
      });
      if (error) {
        setErrorMsg(error.message);
        return;
      }
      setMessage(
        "Registration submitted. An administrator must assign your tenant role membership before accessing operational data.",
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Sign up failed");
    } finally {
      setSubmitting(false);
    }
  });

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-950 via-[#0b2545] to-slate-900 px-4 py-10">
      <Card className="w-full max-w-md border-slate-700/60 shadow-2xl">
        <CardHeader>
          <div className="flex items-center gap-2 text-[var(--brand-teal)]">
            <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            <span className="text-xs font-semibold uppercase tracking-wider">PRAHARI Onboarding</span>
          </div>
          <CardTitle>Operator Registration</CardTitle>
          <CardDescription>
            Create a Supabase identity. Access to any bank workspace requires an admin-assigned membership role.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {errorMsg && (
            <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-xs text-red-900">
              {errorMsg}
            </div>
          )}
          {message && (
            <div role="status" className="rounded-md border border-emerald-300 bg-emerald-50 p-3 text-xs text-emerald-900">
              {message}
            </div>
          )}
          <form onSubmit={onSubmit} className="space-y-3.5" noValidate>
            <div className="space-y-1.5">
              <Label htmlFor="signup-name">Display Name</Label>
              <Input id="signup-name" {...form.register("displayName")} />
              {form.formState.errors.displayName && (
                <p className="text-xs text-red-700">{form.formState.errors.displayName.message}</p>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="signup-email">Work Email</Label>
              <Input id="signup-email" type="email" {...form.register("email")} />
              {form.formState.errors.email && (
                <p className="text-xs text-red-700">{form.formState.errors.email.message}</p>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="signup-password">Password</Label>
              <Input id="signup-password" type="password" {...form.register("password")} />
              {form.formState.errors.password && (
                <p className="text-xs text-red-700">{form.formState.errors.password.message}</p>
              )}
            </div>
            <Button type="submit" className="w-full" disabled={submitting}>
              {submitting ? "Registering..." : "Create Account"}
            </Button>
          </form>
          <div className="border-t border-[var(--border-subtle)] pt-3 text-center text-xs text-[var(--ink-muted)]">
            Already registered?{" "}
            <Link href="/signin" className="font-medium text-[var(--brand-cyan)] hover:underline">
              Sign in
            </Link>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
