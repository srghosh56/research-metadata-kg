"use client";

import { useEffect, useRef } from "react";
import type { Core, ElementDefinition } from "cytoscape";

export type GraphNode = { id: string; label: string; kind?: string; highlight?: boolean };
export type GraphEdge = { source: string; target: string; label: string; highlight?: boolean };

const COLORS: Record<string, string> = {
  start: "#b45309",
  output: "#2563eb",
  person: "#059669",
  organisation: "#7c3aed",
  subject: "#db2777",
  other: "#64748b",
};

/** Cytoscape.js neighbourhood / path view. Clicking a node calls onSelect. */
export default function GraphView({
  nodes,
  edges,
  onSelect,
  height = 420,
}: {
  nodes: GraphNode[];
  edges: GraphEdge[];
  onSelect?: (id: string) => void;
  height?: number;
}) {
  const container = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);

  useEffect(() => {
    let cancelled = false;
    void import("cytoscape").then(({ default: cytoscape }) => {
      if (cancelled || !container.current) return;
      const elements: ElementDefinition[] = [
        ...nodes.map((n) => ({ data: { id: n.id, label: n.label, kind: n.kind ?? "other", hl: n.highlight ? 1 : 0 } })),
        ...edges.map((e, i) => ({
          data: { id: `e${i}`, source: e.source, target: e.target, label: e.label, hl: e.highlight ? 1 : 0 },
        })),
      ];
      cy.current?.destroy();
      cy.current = cytoscape({
        container: container.current,
        elements,
        layout: { name: "cose", animate: false, nodeRepulsion: () => 9000 },
        style: [
          {
            selector: "node",
            style: {
              label: "data(label)",
              "font-size": 9,
              "text-wrap": "ellipsis",
              "text-max-width": "120px",
              width: 18,
              height: 18,
              "background-color": (ele) => COLORS[String(ele.data("kind"))] ?? COLORS.other,
            },
          },
          { selector: "node[hl = 1]", style: { "border-width": 3, "border-color": "#f59e0b" } },
          {
            selector: "edge",
            style: {
              label: "data(label)",
              "font-size": 7,
              width: 1.2,
              "curve-style": "bezier",
              "target-arrow-shape": "triangle",
              "line-color": "#94a3b8",
              "target-arrow-color": "#94a3b8",
            },
          },
          {
            selector: "edge[hl = 1]",
            style: { width: 3, "line-color": "#f59e0b", "target-arrow-color": "#f59e0b" },
          },
        ],
      });
      cy.current.on("tap", "node", (evt) => onSelect?.(evt.target.id()));
    });
    return () => {
      cancelled = true;
      cy.current?.destroy();
      cy.current = null;
    };
  }, [nodes, edges, onSelect]);

  return <div ref={container} data-testid="graph" style={{ height, border: "1px solid var(--line)", borderRadius: 8 }} />;
}
