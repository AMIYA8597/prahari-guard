"use client";

import cytoscape, { type Core } from "cytoscape";
import { Download, Expand, LocateFixed, Route, ZoomIn, ZoomOut } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import type { AccountNeighbourhoodOut, GraphEdgeOut, GraphNodeOut } from "@/types/api/contracts";

const MAX_CLIENT_NODES = 150;
const MAX_CLIENT_EDGES = 300;

export interface GraphExplorerWorkspaceProps {
  initialData: AccountNeighbourhoodOut;
  onExpandNode: (accountId: string) => Promise<AccountNeighbourhoodOut>;
}

export function GraphExplorerWorkspace({ initialData, onExpandNode }: GraphExplorerWorkspaceProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);

  const [nodes, setNodes] = useState<GraphNodeOut[]>(initialData.nodes);
  const [edges, setEdges] = useState<GraphEdgeOut[]>(initialData.edges);
  const [truncated, setTruncated] = useState(initialData.truncated);
  const [selectedNode, setSelectedNode] = useState<GraphNodeOut | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<GraphEdgeOut | null>(null);
  const [railFilter, setRailFilter] = useState("");
  const [scopeFilter, setScopeFilter] = useState<"ALL" | "INTERNAL" | "EXTERNAL">("ALL");
  const [searchTerm, setSearchTerm] = useState("");
  const [expanding, setExpanding] = useState(false);
  const [expandError, setExpandError] = useState<string | null>(null);
  const [shortestPathInfo, setShortestPathInfo] = useState<string | null>(null);
  const [canvasUnavailable, setCanvasUnavailable] = useState(false);

  const [prevInitial, setPrevInitial] = useState(initialData);
  if (prevInitial !== initialData) {
    setPrevInitial(initialData);
    setNodes(initialData.nodes);
    setEdges(initialData.edges);
    setTruncated(initialData.truncated);
    setSelectedNode(null);
    setSelectedEdge(null);
    setShortestPathInfo(null);
  }

  const filteredNodes = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return nodes.filter((n) => {
      if (scopeFilter === "INTERNAL" && n.is_external) return false;
      if (scopeFilter === "EXTERNAL" && !n.is_external) return false;
      if (q) {
        const hay = `${n.id} ${n.account_id ?? ""} ${n.bank_code ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [nodes, scopeFilter, searchTerm]);

  const visibleNodeIds = useMemo(() => new Set(filteredNodes.map((n) => n.id)), [filteredNodes]);

  const filteredEdges = useMemo(
    () =>
      edges.filter((e) => {
        if (railFilter && e.rail !== railFilter) return false;
        return visibleNodeIds.has(e.source) && visibleNodeIds.has(e.target);
      }),
    [edges, railFilter, visibleNodeIds],
  );

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    let cy: Core;
    try {
      cy = cytoscape({
        container: el,
        elements: [
          ...filteredNodes.map((n) => ({
            data: {
              id: n.id,
              label: n.bank_code ? `${n.bank_code} · ${shortId(n.id, 6, 4)}` : shortId(n.id, 6, 4),
              kind: n.is_root ? "root" : n.is_external ? "external" : "internal",
            },
          })),
          ...filteredEdges.map((e) => ({
            data: {
              id: e.txn_id,
              source: e.source,
              target: e.target,
              rail: e.rail,
              label: `${e.rail} ${formatPaiseToInr(e.amount_paise, true)}`,
            },
          })),
        ],
        style: [
          {
            selector: "node",
            style: {
              "background-color": "#0f766e",
              label: "data(label)",
              "font-size": "10px",
              color: "#0f172a",
              "text-valign": "bottom",
              "text-margin-y": 5,
              width: 30,
              height: 30,
              "border-width": 2,
              "border-color": "#ffffff",
            },
          },
          {
            selector: 'node[kind = "root"]',
            style: {
              "background-color": "#0b2545",
              shape: "diamond",
              width: 38,
              height: 38,
              "border-color": "#38bdf8",
              "border-width": 3,
            },
          },
          {
            selector: 'node[kind = "external"]',
            style: {
              "background-color": "#d97706",
              shape: "round-rectangle",
            },
          },
          {
            selector: "node:selected",
            style: {
              "border-color": "#0284c7",
              "border-width": 4,
            },
          },
          {
            selector: "edge",
            style: {
              width: 2,
              "line-color": "#64748b",
              "target-arrow-color": "#64748b",
              "target-arrow-shape": "triangle",
              "curve-style": "bezier",
              label: "data(label)",
              "font-size": "9px",
              color: "#334155",
              "text-rotation": "autorotate",
            },
          },
          {
            selector: 'edge[rail = "UPI"]',
            style: {
              "line-color": "#0284c7",
              "target-arrow-color": "#0284c7",
            },
          },
          {
            selector: 'edge[rail = "IMPS"]',
            style: {
              "line-color": "#ea580c",
              "target-arrow-color": "#ea580c",
            },
          },
          {
            selector: "edge.highlighted, node.highlighted",
            style: {
              "line-color": "#dc2626",
              "target-arrow-color": "#dc2626",
              "border-color": "#dc2626",
              width: 3.5,
            },
          },
        ],
        layout: {
          name: "cose",
          animate: false,
          padding: 32,
        },
      });
    } catch {
      queueMicrotask(() => setCanvasUnavailable(true));
      return;
    }

    queueMicrotask(() => setCanvasUnavailable(false));
    cy.on("tap", "node", (evt) => {
      const id = evt.target.id();
      const found = filteredNodes.find((n) => n.id === id) ?? null;
      setSelectedNode(found);
      setSelectedEdge(null);
    });

    cy.on("tap", "edge", (evt) => {
      const id = evt.target.id();
      const found = filteredEdges.find((e) => e.txn_id === id) ?? null;
      setSelectedEdge(found);
      setSelectedNode(null);
    });

    cyRef.current = cy;
    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [filteredNodes, filteredEdges]);

  const handleExpandSelected = async () => {
    if (!selectedNode?.account_id) return;
    setExpanding(true);
    setExpandError(null);
    try {
      const next = await onExpandNode(selectedNode.account_id);
      const nodeMap = new Map(nodes.map((n) => [n.id, n]));
      for (const n of next.nodes) {
        if (nodeMap.size >= MAX_CLIENT_NODES) {
          setTruncated(true);
          break;
        }
        if (!nodeMap.has(n.id)) nodeMap.set(n.id, n);
      }
      const edgeMap = new Map(edges.map((e) => [e.txn_id, e]));
      for (const e of next.edges) {
        if (edgeMap.size >= MAX_CLIENT_EDGES) {
          setTruncated(true);
          break;
        }
        if (!edgeMap.has(e.txn_id)) edgeMap.set(e.txn_id, e);
      }
      setNodes(Array.from(nodeMap.values()));
      setEdges(Array.from(edgeMap.values()));
      if (next.truncated) setTruncated(true);
    } catch (err) {
      setExpandError(err instanceof Error ? err.message : "Failed to expand neighbourhood");
    } finally {
      setExpanding(false);
    }
  };

  const handleShortestPath = () => {
    const cy = cyRef.current;
    if (!cy || !selectedNode) return;
    cy.elements().removeClass("highlighted");
    const rootNode = nodes.find((n) => n.is_root);
    if (!rootNode) return;
    // Look nodes up by id, never via a `#id` selector: UUIDs may start with a digit, which is
    // not a valid CSS identifier and makes the selector throw or match nothing.
    const root = cy.getElementById(rootNode.id);
    const target = cy.getElementById(selectedNode.id);
    if (root.empty() || target.empty()) {
      setShortestPathInfo(`Node ${shortId(selectedNode.id)} is not in the visible graph.`);
      return;
    }
    const dijkstra = cy.elements().dijkstra({ root, directed: false });
    const dist = dijkstra.distanceTo(target);
    if (!Number.isFinite(dist)) {
      setShortestPathInfo(`No path in current visible graph to ${shortId(selectedNode.id)}.`);
      return;
    }
    const path = dijkstra.pathTo(target);
    path.addClass("highlighted");
    setShortestPathInfo(`Highlighted shortest path (${Math.round(dist)} hops) from root to ${shortId(selectedNode.id)}.`);
  };

  const handleExport = () => {
    const payload = {
      root_account_id: initialData.root_account_id,
      exported_at: new Date().toISOString(),
      truncated,
      nodes: filteredNodes,
      edges: filteredEdges,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `prahari-graph-${shortId(initialData.root_account_id, 8, 0)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const selectedNodeDegree = useMemo(() => {
    if (!selectedNode) return { inbound: 0, outbound: 0 };
    return {
      inbound: filteredEdges.filter((e) => e.target === selectedNode.id).length,
      outbound: filteredEdges.filter((e) => e.source === selectedNode.id).length,
    };
  }, [selectedNode, filteredEdges]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
        <div className="min-w-[200px] flex-1 space-y-1">
          <Label htmlFor="graph-node-search">Search Loaded Nodes</Label>
          <Input
            id="graph-node-search"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Filter by node ID or bank code..."
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="graph-rail-filter">Rail</Label>
          <NativeSelect id="graph-rail-filter" value={railFilter} onChange={(e) => setRailFilter(e.target.value)} className="w-32">
            <option value="">All rails</option>
            <option value="UPI">UPI</option>
            <option value="IMPS">IMPS</option>
            <option value="NEFT">NEFT</option>
            <option value="RTGS">RTGS</option>
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <Label htmlFor="graph-scope-filter">Entity Scope</Label>
          <NativeSelect
            id="graph-scope-filter"
            value={scopeFilter}
            onChange={(e) => setScopeFilter(e.target.value as "ALL" | "INTERNAL" | "EXTERNAL")}
            className="w-36"
          >
            <option value="ALL">All nodes</option>
            <option value="INTERNAL">Same Bank</option>
            <option value="EXTERNAL">External Counterparties</option>
          </NativeSelect>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button variant="outline" size="sm" onClick={() => cyRef.current?.zoom((cyRef.current?.zoom() ?? 1) * 1.2)} aria-label="Zoom in">
            <ZoomIn className="h-3.5 w-3.5" />
          </Button>
          <Button variant="outline" size="sm" onClick={() => cyRef.current?.zoom((cyRef.current?.zoom() ?? 1) * 0.8)} aria-label="Zoom out">
            <ZoomOut className="h-3.5 w-3.5" />
          </Button>
          <Button variant="outline" size="sm" onClick={() => cyRef.current?.fit(undefined, 32)} aria-label="Fit graph to screen">
            <LocateFixed className="h-3.5 w-3.5" />
            Fit
          </Button>
          <Button variant="outline" size="sm" onClick={handleExport}>
            <Download className="h-3.5 w-3.5" />
            Export JSON
          </Button>
        </div>
      </div>

      {truncated && (
        <div role="status" className="rounded-md border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
          Graph Truncation Notice: Neighbourhood results are bounded server-side and capped client-side at {MAX_CLIENT_NODES} nodes / {MAX_CLIENT_EDGES} edges to keep rendering responsive.
        </div>
      )}

      {shortestPathInfo && (
        <div role="status" className="rounded-md border border-sky-300 bg-sky-50 px-3.5 py-2 text-xs text-sky-950">
          {shortestPathInfo}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="lg:col-span-8">
          <Tabs defaultValue="canvas">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
              <TabsList>
                <TabsTrigger value="canvas">Interactive Graph (Cytoscape)</TabsTrigger>
                <TabsTrigger value="accessible-list">Accessible Node & Edge Table</TabsTrigger>
              </TabsList>
              <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--ink-muted)]">
                <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rotate-45 bg-[#0b2545]" /> Root</span>
                <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full bg-[#0f766e]" /> Internal</span>
                <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-[#d97706]" /> External</span>
                <span>Nodes: {filteredNodes.length} · Edges: {filteredEdges.length}</span>
              </div>
            </div>

            <TabsContent value="canvas" className="mt-0">
              {canvasUnavailable ? (
                <div className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-6 text-xs text-[var(--ink-secondary)]">
                  2D graph canvas is unavailable in this environment. Switch to the{" "}
                  <strong>Accessible Node &amp; Edge Table</strong> tab to inspect all nodes and edges.
                </div>
              ) : (
                <div
                  ref={containerRef}
                  role="region"
                  aria-label="Account transaction network graph"
                  className="h-[500px] w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)]"
                />
              )}
            </TabsContent>

            <TabsContent value="accessible-list" className="mt-0 space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle>Nodes ({filteredNodes.length})</CardTitle>
                  <CardDescription>Keyboard-accessible list alternative for the Cytoscape network.</CardDescription>
                </CardHeader>
                <CardContent className="max-h-60 overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                        <th className="py-2">Node ID</th>
                        <th className="py-2">Bank</th>
                        <th className="py-2">Scope</th>
                        <th className="py-2">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {filteredNodes.map((n) => (
                        <tr key={n.id}>
                          <td className="py-2 font-mono">{n.id}</td>
                          <td className="py-2 font-mono">{n.bank_code ?? "—"}</td>
                          <td className="py-2">{n.is_root ? "Root" : n.is_external ? "External" : "Internal"}</td>
                          <td className="py-2">
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                setSelectedNode(n);
                                setSelectedEdge(null);
                              }}
                            >
                              Select
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Observed Transfer Edges ({filteredEdges.length})</CardTitle>
                </CardHeader>
                <CardContent className="max-h-60 overflow-y-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                        <th className="py-2">Source → Target</th>
                        <th className="py-2">Rail</th>
                        <th className="py-2">Amount</th>
                        <th className="py-2">Occurred (IST)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {filteredEdges.map((e) => (
                        <tr
                          key={e.txn_id}
                          onClick={() => {
                            setSelectedEdge(e);
                            setSelectedNode(null);
                          }}
                          className="cursor-pointer hover:bg-[var(--bg-subtle)]"
                        >
                          <td className="py-2 font-mono">
                            {shortId(e.source)} → {shortId(e.target)}
                          </td>
                          <td className="py-2 font-mono">{e.rail}</td>
                          <td className="py-2 tabular-nums font-semibold">{formatPaiseToInr(e.amount_paise)}</td>
                          <td className="py-2 tabular-nums">{formatIstDateTime(e.occurred_at, true)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>
        </div>

        <Card className="lg:col-span-4 h-fit">
          <CardHeader>
            <CardTitle>Graph Detail Drawer</CardTitle>
            <CardDescription>Select a node or observed transfer edge to inspect attributes.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!selectedNode && !selectedEdge && (
              <p className="text-xs text-[var(--ink-muted)]">
                Click any node or edge on the canvas (or select a row in the accessible table) to view details.
              </p>
            )}

            {selectedNode && (
              <div className="space-y-3 text-xs">
                <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2.5">
                  <p className="text-[10px] font-semibold uppercase text-[var(--ink-muted)]">Selected Account Node</p>
                  <p className="mt-1 font-mono break-all font-semibold">{selectedNode.id}</p>
                </div>
                <dl className="space-y-2">
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Institution</dt>
                    <dd className="font-mono">{selectedNode.bank_code ?? "External / Unknown"}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Classification</dt>
                    <dd>{selectedNode.is_root ? "Root Account" : selectedNode.is_external ? "External Entity" : "Internal Account"}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Visible Degree</dt>
                    <dd className="tabular-nums">In: {selectedNodeDegree.inbound} · Out: {selectedNodeDegree.outbound}</dd>
                  </div>
                </dl>
                {expandError && <p className="text-xs text-red-700">{expandError}</p>}
                <div className="flex flex-col gap-2 pt-1">
                  {selectedNode.account_id && (
                    <>
                      <Button size="sm" onClick={handleExpandSelected} disabled={expanding}>
                        <Expand className="h-3.5 w-3.5" />
                        {expanding ? "Expanding..." : "Expand Neighbourhood (1 Hop)"}
                      </Button>
                      <Button size="sm" variant="outline" onClick={handleShortestPath}>
                        <Route className="h-3.5 w-3.5" />
                        Highlight Shortest Path from Root
                      </Button>
                      <Button size="sm" variant="teal" asChild>
                        <Link href={`/dashboard/accounts/${selectedNode.account_id}`}>Open Account Mule Profile</Link>
                      </Button>
                    </>
                  )}
                </div>
              </div>
            )}

            {selectedEdge && (
              <div className="space-y-3 text-xs">
                <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2.5">
                  <p className="text-[10px] font-semibold uppercase text-[var(--ink-muted)]">Observed Transfer Edge</p>
                  <p className="mt-1 font-mono break-all font-semibold">{selectedEdge.txn_id}</p>
                </div>
                <dl className="space-y-2">
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Amount</dt>
                    <dd className="font-bold tabular-nums">{formatPaiseToInr(selectedEdge.amount_paise)}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Rail / Direction</dt>
                    <dd className="font-mono">{selectedEdge.rail} · {selectedEdge.direction}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">RRN</dt>
                    <dd className="font-mono">{selectedEdge.rrn ?? "—"}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Occurred</dt>
                    <dd className="tabular-nums">{formatIstDateTime(selectedEdge.occurred_at)}</dd>
                  </div>
                  <div>
                    <dt className="text-[var(--ink-muted)]">Source → Target</dt>
                    <dd className="mt-1 font-mono text-[11px] break-all">
                      {selectedEdge.source} → {selectedEdge.target}
                    </dd>
                  </div>
                </dl>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
