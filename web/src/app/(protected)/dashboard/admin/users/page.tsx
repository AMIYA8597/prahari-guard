"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plus, ShieldOff, Users } from "lucide-react";
import { useState } from "react";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  ApiClientResponseSchema,
  MembershipResponseSchema,
  type ApiClientResponse,
  type MembershipResponse,
} from "@/types/api/contracts";
import { z } from "zod";
import { apiPath } from "@/lib/api/path";

export default function AdminUsersPage() {
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();

  const [userId, setUserId] = useState("");
  const [role, setRole] = useState("ANALYST");
  const [displayName, setDisplayName] = useState("");
  const [active, setActive] = useState(true);

  const [clientName, setClientName] = useState("");
  const [clientScopes, setClientScopes] = useState("payments:score,payments:read");
  const [issuedSecret, setIssuedSecret] = useState<{ api_key: string; signing_secret_b64: string } | null>(null);
  const [revokeTarget, setRevokeTarget] = useState<ApiClientResponse | null>(null);
  const [revokeSessionTarget, setRevokeSessionTarget] = useState<MembershipResponse | null>(null);
  const [revokeError, setRevokeError] = useState<string | null>(null);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);

  const canUsers = hasPermission(me?.permissions, PERMISSIONS.ADMIN_USERS);
  const canClients = hasPermission(me?.permissions, PERMISSIONS.ADMIN_API_CLIENTS);

  const membersQ = useQuery({
    queryKey: queryKeys.memberships(),
    enabled: canUsers,
    queryFn: () =>
      apiClient.get<MembershipResponse[]>("/v1/admin/memberships", {
        schema: z.array(MembershipResponseSchema),
      }),
  });

  const clientsQ = useQuery({
    queryKey: queryKeys.apiClients(),
    enabled: canClients,
    queryFn: () =>
      apiClient.get<ApiClientResponse[]>("/v1/admin/api-clients", {
        schema: z.array(ApiClientResponseSchema),
      }),
  });

  const upsertMemberMut = useMutation({
    mutationFn: () =>
      apiClient.post<MembershipResponse>(
        "/v1/admin/memberships",
        {
          user_id: userId.trim(),
          role,
          display_name: displayName.trim(),
          active,
        },
        { schema: MembershipResponseSchema },
      ),
    onSuccess: async () => {
      setUserId("");
      setDisplayName("");
      await queryClient.invalidateQueries({ queryKey: queryKeys.memberships() });
    },
  });

  const createClientMut = useMutation({
    mutationFn: () =>
      apiClient.post<{
        client: ApiClientResponse;
        api_key: string;
        signing_secret_b64: string;
      }>("/v1/admin/api-clients", {
        name: clientName.trim(),
        scopes: clientScopes
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        environment: "test",
      }),
    onSuccess: async (res) => {
      setClientName("");
      setIssuedSecret({ api_key: res.api_key, signing_secret_b64: res.signing_secret_b64 }); // gitleaks:allow
      await queryClient.invalidateQueries({ queryKey: queryKeys.apiClients() });
    },
  });

  const revokeClientMut = useMutation({
    mutationFn: (id: string) => apiClient.post(apiPath`/v1/admin/api-clients/${id}:revoke`, {}),
    onSuccess: async () => {
      setRevokeTarget(null);
      setRevokeError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.apiClients() });
    },
    onError: (err) => setRevokeError(formatApiErrorMessage(err)),
  });

  const revokeSessionsMut = useMutation({
    mutationFn: (uid: string) => apiClient.post(apiPath`/v1/admin/users/${uid}:revoke-sessions`, {}),
    onSuccess: () => {
      const targetName = revokeSessionTarget?.display_name ?? "user";
      setRevokeSessionTarget(null);
      setRevokeError(null);
      setSessionNotice(`All active JWT sessions revoked for ${targetName}.`);
    },
    onError: (err) => setRevokeError(formatApiErrorMessage(err)),
  });

  const assignableRoles =
    me?.tenant_kind === "PLATFORM"
      ? ["PLATFORM_ADMIN", "AUDITOR"]
      : me?.tenant_kind === "CONSORTIUM_HUB"
        ? ["CONSORTIUM_OPERATOR", "AUDITOR"]
        : ["ANALYST", "NODAL_OFFICER", "COMPLIANCE_OFFICER", "BANK_ADMIN", "AUDITOR"];

  if (!canUsers && !canClients) {
    return (
      <PageHeader
        title="User & Machine Access Administration"
        description="Access denied: requires admin:users or admin:api_clients permission."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="User Memberships & API Clients"
        description={`Manage role memberships and signed machine clients within institution ${me?.tenant_code}. Backend RBAC remains the authority.`}
      />

      {sessionNotice && (
        <div
          role="status"
          className="rounded-md border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-950"
        >
          {sessionNotice}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.ADMIN_USERS}>
          <Card className="lg:col-span-6">
            <CardHeader>
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 text-[var(--brand-teal)]" />
                <CardTitle>Tenant Role Memberships</CardTitle>
              </div>
              <CardDescription>Assign Supabase Auth users to institution roles.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  upsertMemberMut.mutate();
                }}
                className="space-y-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 p-3.5"
              >
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="mem-uid">Supabase User UUID</Label>
                    <Input id="mem-uid" className="font-mono text-xs" value={userId} onChange={(e) => setUserId(e.target.value)} />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="mem-name">Display Name</Label>
                    <Input id="mem-name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="mem-role">Role</Label>
                    <NativeSelect id="mem-role" value={role} onChange={(e) => setRole(e.target.value)}>
                      {assignableRoles.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </NativeSelect>
                  </div>
                  <div className="flex items-end pb-1">
                    <label className="flex items-center gap-2 text-xs cursor-pointer">
                      <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
                      Membership Active
                    </label>
                  </div>
                </div>
                {upsertMemberMut.error && <ErrorState error={upsertMemberMut.error} />}
                <Button type="submit" size="sm" disabled={upsertMemberMut.isPending || !userId.trim() || !displayName.trim()}>
                  <Plus className="h-3.5 w-3.5" />
                  Save Membership
                </Button>
              </form>

              {membersQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : membersQ.error ? (
                <ErrorState error={membersQ.error} />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                        <th className="py-2">User</th>
                        <th className="py-2">Role</th>
                        <th className="py-2">Status</th>
                        <th className="py-2">Session Security</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {(membersQ.data ?? []).map((m) => (
                        <tr key={`${m.user_id}-${m.role}`}>
                          <td className="py-2">
                            <span className="font-medium">{m.display_name}</span>
                            <span className="block font-mono text-[11px] text-[var(--ink-muted)]">{shortId(m.user_id)}</span>
                          </td>
                          <td className="py-2 font-mono">{m.role}</td>
                          <td className="py-2">{m.active ? "Active" : "Inactive"}</td>
                          <td className="py-2">
                            {m.active && (
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                  setRevokeError(null);
                                  setSessionNotice(null);
                                  setRevokeSessionTarget(m);
                                }}
                              >
                                <ShieldOff className="h-3 w-3" />
                                Revoke Sessions
                              </Button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </PermissionGate>

        <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.ADMIN_API_CLIENTS}>
          <Card className="lg:col-span-6">
            <CardHeader>
              <div className="flex items-center gap-2">
                <KeyRound className="h-4 w-4 text-[var(--brand-cyan)]" />
                <CardTitle>Signed Machine API Clients</CardTitle>
              </div>
              <CardDescription>Secrets are shown once at creation and never stored in browser storage.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  createClientMut.mutate();
                }}
                className="space-y-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 p-3.5"
              >
                <div className="space-y-1">
                  <Label htmlFor="cli-name">Client Name</Label>
                  <Input id="cli-name" value={clientName} onChange={(e) => setClientName(e.target.value)} />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="cli-scopes">Comma-Separated Scopes</Label>
                  <Input id="cli-scopes" className="font-mono text-xs" value={clientScopes} onChange={(e) => setClientScopes(e.target.value)} />
                </div>
                {createClientMut.error && <ErrorState error={createClientMut.error} />}
                <Button type="submit" size="sm" disabled={createClientMut.isPending || clientName.trim().length < 2}>
                  <Plus className="h-3.5 w-3.5" />
                  Issue API Client
                </Button>
              </form>

              {issuedSecret && (
                <div role="status" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950 space-y-1">
                  <p className="font-semibold">One-Time Credentials (Copy Now)</p>
                  <p className="font-mono break-all">API Key: {issuedSecret.api_key}</p>
                  <p className="font-mono break-all">Signing Secret: {issuedSecret.signing_secret_b64}</p>
                </div>
              )}

              {clientsQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : clientsQ.error ? (
                <ErrorState error={clientsQ.error} />
              ) : (
                <div className="space-y-2">
                  {(clientsQ.data ?? []).map((c) => (
                    <div key={c.id} className="flex items-center justify-between gap-2 rounded border border-[var(--border-subtle)] p-2.5 text-xs">
                      <div className="min-w-0">
                        <p className="font-semibold">
                          {c.name} <span className="font-mono text-[11px] text-[var(--ink-muted)]">({c.key_prefix})</span>
                        </p>
                        <p className="text-[11px] font-mono text-[var(--ink-muted)] truncate">
                          {c.scopes.join(", ")} · {c.status} · {formatIstDateTime(c.created_at, true)}
                        </p>
                      </div>
                      {c.status === "ACTIVE" && (
                        <Button size="sm" variant="destructive" onClick={() => setRevokeTarget(c)}>
                          <ShieldOff className="h-3.5 w-3.5" />
                          Revoke
                        </Button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </PermissionGate>
      </div>

      <ConfirmationDialog
        open={Boolean(revokeTarget)}
        onOpenChange={(open) => {
          if (!open) setRevokeTarget(null);
        }}
        title="Revoke Machine API Client"
        description={`Immediately revoke ${revokeTarget?.name} (${revokeTarget?.key_prefix}).`}
        confirmLabel="Revoke Client"
        variant="destructive"
        loading={revokeClientMut.isPending}
        errorMessage={revokeError}
        onConfirm={async () => {
          if (!revokeTarget) return;
          await revokeClientMut.mutateAsync(revokeTarget.id);
        }}
      />

      <ConfirmationDialog
        open={Boolean(revokeSessionTarget)}
        onOpenChange={(open) => {
          if (!open) setRevokeSessionTarget(null);
        }}
        title="Revoke Active User Sessions"
        description={`Invalidate all issued JWT sessions for ${revokeSessionTarget?.display_name} (${revokeSessionTarget?.user_id}).`}
        confirmLabel="Revoke Sessions"
        variant="destructive"
        loading={revokeSessionsMut.isPending}
        errorMessage={revokeError}
        onConfirm={async () => {
          if (!revokeSessionTarget) return;
          await revokeSessionsMut.mutateAsync(revokeSessionTarget.user_id);
        }}
      />
    </div>
  );
}
