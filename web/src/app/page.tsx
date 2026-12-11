"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { api, entityHref } from "@/lib/api";

type Hit = { iri: string; title?: string; label?: string; type?: string; kind?: string; score?: number };
type Facets = Record<string, [string, number][]>;

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [mode, setMode] = useState("hybrid");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [hits, setHits] = useState<Hit[]>([]);
  const [facets, setFacets] = useState<Facets>({});
  const [error, setError] = useState<string | null>(null);
  const [searched, setSearched] = useState(false);

  const run = useCallback(
    async (nextFilters: Record<string, string> = filters) => {
      if (q.trim().length < 2) return;
      setError(null);
      const { data, error: err } = await api.GET("/search", {
        params: {
          query: {
            q,
            mode: mode as "label" | "bm25" | "dense" | "hybrid",
            limit: 20,
            type: (nextFilters.type as "Dataset" | "Software" | "Publication" | "OtherOutput") || undefined,
            year: nextFilters.year ? Number(nextFilters.year) : undefined,
            licence: nextFilters.licence || undefined,
          },
        },
      });
      setSearched(true);
      if (err || !data) {
        setError("Search failed");
        return;
      }
      const body = data as { results: Hit[]; facets?: Facets };
      setHits(body.results);
      setFacets(body.facets ?? {});
    },
    [q, mode, filters],
  );

  const toggle = (key: string, value: string) => {
    const next = { ...filters };
    if (next[key] === value) delete next[key];
    else next[key] = value;
    setFilters(next);
    void run(next);
  };

  return (
    <>
      <div className="panel">
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
        >
          <input
            aria-label="search"
            className="grow"
            placeholder="Search datasets, software, publications… (or names in label mode)"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <select aria-label="mode" value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="hybrid">hybrid</option>
            <option value="bm25">BM25</option>
            <option value="dense">dense</option>
            <option value="label">names (people, orgs, subjects)</option>
          </select>
          <button type="submit">Search</button>
        </form>
      </div>
      <div className="row">
        {Object.keys(facets).length > 0 && (
          <aside className="panel" style={{ flex: "0 0 260px" }}>
            {Object.entries(facets).map(([key, values]) => (
              <div key={key} style={{ marginBottom: 12 }}>
                <div className="muted">{key}</div>
                {values.map(([value, n]) => (
                  <button
                    key={value}
                    className={filters[key] === value ? "" : "secondary"}
                    style={{ margin: "2px 4px 2px 0", fontSize: 12 }}
                    onClick={() => (key === "subject" ? undefined : toggle(key, value))}
                    disabled={key === "subject"}
                  >
                    {value.replace("https://spdx.org/licenses/", "")} ({n})
                  </button>
                ))}
              </div>
            ))}
          </aside>
        )}
        <section className="panel grow">
          {error && <p className="error">{error}</p>}
          {searched && hits.length === 0 && !error && <p className="muted">No results.</p>}
          <ol data-testid="results">
            {hits.map((h) => (
              <li key={h.iri} style={{ marginBottom: 8 }}>
                <Link href={entityHref(h.iri)}>{h.title || h.label || h.iri}</Link>{" "}
                <span className="tag">{h.type || h.kind}</span>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </>
  );
}
