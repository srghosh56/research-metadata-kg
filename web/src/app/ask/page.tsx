"use client";

import Link from "next/link";
import { useState } from "react";
import { API_URL, entityHref, shortIri } from "@/lib/api";

type Answer = {
  question: string;
  answer: string;
  intent: string;
  sparql: string | null;
  citations: string[];
  rows: Record<string, string>[];
  attempts: number;
  refused: boolean;
};

export default function AskPage() {
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<Answer[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ask = async () => {
    if (question.trim().length < 3) return;
    setBusy(true);
    setError(null);
    const r = await fetch(`${API_URL}/ask`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ question }) });
    setBusy(false);
    if (!r.ok) {
      setError(`HTTP ${r.status}`);
      return;
    }
    setHistory([(await r.json()) as Answer, ...history]);
    setQuestion("");
  };

  return (
    <>
      <div className="panel">
        <form className="row" onSubmit={(e) => { e.preventDefault(); void ask(); }}>
          <input aria-label="question" className="grow" placeholder="e.g. How many datasets are about COVID-19?" value={question} onChange={(e) => setQuestion(e.target.value)} />
          <button type="submit" disabled={busy}>{busy ? "Thinking…" : "Ask"}</button>
        </form>
        <p className="muted">Answers come from generated, read-only SPARQL (shown below each answer). Change requests become pending curation suggestions.</p>
        {error && <p className="error">{error}</p>}
      </div>
      {history.map((a, i) => (
        <div key={i} className="panel">
          <div className="muted">{a.question}</div>
          <p style={{ whiteSpace: "pre-wrap" }}>{a.answer}</p>
          <div><span className="tag">{a.intent}</span>{a.attempts > 1 && <span className="tag">repaired ×{a.attempts - 1}</span>}</div>
          {a.sparql && <details><summary>Generated SPARQL</summary><pre>{a.sparql}</pre></details>}
          {a.citations.length > 0 && (
            <div>Citations: {a.citations.slice(0, 10).map((c) => <Link key={c} className="tag" href={entityHref(c)}>{shortIri(c)}</Link>)}</div>
          )}
        </div>
      ))}
    </>
  );
}
