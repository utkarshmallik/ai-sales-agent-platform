import { useEffect, useState } from "react";
import { getAgentRuns, getMessages, recordOutcome, retryLead, sendReply } from "../api.js";
import Icon from "./Icon.jsx";
import ConversationThread from "./ConversationThread.jsx";
import AgentTrace from "./AgentTrace.jsx";
import { Avatar, ErrorBox, JobBadge, LABEL_COLOR, StageBadge, pretty } from "./ui.jsx";

// Side panel for one lead: profile, ML score + intent, then two sub-tabs:
// the email thread (with a box to simulate the lead replying) and the agent's decision trace.
export default function LeadDetail({ lead, onClose, onChanged }) {
  const [messages, setMessages] = useState([]);
  const [runs, setRuns] = useState([]);
  const [view, setView] = useState("conversation");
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
    <section className="panel detail">
      <div className="detail-head">
        <Avatar name={lead.name} large />
        <div className="grow">
          <h2>{lead.name}</h2>
          <div className="detail-meta">{lead.company || "No company"} · {lead.email}</div>
          <div style={{ display: "flex", gap: 6, marginTop: 8, flexWrap: "wrap" }}>
            <StageBadge lead={lead} />
            <JobBadge status={lead.status} />
            {lead.source && <span className="tag">{lead.source}</span>}
          </div>
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="close" /></button>
      </div>

      <div className="facts">
        <div className="fact">
          <span className="fact-label">ML score</span>
          {result ? <ScoreRing score={result.score} label={result.score_label} /> : <span className="fact-value">–</span>}
        </div>
        <div className="fact">
          <span className="fact-label">Intent</span>
          <span className="fact-value" style={{ textTransform: "capitalize" }}>{pretty(result?.intent)}</span>
          {result && <span className="small muted">{Math.round(result.intent_confidence * 100)}% confident</span>}
        </div>
        <div className="fact">
          <span className="fact-label">Outcome</span>
          {/* Recorded by the sales team; used as the training label when the model is retrained. */}
          <div className="button-row">
            <button className="small-btn good" disabled={busy || lead.converted === true}
                    onClick={() => act(() => recordOutcome(lead.id, true))}>Won</button>
            <button className="small-btn danger" disabled={busy || lead.converted === false}
                    onClick={() => act(() => recordOutcome(lead.id, false))}>Lost</button>
          </div>
        </div>
      </div>

      <div className="activity">
        <div><b className="num">{lead.total_visits}</b>visits</div>
        <div><b className="num">{Math.round(lead.time_on_site / 60)} min</b>on site</div>
        <div><b className="num">{lead.pages_per_visit}</b>pages / visit</div>
      </div>

      {working && <div className="working"><span className="spinner" /> The agent is working on this lead… (updates every 3 s)</div>}
      {lead.status === "failed" && (
        <div className="error" style={{ marginTop: 14, flexDirection: "column" }}>
          <span><b>The job failed:</b> {lead.error}</span>
          <button className="small-btn danger" disabled={busy} onClick={() => act(() => retryLead(lead.id))}>
            <Icon name="refresh" size={14} /> Retry
          </button>
        </div>
      )}
      {error && <div style={{ marginTop: 14 }}><ErrorBox>{error}</ErrorBox></div>}

      <div className="subtabs">
        <button className={view === "conversation" ? "subtab active" : "subtab"} onClick={() => setView("conversation")}>
          Conversation ({messages.length})
        </button>
        <button className={view === "trace" ? "subtab active" : "subtab"} onClick={() => setView("trace")}>
          Agent trace ({runs.length})
        </button>
      </div>

      {view === "conversation" ? (
        <>
          <ConversationThread messages={messages} leadName={lead.name} />
          {/* Simulate the lead answering our email: the agent wakes up and replies. */}
          <div className="reply-box">
            <textarea
              rows={2}
              placeholder={`Reply as ${lead.name.split(" ")[0]}, e.g. "Tuesday 11:00 works for me"`}
              value={reply}
              onChange={(e) => setReply(e.target.value)}
            />
            <button
              disabled={busy || working || !reply.trim()}
              onClick={() => act(async () => { await sendReply(lead.id, reply.trim()); setReply(""); })}
            >
              <Icon name="send" size={15} /> Send
            </button>
          </div>
          <p className="small muted" style={{ margin: "6px 0 0" }}>This pretends the lead emailed back, so you can watch the agent answer.</p>
        </>
      ) : (
        <AgentTrace runs={runs} />
      )}
    </section>
  );
}

// Circular score: a conic-gradient filled up to the score, with the number in the middle.
function ScoreRing({ score, label }) {
  const color = LABEL_COLOR[label];
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
      <div className="ring" style={{ background: `conic-gradient(${color} ${score}%, var(--border) 0)` }}>
        <span className="num">{score.toFixed(0)}</span>
      </div>
      <span className={`badge ${label}`}>{label}</span>
    </div>
  );
}
