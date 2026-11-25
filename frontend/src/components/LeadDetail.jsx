import { useEffect, useState } from "react";
import { getAgentRuns, getMessages, recordOutcome, retryLead, sendReply } from "../api.js";
import { StageBadge } from "./LeadsTable.jsx";
import ConversationThread from "./ConversationThread.jsx";
import AgentTrace from "./AgentTrace.jsx";

// Side panel for one lead: profile, ML + intent, the email thread, the agent's decision trace,
// a box to simulate the lead replying, and won/lost buttons (the learning loop's best label).
export default function LeadDetail({ lead, onClose, onChanged }) {
  const [messages, setMessages] = useState([]);
  const [runs, setRuns] = useState([]);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const result = lead.result;

  // Thread and trace only change when the agent finishes something, i.e. when the lead's job
  // status or stage changes. Re-fetching them on every 3-second poll would be wasted work.
  const version = `${lead.id}|${lead.status}|${lead.stage}`;
  async function loadDetails() {
    try {
      const [m, r] = await Promise.all([getMessages(lead.id), getAgentRuns(lead.id)]);
      setMessages(m);
      setRuns(r);
    } catch (e) {
      setError(e.message);
    }
  }
  useEffect(() => {
    setError("");
    loadDetails();
  }, [version]);

  // Shared wrapper for the buttons: disable while waiting, show errors (e.g. 409 "agent busy").
  async function act(action) {
    setBusy(true);
    setError("");
    try {
      await action();
      onChanged();       // refresh the table and stats
      await loadDetails();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const working = lead.status === "new" || lead.status === "processing";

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

      <div className="facts">
        <div><span className="muted">Score</span>
          {result ? <span className={`badge ${result.score_label}`}>{result.score.toFixed(1)} {result.score_label}</span> : "–"}
        </div>
        <div><span className="muted">Intent</span>
          {result ? `${result.intent} (${Math.round(result.intent_confidence * 100)}%)` : "–"}
        </div>
        <div><span className="muted">Stage</span><StageBadge lead={lead} /></div>
      </div>

      <p>Job: <span className={`status status-${lead.status}`}>{lead.status}</span>
        {working && <span className="muted"> · the agent is working… (updates every 3 s)</span>}
      </p>

      {lead.status === "failed" && (
        <div className="error">
          {lead.error}
          <div><button disabled={busy} onClick={() => act(() => retryLead(lead.id))}>Retry</button></div>
        </div>
      )}
      {error && <div className="error">{error}</div>}

      <h3>Conversation</h3>
      <ConversationThread messages={messages} />

      {/* Simulate the lead answering our email: the agent wakes up and replies. */}
      <div className="reply-box">
        <textarea
          rows={2}
          placeholder={`Write a reply as ${lead.name.split(" ")[0]}, e.g. "Tuesday 11:00 works for me"`}
          value={reply}
          onChange={(e) => setReply(e.target.value)}
        />
        <button
          disabled={busy || working || !reply.trim()}
          onClick={() => act(async () => { await sendReply(lead.id, reply.trim()); setReply(""); })}
        >
          Send as lead
        </button>
      </div>

      <h3>Deal outcome</h3>
      <p className="muted small">Recorded by the sales team. Used as the training label when the model is retrained.</p>
      <div className="button-row">
        <button className="good" disabled={busy || lead.converted === true}
                onClick={() => act(() => recordOutcome(lead.id, true))}>Won</button>
        <button className="danger" disabled={busy || lead.converted === false}
                onClick={() => act(() => recordOutcome(lead.id, false))}>Lost</button>
      </div>

      <h3>Agent decision trace</h3>
      <AgentTrace runs={runs} />
    </section>
  );
}
