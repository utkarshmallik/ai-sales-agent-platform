import { Empty, avatarColor, initials, pretty } from "./ui.jsx";

// The email thread with one lead, oldest first: their emails on the left, ours on the right.
// Our emails show whether they were sent, are waiting for a human, or were blocked/replaced.
const STATUS_TONE = { sent: "ok", pending_approval: "warn", rejected: "bad", superseded: "neutral" };

export default function ConversationThread({ messages, leadName }) {
  if (messages.length === 0) return <Empty icon="mail" title="No emails yet">The agent's first email will appear here.</Empty>;

  return (
    <div className="thread">
      {messages.map((m) => {
        const inbound = m.direction === "inbound";
        const faded = m.status === "rejected" || m.status === "superseded";
        return (
          <div key={m.id} className={`msg ${m.direction}${faded ? " faded" : ""}`}>
            {inbound
              ? <span className="mini-avatar" style={{ background: avatarColor(leadName) }}>{initials(leadName)}</span>
              : <span className="mini-avatar agent">AI</span>}
            <div className="bubble">
              <div className="bubble-meta">
                <b>{inbound ? leadName : "LeadFlow agent"}</b>
                <span>{new Date(m.created_at).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
                {!inbound && <span className={`badge ${STATUS_TONE[m.status] || "neutral"}`}>{pretty(m.status)}</span>}
                {m.edited && <span className="badge violet plain">edited by a human</span>}
              </div>
              {m.subject && <div className="bubble-subject">{m.subject}</div>}
              <div className="bubble-body">{m.body}</div>
              {m.risk_reasons?.length > 0 && <div className="bubble-note">Needed approval: {m.risk_reasons.join("; ")}</div>}
              {m.review_note && <div className="bubble-note">Reviewer note: {m.review_note}</div>}
            </div>
          </div>
        );
      })}
    </div>
  );
}
