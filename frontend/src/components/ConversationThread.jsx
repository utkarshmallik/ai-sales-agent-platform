// The email thread with one lead, oldest first: their emails on the left, ours on the right.
// Our emails show whether they were sent, are waiting for a human, or were blocked/replaced.
export default function ConversationThread({ messages }) {
  if (messages.length === 0) return <p className="muted">No emails yet.</p>;

  return (
    <div className="thread">
      {messages.map((m) => (
        <div key={m.id} className={`bubble ${m.direction} msg-${m.status}`}>
          <div className="bubble-meta">
            <b>{m.direction === "inbound" ? "Lead" : "Agent"}</b>
            <span>{new Date(m.created_at).toLocaleString()}</span>
            {m.direction === "outbound" && <span className={`status msg-status-${m.status}`}>{m.status.replace("_", " ")}</span>}
            {m.edited && <span className="status">edited by a human</span>}
          </div>
          {m.subject && <div className="bubble-subject">{m.subject}</div>}
          <div className="bubble-body">{m.body}</div>
          {m.risk_reasons?.length > 0 && (
            <div className="small muted">Needed approval: {m.risk_reasons.join("; ")}</div>
          )}
          {m.review_note && <div className="small muted">Reviewer note: {m.review_note}</div>}
        </div>
      ))}
    </div>
  );
}
