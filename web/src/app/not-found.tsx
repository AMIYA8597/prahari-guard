import Link from "next/link";
import { ShieldQuestion } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="flex min-h-[65vh] flex-col items-center justify-center px-4 text-center">
      <ShieldQuestion className="h-12 w-12 text-[var(--ink-muted)]" aria-hidden="true" />
      <h1 className="mt-4 text-2xl font-semibold text-[var(--ink-primary)]">Resource Not Found</h1>
      <p className="mt-2 max-w-md text-sm text-[var(--ink-muted)]">
        The requested route or record does not exist, or falls outside your authorised institution scope.
      </p>
      <div className="mt-6 flex gap-3">
        <Button asChild>
          <Link href="/dashboard">Go to Dashboard</Link>
        </Button>
        <Button variant="outline" asChild>
          <Link href="/signin">Sign In</Link>
        </Button>
      </div>
    </div>
  );
}
