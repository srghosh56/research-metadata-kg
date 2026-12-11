"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

type Quality = {
  latest_run: string | null;
  per_source: { source: string; avg_score: number; records: number }[];
  top_issues: { severity: string; message: string; count: number }[];
};
type Alert = { source: string; week: string; features: Record<string, number> };

export default function QualityPage() {
  const [quality, setQuality] = useState<Quality | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void api.GET("/quality").then(({ data, error: e }) => (e ? setError("Failed to load quality") : setQuality(data as Quality)));
    void api.GET("/anomalies").then(({ data }) => setAlerts(((data as { alerts?: Alert[] })?.alerts ?? []).slice(-20).reverse()));
  }, []);

  if (error) return <p className="error">{error}</p>;
  return (
    <div className="row">
      <div className="panel grow">
        <h2 style={{ marginTop: 0 }}>Quality by source</h2>
        <p className="muted">Latest run: {quality?.latest_run ?? "—"}</p>
        <table>
          <thead><tr><th>source</th><th>records</th><th>mean score</th><th></th></tr></thead>
          <tbody>
            {quality?.per_source.map((s) => (
              <tr key={s.source}>
                <td>{s.source}</td>
                <td>{s.records}</td>
                <td>{s.avg_score.toFixed(3)}</td>
                <td style={{ width: 160 }}>
                  <div style={{ background: "var(--line)", height: 8, borderRadius: 4 }}>
                    <div style={{ width: `${s.avg_score * 100}%`, background: "var(--accent)", height: 8, borderRadius: 4 }} />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <h3>Most frequent SHACL results</h3>
        <table>
          <tbody>
            {quality?.top_issues.map((i) => (
              <tr key={i.message}><td><span className="tag">{i.severity}</span></td><td>{i.message}</td><td>{i.count}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="panel" style={{ flex: "0 1 420px" }}>
        <h2 style={{ marginTop: 0 }}>Anomalies</h2>
        {alerts.length === 0 && <p className="muted">No flagged weeks (run `kg anomalies run`).</p>}
        <table>
          <tbody>
            {alerts.map((a) => (
              <tr key={`${a.source}-${a.week}`}>
                <td>{a.week}</td>
                <td>{a.source}</td>
                <td className="muted">volume {Math.round(a.features.volume)}, licence {(a.features.cov_licence * 100).toFixed(0)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
