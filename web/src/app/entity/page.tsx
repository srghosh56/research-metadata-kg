"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import GraphView, { type GraphEdge, type GraphNode } from "@/components/GraphView";
import { API_URL, entityHref, shortIri } from "@/lib/api";

type Row = Record<string, string>;
type Entity = { iri: string; label: string | null; types: string[]; outgoing: Row[]; incoming: Row[]; provenance: Row[] };

function kindOf(iri: string): string {
  if (iri.includes("/output/")) return "output";
  if (iri.includes("/person/")) return "person";
  if (iri.includes("/org/")) return "organisation";
  if (iri.includes("/subject/")) return "subject";
  return "other";
}

function EntityView() {
  const iri = useSearchParams().get("iri") ?? "";
  const router = useRouter();
  // Result keyed by the IRI it belongs to; a stale result means "loading".
  const [loaded, setLoaded] = useState<{ iri: string; entity: Entity | null; error: string | null }>({
    iri: "",
    entity: null,
    error: null,
  });

  useEffect(() => {
    if (!iri) return;
    let active = true;
    fetch(`${API_URL}/entities/${encodeURIComponent(iri)}`)
      .then(async (r) => {
        const result = r.ok
          ? { iri, entity: (await r.json()) as Entity, error: null }
          : { iri, entity: null, error: `Not found (${r.status})` };
        if (active) setLoaded(result);
      })
      .catch(() => active && setLoaded({ iri, entity: null, error: "API unreachable" }));
    return () => {
      active = false;
    };
  }, [iri]);

  const entity = loaded.iri === iri ? loaded.entity : null;
  const error = loaded.iri === iri ? loaded.error : null;

  const graph = useMemo(() => {
    if (!entity) return { nodes: [] as GraphNode[], edges: [] as GraphEdge[] };
    const nodes = new Map<string, GraphNode>([[iri, { id: iri, label: entity.label ?? shortIri(iri), kind: "start" }]]);
    const edges: GraphEdge[] = [];
    for (const r of entity.outgoing) {
      if (!r.o.startsWith("http") || r.p.endsWith("#type")) continue;
      nodes.set(r.o, { id: r.o, label: r.label ?? shortIri(r.o), kind: kindOf(r.o) });
      edges.push({ source: iri, target: r.o, label: shortIri(r.p) });
    }
    for (const r of entity.incoming.slice(0, 60)) {
      nodes.set(r.s, { id: r.s, label: r.label ?? shortIri(r.s), kind: kindOf(r.s) });
      edges.push({ source: r.s, target: iri, label: shortIri(r.p) });
    }
    return { nodes: [...nodes.values()], edges };
  }, [entity, iri]);

  const select = useCallback((id: string) => router.push(entityHref(id)), [router]);

  if (!iri) return <p>No entity selected.</p>;
  if (error) return <p className="error">{error}</p>;
  if (!entity) return <p className="muted">Loading…</p>;

  const literals = entity.outgoing.filter((r) => !r.o.startsWith("http"));
  return (
    <>
      <div className="panel">
        <h2 data-testid="entity-title" style={{ marginTop: 0 }}>{entity.label ?? shortIri(iri)}</h2>
        <div className="muted">{iri}</div>
        <div>{entity.types.map((t) => <span key={t} className="tag">{shortIri(t)}</span>)}</div>
        <p>
          <Link data-testid="impact-link" href={`/impact?iri=${encodeURIComponent(iri)}`}>What is affected if this changes? →</Link>
        </p>
      </div>
      <div className="row">
        <div className="panel grow">
          <h3>Neighbourhood</h3>
          <GraphView nodes={graph.nodes} edges={graph.edges} onSelect={select} />
        </div>
        <div className="panel" style={{ flex: "0 1 400px" }}>
          <h3>Properties</h3>
          <table>
            <tbody>
              {literals.map((r, i) => (
                <tr key={i}><td className="muted">{shortIri(r.p)}</td><td>{r.o}</td></tr>
              ))}
            </tbody>
          </table>
          <h3>Provenance</h3>
          <table>
            <thead><tr><th>record graph</th><th>run</th><th>started</th></tr></thead>
            <tbody>
              {entity.provenance.map((r, i) => (
                <tr key={i}><td>{shortIri(r.g)}</td><td>{r.run ? shortIri(r.run) : "—"}</td><td>{r.started ?? ""}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

export default function EntityPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><EntityView /></Suspense>;
}
