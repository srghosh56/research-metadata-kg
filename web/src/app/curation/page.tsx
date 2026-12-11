"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { API_URL, entityHref, shortIri } from "@/lib/api";

type Suggestion = {
  id: number;
  kind: string;
  origin: string;
  subject_iri: string;
  payload: Record<string, unknown>;
  confidence: number | null;
};

export default function CurationPage() {
  const [items, setItems] = useState<Suggestion[]>([]);
  const [apiKey, setApiKey] = useState("");
  const [reasons, setReasons] = useState<Record<number, string>>({});
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(() => {
    fetch(`${API_URL}/curation?status=pending&limit=50`)
      .then((r) => r.json())
      .then((d: { suggestions: Suggestion[] }) => setItems(d.suggestions))
      .catch(() => setMessage("API unreachable"));
  }, []);

  useEffect(load, [load]);

  const decide = async (id: number, action: "accept" | "reject") => {
    const r = await fetch(`${API_URL}/curation/${id}/${action}`, {
      method: "POST",
      headers: { "content-type": "application/json", "X-API-Key": apiKey },
      body: JSON.stringify({ reason: reasons[id] || null }),
    });
    setMessage(r.ok ? `Suggestion #${id} ${action}ed.` : `Failed (${r.status}): ${(await r.json()).detail ?? ""}`);
    if (r.ok) load();
  };

  return (
    <div className="panel">
      <h2 style={{ marginTop: 0 }}>Curation queue</h2>
      <p className="muted">Suggestions from entity resolution, the agent and enrichment. Nothing changes in the graph until a curator accepts.</p>
      <input aria-label="api key" type="password" placeholder="API key" value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
      {message && <p data-testid="curation-message">{message}</p>}
      <table data-testid="curation-table">
        <thead><tr><th>#</th><th>kind</th><th>subject</th><th>proposal</th><th>confidence</th><th>reason</th><th></th></tr></thead>
        <tbody>
          {items.map((s) => (
            <tr key={s.id}>
              <td>{s.id}</td>
              <td><span className="tag">{s.kind}</span><span className="tag">{s.origin}</span></td>
              <td><Link href={entityHref(s.subject_iri)}>{shortIri(s.subject_iri)}</Link></td>
              <td className="muted">{Object.entries(s.payload).filter(([k]) => k !== "question").map(([k, v]) => `${k}: ${String(v).replace("https://w3id.org/rmkg/id/", "")}`).join("; ")}</td>
              <td>{s.confidence ?? "—"}</td>
              <td><input aria-label={`reason ${s.id}`} value={reasons[s.id] ?? ""} onChange={(e) => setReasons({ ...reasons, [s.id]: e.target.value })} /></td>
              <td style={{ whiteSpace: "nowrap" }}>
                <button onClick={() => void decide(s.id, "accept")}>Accept</button>{" "}
                <button className="secondary" onClick={() => void decide(s.id, "reject")}>Reject</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
