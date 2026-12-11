"use client";

import { useEffect, useState } from "react";
import { API_URL } from "@/lib/api";

type Example = { id: string; group: string; title: string; query: string };

export default function SparqlPage() {
  const [examples, setExamples] = useState<Example[]>([]);
  const [query, setQuery] = useState("SELECT ?d ?title WHERE { ?d a rmkg:Dataset ; rmkg:title ?title } LIMIT 10");
  const [rows, setRows] = useState<Record<string, string>[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [executed, setExecuted] = useState("");

  useEffect(() => {
    fetch(`${API_URL}/examples`).then((r) => r.json()).then((d: { examples: Example[] }) => setExamples(d.examples)).catch(() => undefined);
  }, []);

  const run = async () => {
    setError(null);
    const r = await fetch(`${API_URL}/sparql`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ query }) });
    const body = await r.json();
    if (!r.ok) {
      setError(body.detail ?? `HTTP ${r.status}`);
      setRows([]);
      return;
    }
    setRows(body.rows);
    setExecuted(body.query);
  };

  const columns = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  return (
    <div className="row">
      <aside className="panel" style={{ flex: "0 0 300px", maxHeight: 640, overflow: "auto" }}>
        <h3 style={{ marginTop: 0 }}>Examples</h3>
        {examples.map((e) => (
          <div key={e.id}><a href="#" onClick={(ev) => { ev.preventDefault(); setQuery(e.query); }}>{e.title}</a></div>
        ))}
      </aside>
      <div className="panel grow">
        <textarea aria-label="sparql" rows={12} value={query} onChange={(e) => setQuery(e.target.value)} />
        <p><button onClick={() => void run()}>Run (read-only, guarded)</button></p>
        {error && <pre className="error">{error}</pre>}
        {executed && <details><summary className="muted">Executed query</summary><pre>{executed}</pre></details>}
        <table>
          <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{columns.map((c) => <td key={c}>{r[c]}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </div>
  );
}
