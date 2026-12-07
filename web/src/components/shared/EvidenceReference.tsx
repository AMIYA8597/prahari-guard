"use client";

import { Check, Copy, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { cn } from "@/lib/utils/cn";

export interface EvidenceReferenceProps {
  evidenceId: string;
  summary?: string;
  href?: string;
  onSelect?: (evidenceId: string) => void;
  className?: string;
}

export function EvidenceReference({
  evidenceId,
  summary,
  href,
  onSelect,
  className,
}: EvidenceReferenceProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(evidenceId);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard may be unavailable in restricted contexts
    }
  };

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-mono text-[var(--ink-primary)]",
        className,
      )}
      title={summary}
    >
      {onSelect ? (
        <button
          type="button"
          onClick={() => onSelect(evidenceId)}
          className="hover:underline text-left font-mono cursor-pointer text-[var(--brand-cyan)]"
        >
          {evidenceId}
        </button>
      ) : href ? (
        <Link href={href} className="inline-flex items-center gap-1 hover:underline text-[var(--brand-cyan)]">
          <span>{evidenceId}</span>
          <ExternalLink className="h-3 w-3" aria-hidden="true" />
        </Link>
      ) : (
        <span>{evidenceId}</span>
      )}
      <button
        type="button"
        onClick={handleCopy}
        aria-label={`Copy evidence ID ${evidenceId}`}
        className="rounded p-0.5 text-[var(--ink-muted)] hover:text-[var(--ink-primary)] cursor-pointer"
      >
        {copied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
      </button>
    </span>
  );
}
