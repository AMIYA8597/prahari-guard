import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AccountsPage from "@/app/(protected)/dashboard/accounts/page";
import AdminInstitutionsPage from "@/app/(protected)/dashboard/admin/institutions/page";
import FundTracingPage from "@/app/(protected)/dashboard/fund-tracing/page";
import DashboardPage from "@/app/(protected)/dashboard/page";
import { TenantSwitcher } from "@/components/layout/TenantSwitcher";
import { FiledReportsCard } from "@/components/reports/FiledReportsCard";
import { PERMISSIONS } from "@/lib/permissions/rbac";
import { formatKpiCount } from "@/lib/utils/kpi";

const state = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  switchTenant: vi.fn(),
  permissions: [] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/dashboard",
}));

// Charts and the 3D scene are lazy client-only modules; their rendering is out of scope here.
vi.mock("next/dynamic", () => ({ default: () => () => null }));

vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    me: {
      principal_id: "user:01930000-0000-7000-8000-000000000101",
      kind: "USER",
      tenant_id: "01930000-0000-7000-8000-000000000011",
      tenant_code: "PRBA",
      tenant_kind: "BANK",
      roles: ["NODAL_OFFICER"],
      permissions: state.permissions,
      display_name: "Test Officer",
    },
    tenantCode: "PRBA",
    switchTenant: state.switchTenant,
    apiClient: { get: state.get, post: state.post },
  }),
}));

const ID = (n: number) => `01930000-0000-7000-8000-${String(n).padStart(12, "0")}`;
const TS = "2026-12-13T05:00:00Z";

function renderWithQuery(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  state.get.mockReset();
  state.post.mockReset();
  state.switchTenant.mockReset();
  state.permissions = [];
});

describe("formatKpiCount", () => {
  it("prefers the exact server count over a truncated page count", () => {
    expect(formatKpiCount(137, 50, true)).toBe("137");
    expect(formatKpiCount(0, 3, false)).toBe("0");
  });

  it("falls back to the page count and marks truncation with +", () => {
    expect(formatKpiCount(undefined, 50, true)).toBe("50+");
    expect(formatKpiCount(null, 4, false)).toBe("4");
    expect(formatKpiCount(-1, 2, false)).toBe("2");
    expect(formatKpiCount(1.5, 2, true)).toBe("2+");
  });
});

describe("Dashboard KPI cards", () => {
  it("show exact totals from /v1/dashboard/summary, not the 50-row page counts", async () => {
    state.permissions = [PERMISSIONS.ALERTS_READ, PERMISSIONS.CASES_READ];
    state.get.mockImplementation(async (path: string) => {
      if (path === "/v1/dashboard/summary") {
        return {
          open_alerts: 137,
          open_cases: 12,
          proposed_holds: 0,
          approved_holds: 0,
          review_decisions: 0,
          active_traces: 0,
          quarantined_evidence: 4,
          mode: "demo",
        };
      }
      if (path === "/health/ready") return { status: "ready" };
      return { items: [], has_more: true };
    });

    renderWithQuery(<DashboardPage />);
    expect(await screen.findByTestId("kpi-open-alerts")).toHaveTextContent(/^137$/);
    expect(screen.getByTestId("kpi-open-cases")).toHaveTextContent(/^12$/);
    expect(screen.getByText("4 evidence files in quarantine")).toBeInTheDocument();
    expect(screen.queryByTestId("kpi-review-payments")).not.toBeInTheDocument();
  });

  it("fall back to page counts marked + when the summary request fails", async () => {
    state.permissions = [PERMISSIONS.ALERTS_READ];
    state.get.mockImplementation(async (path: string) => {
      if (path === "/v1/dashboard/summary") throw new Error("summary unavailable");
      if (path === "/health/ready") return { status: "ready" };
      return { items: [], has_more: true };
    });

    renderWithQuery(<DashboardPage />);
    await waitFor(() => expect(screen.getByTestId("kpi-open-alerts")).toHaveTextContent(/^0\+$/));
  });
});

describe("TenantSwitcher", () => {
  it("lists other memberships from /v1/me/tenants and switches on click", async () => {
    state.get.mockResolvedValue([
      { tenant_id: ID(11), tenant_code: "PRBA", tenant_kind: "BANK", roles: ["ANALYST"], display_name: "A" },
      { tenant_id: ID(12), tenant_code: "PRBB", tenant_kind: "BANK", roles: ["NODAL_OFFICER"], display_name: "A" },
    ]);
    state.switchTenant.mockResolvedValue(undefined);

    renderWithQuery(<TenantSwitcher />);
    fireEvent.click(screen.getByTitle("Switch institution context"));
    const list = await screen.findByRole("list", { name: "Your institutions" });
    expect(within(list).queryByText("PRBA")).not.toBeInTheDocument(); // current tenant is not offered
    fireEvent.click(within(list).getByText("PRBB"));
    await waitFor(() => expect(state.switchTenant).toHaveBeenCalledWith("PRBB"));
    expect(state.get).toHaveBeenCalledWith("/v1/me/tenants", expect.anything());
  });

  it("offers manual code entry only when the membership list cannot be loaded", async () => {
    state.get.mockRejectedValue(new Error("down"));
    renderWithQuery(<TenantSwitcher />);
    fireEvent.click(screen.getByTitle("Switch institution context"));
    expect(await screen.findByLabelText("Institution tenant code")).toBeInTheDocument();
  });
});

