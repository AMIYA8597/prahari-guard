"use client";

import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import { ArrowUpDown, ChevronLeft, ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils/cn";
import { EmptyState, ErrorState } from "./EmptyState";
import { LoadingSkeleton } from "./LoadingSkeleton";

export interface DataTableProps<TData> {
  data: TData[];
  columns: ColumnDef<TData, unknown>[];
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  emptyTitle?: string;
  emptyDescription?: string;
  emptyAction?: ReactNode;
  renderMobileCard?: (row: TData) => ReactNode;
  onRowClick?: (row: TData) => void;
  hasMore?: boolean;
  onNextPage?: () => void;
  onPrevPage?: () => void;
  hasPrevPage?: boolean;
  caption?: string;
}

export function DataTable<TData>({
  data,
  columns,
  loading = false,
  error,
  onRetry,
  emptyTitle = "No matching records",
  emptyDescription = "Adjust your filters or check back once backend events arrive.",
  emptyAction,
  renderMobileCard,
  onRowClick,
  hasMore = false,
  onNextPage,
  onPrevPage,
  hasPrevPage = false,
  caption,
}: DataTableProps<TData>) {
  const [sorting, setSorting] = useState<SortingState>([]);

  // eslint-disable-next-line react-hooks/incompatible-library -- TanStack Table v8 API opts out of React Compiler memoization
  const table = useReactTable({
    data,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  if (loading) {
    return <LoadingSkeleton rows={6} />;
  }

  if (error) {
    return <ErrorState error={error} onRetry={onRetry} />;
  }

  if (data.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} action={emptyAction} />;
  }

  return (
    <div className="space-y-3">
      {renderMobileCard ? (
        <div className="space-y-2.5 md:hidden">
          {data.map((row, idx) => (
            <div
              key={idx}
              className={cn(
                "rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-4",
                onRowClick && "cursor-pointer hover:border-[var(--brand-cyan)]",
              )}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
            >
              {renderMobileCard(row)}
            </div>
          ))}
        </div>
      ) : null}

      <div
        className={cn(
          "overflow-x-auto rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)]",
          renderMobileCard ? "hidden md:block" : "block",
        )}
      >
        <table className="w-full border-collapse text-left text-sm">
          {caption ? <caption className="sr-only">{caption}</caption> : null}
          <thead className="border-b border-[var(--border-default)] bg-[var(--bg-subtle)] text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
            {table.getHeaderGroups().map((headerGroup) => (
              <tr key={headerGroup.id}>
                {headerGroup.headers.map((header) => {
                  const canSort = header.column.getCanSort();
                  return (
                    <th key={header.id} scope="col" className="px-4 py-3 whitespace-nowrap">
                      {header.isPlaceholder ? null : canSort ? (
                        <button
                          type="button"
                          onClick={header.column.getToggleSortingHandler()}
                          className="inline-flex items-center gap-1 hover:text-[var(--ink-primary)] cursor-pointer"
                        >
                          {flexRender(header.column.columnDef.header, header.getContext())}
                          <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                        </button>
                      ) : (
                        flexRender(header.column.columnDef.header, header.getContext())
                      )}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {table.getRowModel().rows.map((row) => (
              <tr
                key={row.id}
                onClick={onRowClick ? () => onRowClick(row.original) : undefined}
                className={cn(
                  "transition-colors hover:bg-[var(--bg-subtle)]/60",
                  onRowClick && "cursor-pointer",
                )}
              >
                {row.getVisibleCells().map((cell) => (
                  <td key={cell.id} className="px-4 py-3 align-middle text-[var(--ink-primary)]">
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {(hasPrevPage || hasMore) && (
        <div className="flex items-center justify-between gap-2 text-xs text-[var(--ink-muted)]">
          <span>Showing {data.length} records</span>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={onPrevPage} disabled={!hasPrevPage}>
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Previous
            </Button>
            <Button variant="outline" size="sm" onClick={onNextPage} disabled={!hasMore}>
              Next
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
