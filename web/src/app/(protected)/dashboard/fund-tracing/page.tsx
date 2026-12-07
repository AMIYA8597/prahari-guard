"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { GitBranch, Play, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { ErrorState } from "@/components/shared/ErrorState";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";

const CreateComplaintSchema = z.object({
  complaint_ref: z.string().min(3, "Complaint ref must be at least 3 characters").max(128),
  customer_ref: z.string().min(1, "Customer ref is required").max(128),
  txn_rrns_raw: z.string().min(3, "Provide at least one transaction RRN"),
  total_amount_paise: z.coerce.number().int().min(1, "Amount must be >= 1 paise"),
  strategy: z.enum(["HAIRCUT", "FIFO", "LIFO"]),
  narrative: z.string().max(8000).optional(),
});

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default function FundTracingPage() {
  const router = useRouter();
  const reactId = useId();
  const { me, apiClient } = useAuth();
  const [traceLookup, setTraceLookup] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);

  const canRead = hasPermission(me?.permissions, PERMISSIONS.TRACES_READ);

  const form = useForm<z.input<typeof CreateComplaintSchema>, unknown, z.output<typeof CreateComplaintSchema>>({
    resolver: zodResolver(CreateComplaintSchema),
    defaultValues: {
      complaint_ref: `NCRP-SYN-${reactId.replace(/[^a-zA-Z0-9]/g, "").toUpperCase()}`,
      customer_ref: "CIF-PRBA-000001",
      txn_rrns_raw: "",
      total_amount_paise: 10000000,
      strategy: "HAIRCUT",
      narrative: "",
    },
  });

  const fileComplaintMut = useMutation({
    mutationFn: (values: z.infer<typeof CreateComplaintSchema>) => {
      const rrns = values.txn_rrns_raw
        .split(/[\s,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      return apiClient.post<{ complaint_id: string; trace_id: string; status: string }>("/v1/complaints", {
        complaint_ref: values.complaint_ref,
        customer_ref: values.customer_ref,
        reported_at: new Date().toISOString(),
        txn_rrns: rrns,
        total_amount_paise: values.total_amount_paise,
        strategy: values.strategy,
        narrative: values.narrative || null,
      });
    },
    onSuccess: (res) => {
      router.push(`/dashboard/fund-tracing/${res.trace_id}`);
    },
  });

  const handleOpenTrace = (e: React.FormEvent) => {
    e.preventDefault();
    const id = traceLookup.trim();
    if (!UUID_RE.test(id)) {
      setLookupError("Enter a valid Trace UUID.");
      return;
    }
    setLookupError(null);
    router.push(`/dashboard/fund-tracing/${id}`);
  };

  if (!canRead) {
    return (
      <PageHeader
        title="Fund Tracing"
        description="Access denied: traces:read permission is required."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Golden-Hour Fund Tracing"
        description="Initiate downstream taint-tracing across synthetic payment rails (HAIRCUT, FIFO, LIFO) or inspect an existing trace result."
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader>
            <div className="flex items-center gap-2 text-[var(--brand-teal)]">
              <GitBranch className="h-5 w-5" aria-hidden="true" />
              <CardTitle>Initiate Complaint & Downstream Trace</CardTitle>
            </div>
            <CardDescription>
              Submits <code className="font-mono">POST /v1/complaints</code> and queues a golden-hour taint trace. Requires{" "}
              <code className="font-mono">complaints:write</code>.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <PermissionGate
              grantedPermissions={me?.permissions}
              permission={PERMISSIONS.COMPLAINTS_WRITE}
              fallback={
                <p className="text-xs text-[var(--ink-muted)]">
                  Your role can inspect traces by ID but does not hold <code className="font-mono">complaints:write</code> to file new complaints.
                </p>
              }
            >
              <form onSubmit={form.handleSubmit((v) => fileComplaintMut.mutate(v))} className="space-y-3.5" noValidate>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="trace-complaint-ref">Complaint Reference</Label>
                    <Input id="trace-complaint-ref" {...form.register("complaint_ref")} />
                    {form.formState.errors.complaint_ref && (
                      <p className="text-xs text-red-700">{form.formState.errors.complaint_ref.message}</p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="trace-customer-ref">Customer Reference</Label>
                    <Input id="trace-customer-ref" {...form.register("customer_ref")} />
                    {form.formState.errors.customer_ref && (
                      <p className="text-xs text-red-700">{form.formState.errors.customer_ref.message}</p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="trace-amount">Reported Amount (Paise)</Label>
                    <Input id="trace-amount" type="number" {...form.register("total_amount_paise")} />
                    {form.formState.errors.total_amount_paise && (
                      <p className="text-xs text-red-700">{form.formState.errors.total_amount_paise.message}</p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="trace-strategy">Taint Allocation Strategy</Label>
                    <NativeSelect id="trace-strategy" {...form.register("strategy")}>
                      <option value="HAIRCUT">HAIRCUT (Pro-rata)</option>
                      <option value="FIFO">FIFO (First-In First-Out)</option>
                      <option value="LIFO">LIFO (Last-In First-Out)</option>
                    </NativeSelect>
                  </div>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="trace-rrns">Originating Transaction RRNs (comma or space separated)</Label>
                  <Input
                    id="trace-rrns"
                    placeholder="e.g. 612345000001, 612345000002"
                    {...form.register("txn_rrns_raw")}
                  />
                  {form.formState.errors.txn_rrns_raw && (
                    <p className="text-xs text-red-700">{form.formState.errors.txn_rrns_raw.message}</p>
                  )}
                </div>
                <div className="space-y-1">
                  <Label htmlFor="trace-narrative">Complaint Narrative (Optional)</Label>
                  <Textarea id="trace-narrative" rows={3} {...form.register("narrative")} />
                </div>
                {fileComplaintMut.error && <ErrorState error={fileComplaintMut.error} />}
                <Button type="submit" disabled={fileComplaintMut.isPending}>
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  {fileComplaintMut.isPending ? "Initiating Trace..." : "File Complaint & Start Trace"}
                </Button>
              </form>
            </PermissionGate>
          </CardContent>
        </Card>

        <Card className="lg:col-span-5 h-fit">
          <CardHeader>
            <CardTitle>Open Existing Trace</CardTitle>
            <CardDescription>
              Inspect downstream movement and recovery-priority recommendations via <code className="font-mono">GET /v1/traces/&#123;trace_id&#125;</code>.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleOpenTrace} className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="trace-uuid-input">Trace UUID</Label>
                <Input
                  id="trace-uuid-input"
                  value={traceLookup}
                  onChange={(e) => setTraceLookup(e.target.value)}
                  placeholder="01938a2e-..."
                  className="font-mono text-xs"
                />
                {lookupError && <p className="text-xs text-red-700">{lookupError}</p>}
              </div>
              <Button type="submit" variant="outline">
                <Search className="h-3.5 w-3.5" />
                Load Trace Workspace
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
