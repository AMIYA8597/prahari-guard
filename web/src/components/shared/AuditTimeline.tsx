"use client";

import { motion } from "motion/react";
import { Clock } from "lucide-react";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { usePrefersReducedMotion } from "@/lib/utils/reduced-motion";

export interface TimelineItem {
  id: string;
  title: string;
  subtitle?: string;
  timestamp: string;
  actor?: string;
  details?: Record<string, unknown>;
}

export function AuditTimeline({ items }: { items: TimelineItem[] }) {
  const reducedMotion = usePrefersReducedMotion();

  if (items.length === 0) {
    return <p className="text-xs text-[var(--ink-muted)]">No timeline events recorded yet.</p>;
  }

  return (
    <ol className="relative space-y-4 border-l border-[var(--border-default)] pl-5">
      {items.map((item, idx) => {
        const content = (
          <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-medium text-[var(--ink-primary)]">{item.title}</span>
              <span className="inline-flex items-center gap-1 text-[11px] tabular-nums text-[var(--ink-muted)]">
                <Clock className="h-3 w-3" aria-hidden="true" />
                {formatIstDateTime(item.timestamp)}
              </span>
            </div>
            {item.subtitle ? <p className="mt-1 text-xs text-[var(--ink-secondary)]">{item.subtitle}</p> : null}
            {item.actor ? (
              <p className="mt-1 text-[11px] font-mono text-[var(--ink-muted)]">Actor: {item.actor}</p>
            ) : null}
            {item.details && Object.keys(item.details).length > 0 ? (
              <pre className="mt-2 overflow-x-auto rounded bg-[var(--bg-subtle)] p-2 text-[11px] font-mono text-[var(--ink-secondary)]">
                {JSON.stringify(item.details, null, 2)}
              </pre>
            ) : null}
          </div>
        );

        return (
          <li key={item.id} className="relative">
            <span
              className="absolute -left-[25px] top-3.5 h-2.5 w-2.5 rounded-full border-2 border-[var(--bg-surface)] bg-[var(--brand-cyan)]"
              aria-hidden="true"
            />
            {reducedMotion ? (
              content
            ) : (
              <motion.div
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.18, delay: Math.min(idx * 0.03, 0.25) }}
              >
                {content}
              </motion.div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
