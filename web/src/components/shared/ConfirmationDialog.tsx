"use client";

import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label, Textarea } from "@/components/ui/input";

export interface ConfirmationDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: "default" | "destructive" | "teal";
  requireRemarks?: boolean;
  remarksLabel?: string;
  remarksMinLength?: number;
  remarksPlaceholder?: string;
  loading?: boolean;
  errorMessage?: string | null;
  children?: ReactNode;
  onConfirm: (remarks: string) => Promise<void> | void;
}

export function ConfirmationDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  variant = "default",
  requireRemarks = false,
  remarksLabel = "Justification / Remarks",
  remarksMinLength = 3,
  remarksPlaceholder = "Enter operational remarks for the audit log...",
  loading = false,
  errorMessage,
  children,
  onConfirm,
}: ConfirmationDialogProps) {
  const [remarks, setRemarks] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const busy = loading || submitting;

  const [prevOpen, setPrevOpen] = useState(open);

  // Reset whenever the parent closes the dialog (e.g. after a successful action), so stale
  // remarks never carry into the next confirmation. Adjusting state during render on a prop
  // change is React's recommended alternative to a reset effect.
  if (open !== prevOpen) {
    setPrevOpen(open);
    if (!open) {
      setRemarks("");
      setLocalError(null);
      setSubmitting(false);
    }
  }

  const handleConfirm = async () => {
    if (busy) return;
    const trimmed = remarks.trim();
    if (requireRemarks && trimmed.length < remarksMinLength) {
      setLocalError(`Please enter at least ${remarksMinLength} characters.`);
      return;
    }
    setLocalError(null);
    setSubmitting(true);
    try {
      await onConfirm(trimmed);
    } catch (err) {
      // Parents usually surface errors via `errorMessage`; never leave a rejection unhandled.
      if (!errorMessage) {
        setLocalError(err instanceof Error && err.message ? err.message : "The action failed. Try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleOpenChange = (next: boolean) => {
    if (!next) {
      setLocalError(null);
      setRemarks("");
    }
    onOpenChange(next);
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>

        <div className="mt-4 space-y-3">
          {children}
          {requireRemarks && (
            <div className="space-y-1.5">
              <Label htmlFor="confirmation-remarks">{remarksLabel}</Label>
              <Textarea
                id="confirmation-remarks"
                value={remarks}
                onChange={(e) => {
                  setRemarks(e.target.value);
                  if (localError) setLocalError(null);
                }}
                placeholder={remarksPlaceholder}
                aria-invalid={Boolean(localError)}
              />
              {localError && <p className="text-xs text-red-700 dark:text-red-400">{localError}</p>}
            </div>
          )}
          {!requireRemarks && localError && (
            <p role="alert" className="text-xs text-red-700 dark:text-red-400">
              {localError}
            </p>
          )}
          {errorMessage && (
            <div
              role="alert"
              className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900 dark:border-red-800 dark:bg-red-950/60 dark:text-red-200"
            >
              {errorMessage}
            </div>
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => handleOpenChange(false)} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button variant={variant} onClick={handleConfirm} disabled={busy}>
            {busy ? "Processing..." : confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
