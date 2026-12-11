"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import GraphView, { type GraphEdge, type GraphNode } from "@/components/GraphView";
import { API_URL, entityHref, shortIri } from "@/lib/api";

type Step = { from: string; link: string; to: string; via?: string };
type Affected = { iri: string; label: string | null; ring: number; distance: number; score: number; path: Step[] };
type Impact = { start: { iri: string; label: string | null }; count: number; affected: Affected[] };

function ImpactView() {
  const iri = useSearchParams().get("iri") ?? "";
  const [data, setData] = useState<Impact | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!iri) return;
    fetch(`${API_URL}/impact/${encodeURIComponent(iri)}?depth=3&limit=100`)
      .then(async (r) => (r.ok ? setData((await r.json()) as Impact) : setError(`Failed (${r.status})`)))
      .catch(() => setError("API unreachable"));
  }, [iri]);

  const graph = useMemo(() => {
    if (!data) return { nodes: [] as GraphNode[], edges: [] as GraphEdge[] };
    const chosen = data.affected.find((a) => a.iri === selected);
    const onPath = new Set(chosen ? chosen.path.flatMap((s) => [s.from, s.to]) : []);
    const nodes = new Map<string, GraphNode>([[iri, { id: iri, label: data.start.label ?? shortIri(iri), kind: "start" }]]);
    const edges = new Map<string, GraphEdge>();
    for (const a of data.affected.slice(0, 80)) {
      nodes.set(a.iri, { id: a.iri, label: a.label ?? shortIri(a.iri), kind: a.ring === 1 ? "output" : "other", highlight: onPath.has(a.iri) });
      for (const s of a.path) {
        if (!nodes.has(s.from)) nodes.set(s.from, { id: s.from, label: shortIri(s.from), kind: "other" });
        edges.set(`${s.from}|${s.to}|${s.link}`, {
          source: s.from,
          target: s.to,
          label: s.link,
          highlight: onPath.has(s.from) && onPath.has(s.to),
        });
      }
    }
    return { nodes: [...nodes.values()], edges: [...edges.values()] };
  }, [data, iri, selected]);

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p className="muted">Computing impact…</p>;
  return (
    <>
      <div className="panel">
        <h2 style={{ marginTop: 0 }}>Impact of changing: <Link href={entityHref(iri)}>{data.start.label ?? shortIri(iri)}</Link></h2>
        <p data-testid="impact-count">{data.count} affected entities. Select one to highlight the path that explains it.</p>
      </div>
      <div className="row">
        <div className="panel grow"><GraphView nodes={graph.nodes} edges={graph.edges} onSelect={setSelected} /></div>
        <div className="panel" style={{ flex: "0 1 460px", maxHeight: 520, overflow: "auto" }}>
          <table data-testid="impact-table">
            <thead><tr><th>affected</th><th>path</th><th>score</th></tr></thead>
            <tbody>
              {data.affected.map((a) => (
                <tr key={a.iri} onClick={() => setSelected(a.iri)} style={{ cursor: "pointer", fontWeight: a.iri === selected ? 600 : 400 }}>
                  <td>{a.label ?? shortIri(a.iri)}</td>
                  <td className="muted">{a.path.map((s) => s.link).join(" → ")}</td>
                  <td>{a.score}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

export default function ImpactPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><ImpactView /></Suspense>;
}
