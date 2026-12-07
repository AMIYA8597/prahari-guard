import type { LucideIcon } from "lucide-react";
import {
  Activity,
  AlertTriangle,
  Building2,
  Cpu,
  FileBarChart2,
  FileCheck,
  FolderSearch,
  GitBranch,
  Landmark,
  LayoutDashboard,
  Lock,
  Network,
  ScrollText,
  Settings,
  ShieldAlert,
  Users,
} from "lucide-react";
import { PERMISSIONS, type Permission } from "@/lib/permissions/rbac";

export interface NavItem {
  label: string;
  href: string;
  icon: LucideIcon;
  requiredAny?: readonly Permission[];
}

export interface NavSection {
  title: string;
  items: NavItem[];
}

export const NAV_SECTIONS: NavSection[] = [
  {
    title: "OVERVIEW",
    items: [
      { label: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
    ],
  },
  {
    title: "RISK OPERATIONS",
    items: [
      { label: "Alerts", href: "/dashboard/alerts", icon: ShieldAlert, requiredAny: [PERMISSIONS.ALERTS_READ] },
      { label: "Payments", href: "/dashboard/payments", icon: Activity, requiredAny: [PERMISSIONS.PAYMENTS_READ] },
      { label: "Accounts", href: "/dashboard/accounts", icon: Landmark, requiredAny: [PERMISSIONS.CASES_READ] },
    ],
  },
  {
    title: "INVESTIGATION",
    items: [
      { label: "Cases", href: "/dashboard/investigations", icon: FolderSearch, requiredAny: [PERMISSIONS.CASES_READ] },
      { label: "Graph Explorer", href: "/dashboard/graph", icon: Network, requiredAny: [PERMISSIONS.GRAPH_READ] },
      { label: "Fund Tracing", href: "/dashboard/fund-tracing", icon: GitBranch, requiredAny: [PERMISSIONS.TRACES_READ] },
      { label: "Holds", href: "/dashboard/holds", icon: Lock, requiredAny: [PERMISSIONS.HOLDS_READ] },
    ],
  },
  {
    title: "INTELLIGENCE",
    items: [
      {
        label: "Consortium",
        href: "/dashboard/consortium",
        icon: Building2,
        requiredAny: [PERMISSIONS.CONSORTIUM_OPERATE, PERMISSIONS.CONSORTIUM_LOOKUP],
      },
      {
        label: "Model Intelligence",
        href: "/dashboard/models",
        icon: Cpu,
        requiredAny: [PERMISSIONS.ADMIN_MODELS, PERMISSIONS.REPORTS_READ],
      },
      {
        label: "Reports",
        href: "/dashboard/reports",
        icon: FileBarChart2,
        requiredAny: [PERMISSIONS.REPORTS_READ, PERMISSIONS.REPORTS_EXPORT_STR, PERMISSIONS.REPORTS_EXPORT_NCRP],
      },
    ],
  },
  {
    title: "ADMINISTRATION",
    items: [
      {
        label: "Users",
        href: "/dashboard/admin/users",
        icon: Users,
        requiredAny: [PERMISSIONS.ADMIN_USERS, PERMISSIONS.ADMIN_API_CLIENTS],
      },
      {
        label: "Institutions",
        href: "/dashboard/admin/institutions",
        icon: Building2,
        requiredAny: [PERMISSIONS.ADMIN_TENANTS, PERMISSIONS.ADMIN_USERS],
      },
      {
        label: "Policies",
        href: "/dashboard/admin/policies",
        icon: FileCheck,
        requiredAny: [PERMISSIONS.ADMIN_POLICIES],
      },
      {
        label: "Audit Logs",
        href: "/dashboard/admin/audit",
        icon: ScrollText,
        requiredAny: [PERMISSIONS.AUDIT_READ],
      },
    ],
  },
  {
    title: "SETTINGS",
    items: [
      { label: "Notifications", href: "/dashboard/notifications", icon: AlertTriangle },
      { label: "Preferences & Security", href: "/dashboard/settings", icon: Settings },
    ],
  },
];
