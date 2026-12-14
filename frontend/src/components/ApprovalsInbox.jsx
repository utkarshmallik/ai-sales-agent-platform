import { useEffect, useState } from "react";
import { approveMessage, getApprovals, rejectMessage } from "../api.js";
import Icon from "./Icon.jsx";
import { Avatar, Empty, ErrorBox, Skeleton, pretty } from "./ui.jsx";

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

  if (items === null) return <section className="panel"><Skeleton height={180} /></section>;
  return (
    <div className="stack">
      {error && <ErrorBox>{error}</ErrorBox>}
      {items.length === 0 ? (
        <section className="panel">
          <Empty icon="check" title="All caught up">
            Risky drafts (hot leads, prices, possible prompt injection, corrected drafts) wait here for a human.
          </Empty>
        </section>
      ) : (
        // key = message id: each card keeps its own edits even while the list re-polls.
        items.map((item) => <ApprovalCard key={item.id} item={item} onDone={handleDone} />)
      )}
    </div>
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
    <article className="approval">
      <div className="approval-head">
        <Avatar name={item.lead_name} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="person-name">{item.lead_name}</div>
          <div className="person-sub">{item.lead_email}</div>
        </div>
        {item.score_label && <span className={`badge ${item.score_label}`}>{item.score_label}</span>}
        {item.intent && <span className="tag">{pretty(item.intent)}</span>}
      </div>
      <div className="approval-reasons">
        <Icon name="alert" size={15} />
        <span><b>Held because:</b> {item.risk_reasons?.join("; ") || "review_all mode"}</span>
      </div>

      <div className="approval-body">
        <label className="field">Subject
          <input value={subject} onChange={(e) => setSubject(e.target.value)} />
        </label>
        <label className="field">
          <span>Email body {edited && <span className="badge violet plain" style={{ marginLeft: 6 }}>edited</span>}</span>
          <textarea rows={8} value={body} onChange={(e) => setBody(e.target.value)} />
        </label>
        <label className="field">Note for the agent (needed to reject; it becomes a lesson)
          <input value={note} placeholder="e.g. too pushy, don't promise a discount"
                 onChange={(e) => setNote(e.target.value)} />
        </label>
        {error && <ErrorBox>{error}</ErrorBox>}
      </div>

      <div className="approval-foot">
        <span className="small muted">Approving sends the email to the lead.</span>
        <div className="button-row">
          <button className="ghost" disabled={busy || note.trim().length < 3}
                  onClick={() => act(() => rejectMessage(item.id, note.trim()))}>
            <Icon name="ban" size={15} /> Reject
          </button>
          <button className="good" disabled={busy || !body.trim()} onClick={approve}>
            <Icon name="check" size={15} /> {edited ? "Approve edited & send" : "Approve & send"}
          </button>
        </div>
      </div>
    </article>
  );
}
