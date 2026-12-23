import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { InvestigatorPanel } from "@/components/ai/InvestigatorPanel";
import { GraphExplorerWorkspace } from "@/components/graph/GraphExplorerWorkspace";
import { NotificationBell } from "@/components/layout/NotificationBell";
import { PERMISSIONS } from "@/lib/permissions/rbac";

const mockGet = vi.fn();
const mockPost = vi.fn();

vi.mock("cytoscape", () => ({
  default: vi.fn(() => ({
    on: vi.fn(),
    destroy: vi.fn(),
    elements: vi.fn(() => ({
      removeClass: vi.fn(),
    })),
    getElementById: vi.fn(() => ({
      empty: vi.fn(() => true),
    })),
  })),
}));

vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    me: {
      principal_id: "user:01930000-0000-7000-8000-000000000101",
      kind: "USER",
      tenant_id: "01930000-0000-7000-8000-000000000011",
      tenant_code: "PRBA",
      tenant_kind: "BANK",
      roles: ["NODAL_OFFICER"],
      permissions: [
        PERMISSIONS.ALERTS_READ,
        PERMISSIONS.HOLDS_READ,
        PERMISSIONS.REPORTS_READ,
        PERMISSIONS.INVESTIGATOR_READ_EVIDENCE,
        PERMISSIONS.INVESTIGATOR_WRITE_DRAFT,
        PERMISSIONS.INVESTIGATOR_REVIEW_DRAFT,
      ],
      display_name: "Test Nodal Officer",
    },
    apiClient: {
      get: mockGet,
      post: mockPost,
    },
  }),
}));

function renderWithQuery(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("NotificationBell, GraphExplorerWorkspace, and InvestigatorPanel", () => {
  it("renders NotificationBell dropdown from backend queries", async () => {
    mockGet.mockImplementation(async (path: string) => {
      if (path === "/v1/alerts") {
        return {
          items: [
            {
              id: "01930000-0000-7000-8000-000000000201",
              kind: "PAYER_APP_RISK",
              severity: "CRITICAL",
              reason_codes: ["ON_ACTIVE_CALL"],
              dedupe_key: "k1",
              status: "OPEN",
              created_at: "2026-12-05T05:00:00Z",
            },
          ],
          has_more: false,
        };
      }
      return { items: [], has_more: false };
    });

    renderWithQuery(<NotificationBell />);
    const btn = await screen.findByLabelText(/Notifications/);
    fireEvent.click(btn);
    expect(await screen.findByText(/CRITICAL Alert/)).toBeInTheDocument();
  });

  it("renders GraphExplorerWorkspace accessible node/edge list alternative and selection drawer", () => {
    renderWithQuery(
      <GraphExplorerWorkspace
        initialData={{
          root_account_id: "01930000-0000-7000-8000-000000000301",
          hops: 2,
          truncated: true,
          nodes: [
            {
              id: "01930000-0000-7000-8000-000000000301",
              account_id: "01930000-0000-7000-8000-000000000301",
              bank_code: "PRBA",
              is_root: true,
              is_external: false,
            },
            {
              id: "ext:rahul@prbb",
              account_id: null,
              bank_code: "PRBB",
              is_root: false,
              is_external: true,
            },
          ],
          edges: [
            {
              txn_id: "01930000-0000-7000-8000-000000000401",
              source: "01930000-0000-7000-8000-000000000301",
              target: "ext:rahul@prbb",
              amount_paise: 48000000,
              rail: "UPI",
              direction: "DEBIT",
              rrn: "612345000001",
              occurred_at: "2026-12-05T04:00:00Z",
            },
          ],
        }}
        onExpandNode={async () => ({
          root_account_id: "01930000-0000-7000-8000-000000000301",
          hops: 1,
          nodes: [],
          edges: [],
          truncated: false,
        })}
      />,
    );

    expect(screen.getByText(/Graph Truncation Notice/)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Accessible Node & Edge Table" })).toBeInTheDocument();
  });

  it("renders InvestigatorPanel with evidence bundle and synthesizes grounded draft", async () => {
    mockGet.mockImplementation(async (path: string) => {
      if (path.includes("evidence-bundle")) {
        return {
          case_id: "01930000-0000-7000-8000-000000000501",
          case_number: "CASE-PRBA-0001",
          generated_at: "2026-12-05T05:00:00Z",
          items: [
            {
              evidence_id: "EV:TXN:01930000-0000-7000-8000-000000000401",
              kind: "TRANSACTION",
              summary: "UPI transfer ₹4,80,000.00 to rahul@prbb",
              data: { amount_paise: 48000000 },
            },
          ],
        };
      }
      return { items: [], has_more: false };
    });

    renderWithQuery(
      <InvestigatorPanel
        caseId="01930000-0000-7000-8000-000000000501"
        caseNumber="CASE-PRBA-0001"
      />,
    );

    expect(await screen.findByText("EV:TXN:01930000-0000-7000-8000-000000000401")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Synthesize Grounded Draft"));
    const bodyInput = screen.getByLabelText(/Editable Draft Narrative/) as HTMLTextAreaElement;
    expect(bodyInput.value).toContain("[DRAFT — NON-BINDING");
    expect(bodyInput.value).toContain("EV:TXN:01930000-0000-7000-8000-000000000401");
  });
});