describe("FiledReportsCard", () => {
  it("lists STR reports from /v1/reports/str with links to the detail page", async () => {
    state.get.mockResolvedValue({
      items: [
        {
          id: ID(501),
          case_id: ID(601),
          status: "DRAFT",
          payload: {},
          created_by: ID(701),
          approved_by: null,
          filed_at: null,
          created_at: TS,
        },
      ],
    });
    renderWithQuery(<FiledReportsCard kind="str" />);
    const list = await screen.findByRole("list", { name: "STR Reports" });
    expect(within(list).getByRole("link")).toHaveAttribute("href", `/dashboard/reports/${ID(501)}?kind=str`);
    expect(state.get).toHaveBeenCalledWith("/v1/reports/str", expect.objectContaining({ query: { limit: 50 } }));
  });

  it("lists NCRP reports from /v1/reports/ncrp and shows an empty state when none exist", async () => {
    state.get.mockResolvedValue({ items: [] });
    renderWithQuery(<FiledReportsCard kind="ncrp" />);
    expect(await screen.findByText("No NCRP Reports")).toBeInTheDocument();
    expect(state.get).toHaveBeenCalledWith("/v1/reports/ncrp", expect.anything());
  });
});

describe("Accounts directory", () => {
  it("pages through GET /v1/accounts with the server cursor", async () => {
    state.permissions = [PERMISSIONS.CASES_READ];
    const acct = (n: number) => ({
      id: ID(n),
      ifsc: "PRBA0000001",
      account_type: "SAVINGS",
      status: "ACTIVE",
      opened_at: TS,
      balance_paise: 1_234_500,
      mule_score: 0.42,
      mule_model: "baseline",
      top_reasons: ["PASS_THROUGH"],
    });
    state.get.mockImplementation(async (_path: string, opts: { query: Record<string, unknown> }) =>
      opts.query.cursor === "c2"
        ? { items: [acct(902)], has_more: false, next_cursor: null }
        : { items: [acct(901)], has_more: true, next_cursor: "c2" },
    );

    renderWithQuery(<AccountsPage />);
    const dir = await screen.findByRole("region", { name: "Account directory" });
    expect(within(dir).getAllByText("Mule Profile")).toHaveLength(1);
    fireEvent.click(screen.getByText("Load more accounts"));
    await waitFor(() => expect(within(dir).getAllByText("Mule Profile")).toHaveLength(2));
    expect(state.get).toHaveBeenLastCalledWith(
      "/v1/accounts",
      expect.objectContaining({ query: { limit: 50, cursor: "c2" } }),
    );
    expect(screen.queryByText("Load more accounts")).not.toBeInTheDocument();
  });

  it("does not call the directory without cases:read", () => {
    renderWithQuery(<AccountsPage />);
    expect(screen.getByText(/Access denied/)).toBeInTheDocument();
    expect(state.get).not.toHaveBeenCalled();
  });
});

describe("Fund tracing recent traces", () => {
  it("lists traces and passes the status filter to GET /v1/traces", async () => {
    state.permissions = [PERMISSIONS.TRACES_READ];
    state.get.mockResolvedValue({
      items: [
        {
          id: ID(801),
          complaint_id: ID(802),
          strategy: "HAIRCUT",
          status: "DONE",
          started_at: TS,
          finished_at: TS,
          truncated: false,
          total_seed_paise: 10_000_000,
          total_recoverable_paise: 2_500_000,
        },
      ],
    });

    renderWithQuery(<FundTracingPage />);
    const list = await screen.findByRole("list", { name: "Recent traces" });
    expect(within(list).getByRole("link")).toHaveAttribute("href", `/dashboard/fund-tracing/${ID(801)}`);
    fireEvent.change(screen.getByLabelText("Trace status"), { target: { value: "FAILED" } });
    await waitFor(() =>
      expect(state.get).toHaveBeenLastCalledWith(
        "/v1/traces",
        expect.objectContaining({ query: { limit: 50, status: "FAILED" } }),
      ),
    );
  });
});

describe("Admin institutions", () => {
  it("renders the registry from GET /v1/admin/tenants instead of a hardcoded list", async () => {
    state.permissions = [PERMISSIONS.ADMIN_USERS];
    state.get.mockResolvedValue([
      { id: ID(11), code: "PRBA", name: "Synthetic Bank A", kind: "BANK", bank_code: "PRBA", demo_mode: true },
    ]);
    renderWithQuery(<AdminInstitutionsPage />);
    const table = await screen.findByRole("table", { name: "Institution registry" });
    expect(within(table).getByText("Synthetic Bank A")).toBeInTheDocument();
    expect(within(table).getAllByRole("row")).toHaveLength(2); // header + 1 tenant from the API
    expect(state.get).toHaveBeenCalledWith("/v1/admin/tenants", expect.anything());
  });

  it("does not call the registry without admin:users", () => {
    state.permissions = [PERMISSIONS.ADMIN_TENANTS];
    renderWithQuery(<AdminInstitutionsPage />);
    expect(screen.getByText(/requires the/)).toBeInTheDocument();
    expect(state.get).not.toHaveBeenCalled();
  });
});
