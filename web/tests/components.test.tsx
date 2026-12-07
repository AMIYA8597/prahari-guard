import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { DataTable } from "@/components/shared/DataTable";
import { EvidenceReference } from "@/components/shared/EvidenceReference";
import { FilterBar, SearchInput } from "@/components/shared/FilterBar";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { ScoreIndicator } from "@/components/shared/ScoreIndicator";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { PERMISSIONS } from "@/lib/permissions/rbac";

describe("Core PRAHARI UI Components", () => {
  it("renders RiskBadge with text labels and never masks unavailable as LOW", () => {
    const { rerender } = render(<RiskBadge score={0.89} showScore />);
    expect(screen.getByText("Critical Risk")).toBeInTheDocument();
    expect(screen.getByText("(89.0%)")).toBeInTheDocument();

    rerender(<RiskBadge score={0.05} status="UNAVAILABLE" showScore />);
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
    expect(screen.queryByText("Low Risk")).not.toBeInTheDocument();
  });

  it("keeps StatusBadge domain enums distinct", () => {
    render(
      <div>
        <StatusBadge domain="alert" status="OPEN" />
        <StatusBadge domain="hold" status="PROPOSED" />
        <StatusBadge domain="draft" status="DRAFT" />
      </div>,
    );
    expect(screen.getByText("Open")).toBeInTheDocument();
    expect(screen.getByText("Proposed")).toBeInTheDocument();
    expect(screen.getByText("Draft — Needs Review")).toBeInTheDocument();
  });

  it("renders ScoreIndicator with model metadata and non-proof disclaimer", () => {
    render(<ScoreIndicator label="Payer Risk" score={0.78} modelVersion="payer-lgbm-v1" />);
    expect(screen.getByText("High Risk")).toBeInTheDocument();
    expect(screen.getByText("0.7800")).toBeInTheDocument();
    expect(screen.getByText("Model: payer-lgbm-v1")).toBeInTheDocument();
  });

  it("renders FilterBar and SearchInput reset behaviour", () => {
    const onChange = vi.fn();
    const onReset = vi.fn();
    render(
      <FilterBar hasActiveFilters onReset={onReset}>
        <SearchInput value="PRBA" onChange={onChange} />
      </FilterBar>,
    );
    fireEvent.click(screen.getByText("Reset filters"));
    expect(onReset).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByLabelText("Clear search"));
    expect(onChange).toHaveBeenCalledWith("");
  });

  it("renders DataTable rows and empty state", () => {
    const { rerender } = render(
      <DataTable
        data={[{ id: "1", name: "CASE-001" }]}
        columns={[{ accessorKey: "name", header: "Case Ref" }]}
      />,
    );
    expect(screen.getByText("CASE-001")).toBeInTheDocument();

    rerender(
      <DataTable
        data={[]}
        columns={[{ accessorKey: "name", header: "Case Ref" }]}
        emptyTitle="No active cases"
        emptyDescription="Nothing to display"
      />,
    );
    expect(screen.getByText("No active cases")).toBeInTheDocument();
  });

  it("renders EvidenceReference and handles selection callback", () => {
    const onSelect = vi.fn();
    render(<EvidenceReference evidenceId="EV:TXN:1234" summary="Transfer" onSelect={onSelect} />);
    fireEvent.click(screen.getByText("EV:TXN:1234"));
    expect(onSelect).toHaveBeenCalledWith("EV:TXN:1234");
  });

  it("enforces mandatory remarks inside ConfirmationDialog", async () => {
    const onConfirm = vi.fn();
    render(
      <ConfirmationDialog
        open
        onOpenChange={() => {}}
        title="Reject Hold"
        description="Confirm rejection"
        requireRemarks
        remarksMinLength={5}
        onConfirm={onConfirm}
      />,
    );
    fireEvent.click(screen.getByText("Confirm"));
    expect(screen.getByText("Please enter at least 5 characters.")).toBeInTheDocument();
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Justification / Remarks"), {
      target: { value: "Verified legitimate merchant credit" },
    });
    fireEvent.click(screen.getByText("Confirm"));
    await waitFor(() => expect(onConfirm).toHaveBeenCalledWith("Verified legitimate merchant credit"));
  });

  it("hides restricted controls via PermissionGate", () => {
    render(
      <PermissionGate
        grantedPermissions={[PERMISSIONS.HOLDS_READ]}
        permission={PERMISSIONS.HOLDS_APPROVE}
        fallback={<span>Read-only</span>}
      >
        <button type="button">Approve Hold</button>
      </PermissionGate>,
    );
    expect(screen.queryByText("Approve Hold")).not.toBeInTheDocument();
    expect(screen.getByText("Read-only")).toBeInTheDocument();
  });
});
