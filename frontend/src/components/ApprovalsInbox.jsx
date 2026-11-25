import { useEffect, useState } from "react";
import { approveMessage, getApprovals, rejectMessage } from "../api.js";

// Human-in-the-loop inbox: drafts the risk policy held back. A human edits, approves or rejects.
// Notes on edits/rejections become "lessons" in the agent's next prompts (Phase 14).
export default function ApprovalsInbox({ pollMs, onChanged }) {
  const [items, setItems] = useState(null); // null = still loading
  const [error, setError] = useState("");

  async function load() {
    try {
      setItems(await getApprovals());
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }
  useEffect(() => {
    load();
    const timer = setInterval(load, pollMs);
    return () => clearInterval(timer);
  }, []);

  function handleDone() {
    load();
    onChanged();
  }

  if (items === null) return <section className="panel muted">Loading…</section>;
  return (
    <section className="panel">
      <h2>Approval inbox ({items.length})</h2>
      {error && <div className="error">{error}</div>}
      {items.length === 0 && <p className="muted">Nothing waiting. Risky drafts (hot leads, prices, corrected drafts) appear here.</p>}
      {/* key = message id: each card keeps its own edits even while the list re-polls. */}
      {items.map((item) => <ApprovalCard key={item.id} item={item} onDone={handleDone} />)}
    </section>
  );
}

function ApprovalCard({ item, onDone }) {
  // Start from the agent's draft; the human may change it.
  const [subject, setSubject] = useState(item.subject || "");
  const [body, setBody] = useState(item.body);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const edited = subject !== (item.subject || "") || body !== item.body;

  async function act(action) {
    setBusy(true);
    setError("");
    try {
      await action();
      onDone();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  function approve() {
    // Send only what changed, so the API marks the email as "edited" only for real edits.
    const changes = { note: note.trim() || null };
    if (subject !== (item.subject || "")) changes.subject = subject;
    if (body !== item.body) changes.body = body;
    return act(() => approveMessage(item.id, changes));
  }

  return (
    <div className="approval">
      <div className="approval-head">
        <b>{item.lead_name}</b>
        <span className="muted">{item.lead_email}</span>
        {item.score_label && <span className={`badge ${item.score_label}`}>{item.score_label}</span>}
        {item.intent && <span className="status">{item.intent}</span>}
      </div>
      <div className="small reasons">Held because: {item.risk_reasons?.join("; ") || "review_all mode"}</div>

      <label className="field">Subject
        <input value={subject} onChange={(e) => setSubject(e.target.value)} />
      </label>
      <label className="field">Body {edited && <span className="badge warn">edited</span>}
        <textarea rows={8} value={body} onChange={(e) => setBody(e.target.value)} />
      </label>
      <label className="field">Note for the agent (required to reject; teaches the agent)
        <input value={note} placeholder="e.g. too pushy, don't promise a discount"
               onChange={(e) => setNote(e.target.value)} />
      </label>

      {error && <div className="error">{error}</div>}
      <div className="button-row">
        <button className="good" disabled={busy || !body.trim()} onClick={approve}>
          {edited ? "Approve edited & send" : "Approve & send"}
        </button>
        <button className="danger" disabled={busy || note.trim().length < 3}
                onClick={() => act(() => rejectMessage(item.id, note.trim()))}>
          Reject
        </button>
      </div>
    </div>
  );
}
