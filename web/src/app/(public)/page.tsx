import { ArrowRight, FileCheck2, Network, Scale, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-[var(--bg-canvas)] text-[var(--ink-primary)]">
      <header className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-md bg-[var(--brand-navy)] text-white">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <span className="text-base font-bold tracking-tight">PRAHARI</span>
              <span className="ml-2 rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                Synthetic Demo
              </span>
            </div>
          </div>
          <nav aria-label="Public navigation" className="flex items-center gap-3">
            <Button variant="ghost" asChild>
              <Link href="/signup">Accept Invitation</Link>
            </Button>
            <Button asChild>
              <Link href="/signin">
                Operator Sign In
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </Button>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:py-20">
        <div className="grid items-center gap-12 lg:grid-cols-12">
          <div className="space-y-6 lg:col-span-7">
            <div className="inline-flex items-center gap-2 rounded-full border border-teal-300 bg-teal-50 px-3 py-1 text-xs font-medium text-teal-900 dark:border-teal-800 dark:bg-teal-950/60 dark:text-teal-200">
              <span>APP Scam Prevention & Mule Network Intelligence</span>
            </div>
            <h1 className="text-3xl font-bold tracking-tight text-[var(--ink-primary)] sm:text-4xl lg:text-5xl">
              Financial fraud intelligence built for evidence, auditability, and human control.
            </h1>
            <p className="max-w-2xl text-base leading-relaxed text-[var(--ink-secondary)]">
              PRAHARI unifies real-time payer coercion risk scoring, payee mule network analysis,
              golden-hour fund tracing, and maker-checker RBI draft SOP debit-hold workflows into a
              single tenant-isolated operations console.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Button size="lg" asChild>
                <Link href="/signin">
                  Open Operations Console
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              </Button>
              <Button size="lg" variant="outline" asChild>
                <Link href="/dashboard">Go to Dashboard</Link>
              </Button>
            </div>
            <p className="text-xs text-[var(--ink-muted)]">
              Environment Notice: All bank codes (<code className="font-mono">PRBA</code>,{" "}
              <code className="font-mono">PRBB</code>, <code className="font-mono">PRBC</code>),
              customer identities, holds, and STR/NCRP outputs operate strictly on synthetic demonstration
              data.
            </p>
          </div>

          <div className="lg:col-span-5">
            <div className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-6 shadow-sm">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                Platform Architecture Pillars
              </h2>
              <div className="mt-5 space-y-4">
                <div className="flex items-start gap-3">
                  <div className="rounded-md bg-slate-100 p-2 text-[var(--brand-navy)] dark:bg-slate-800 dark:text-sky-300">
                    <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold">Dual-Sided Risk Assessment</h3>
                    <p className="text-xs text-[var(--ink-muted)]">
                      Combines calibrated payer APP scam signals with beneficiary mule scores and SHAP
                      explanations.
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <div className="rounded-md bg-slate-100 p-2 text-[var(--brand-teal)] dark:bg-slate-800 dark:text-teal-300">
                    <Network className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold">Bounded Graph & Golden-Hour Trace</h3>
                    <p className="text-xs text-[var(--ink-muted)]">
                      Interactive Cytoscape neighbourhood exploration and FIFO/LIFO/HAIRCUT taint tracing.
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <div className="rounded-md bg-slate-100 p-2 text-[var(--brand-cyan)] dark:bg-slate-800 dark:text-cyan-300">
                    <Scale className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold">Maker-Checker SOP Workflows</h3>
                    <p className="text-xs text-[var(--ink-muted)]">
                      Role-enforced hold approvals, statutory deadline tracking, and hash-chained audit logs.
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <div className="rounded-md bg-slate-100 p-2 text-amber-700 dark:bg-slate-800 dark:text-amber-300">
                    <FileCheck2 className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold">Evidence-Grounded AI Investigator</h3>
                    <p className="text-xs text-[var(--ink-muted)]">
                      Every draft claim cites verified <code className="font-mono">EV:</code> records and
                      requires explicit human approval.
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
