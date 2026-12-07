"use client";

import type { ReactNode } from "react";
import { hasAllPermissions, hasPermission, type Permission } from "@/lib/permissions/rbac";
import { getFeatureFlags, type FeatureFlags } from "@/lib/constants/features";

export function PermissionGate({
  grantedPermissions,
  permission,
  requireAll = false,
  fallback = null,
  children,
}: {
  grantedPermissions: readonly string[] | undefined;
  permission: Permission | readonly Permission[];
  requireAll?: boolean;
  fallback?: ReactNode;
  children: ReactNode;
}) {
  const allowed =
    requireAll && Array.isArray(permission)
      ? hasAllPermissions(grantedPermissions, permission)
      : hasPermission(grantedPermissions, permission);

  if (!allowed) return <>{fallback}</>;
  return <>{children}</>;
}

export function FeatureFlagGate({
  flag,
  fallback = null,
  children,
}: {
  flag: keyof FeatureFlags;
  fallback?: ReactNode;
  children: ReactNode;
}) {
  const flags = getFeatureFlags();
  if (!flags[flag]) return <>{fallback}</>;
  return <>{children}</>;
}
