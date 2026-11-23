import { useEffect, useState } from "react";
import { getChunks, retryLead } from "../api.js";

// Side panel for one lead: its message, AI results, drafted email and the doc chunks it was built from.
export default function LeadDetail({ lead, onClose, onRetried }) {
  const [chunks, setChunks] = useState([]);
  const result = lead.result;
  // Turn the id list into a string so the effect below only re-runs when the ids really change
  // (a new array arrives every 3 s from polling, even when the contents are the same).
  const chunkKey = result?.retrieved_chunk_ids?.join(",") || "";

  useEffect(() => {
    if (!chunkKey) {
      setChunks([]);
      return;
    }
    getChunks(chunkKey.split(",")).then(setChunks).catch(() => setChunks([]));
  }, [chunkKey]);

  async function handleRetry() {
    await retryLead(lead.id);
    onRetried();
  }

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>{lead.name}</h2>
        <button className="link" onClick={onClose}>+ Add lead</button>
      </div>
      <p className="muted">
        {lead.company || "No company"} · {lead.email} · {lead.source || "unknown source"}
      </p>
      <p className="muted">
        {lead.total_visits} visits · {lead.time_on_site} s on site · {lead.pages_per_visit} pages/visit · {lead.last_activity || "–"}
      </p>
      <blockquote>{lead.message || <span className="muted">No message</span>}</blockquote>

      <p>Status: <span className={`status status-${lead.status}`}>{lead.status}</span></p>

      {lead.status === "failed" && (
        <div className="error">
          {lead.error}
          <div><button onClick={handleRetry}>Retry</button></div>
        </div>
      )}

      {(lead.status === "new" || lead.status === "processing") && (
        <p className="muted">Waiting for the background worker… (updates every 3 s)</p>
      )}

      {result && (
        <>
          <div className="facts">
            <div><span className="muted">Score</span><span className={`badge ${result.score_label}`}>{result.score.toFixed(1)} {result.score_label}</span></div>
            <div><span className="muted">Intent</span>{result.intent} ({Math.round(result.intent_confidence * 100)}%)</div>
            <div><span className="muted">LLM time</span>{(result.llm_latency_ms / 1000).toFixed(1)} s</div>
          </div>

          <h3>Drafted message</h3>
          {result.drafted_message ? (
            <>
              <p>
                {result.grounded
                  ? <span className="badge ok">✓ all numbers found in docs</span>
                  : <span className="badge bad">✗ unverified numbers</span>}
                {result.regenerated && <span className="badge warn">regenerated once</span>}
              </p>
              <pre className="draft">{result.drafted_message}</pre>
            </>
          ) : (
            <p className="muted">No draft: we don't reply to "{result.intent}" leads.</p>
          )}

          {chunks.length > 0 && (
            <>
              <h3>Doc chunks used (RAG context)</h3>
              {chunks.map((c) => (
                <details key={c.id} className="chunk">
                  <summary>#{c.id} · {c.doc_name}</summary>
                  <p>{c.chunk_text}</p>
                </details>
              ))}
            </>
          )}
        </>
      )}
    </section>
  );
}
