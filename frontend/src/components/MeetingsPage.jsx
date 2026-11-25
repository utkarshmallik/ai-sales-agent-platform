import { useEffect, useState } from "react";
import { getMeetings, getScheduledActions, makeDueNow } from "../api.js";

// Demos the agent booked, and the follow-ups it planned (with why the scheduler skipped some).
export default function MeetingsPage({ pollMs }) {
  const [meetings, setMeetings] = useState([]);
  const [actions, setActions] = useState([]);
  const [error, setError] = useState("");

  async function load() {
    try {
      const [m, a] = await Promise.all([getMeetings(), getScheduledActions()]);
      setMeetings(m);
      setActions(a.slice().reverse()); // the API sorts by due date; newest plans first reads better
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

  async function dueNow(id) {
    try {
      await makeDueNow(id);
      load();
    } catch (e) {
      setError(e.message);
    }
  }

  const when = (iso) => new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

  return (
    <div className="stack">
      {error && <div className="error">{error}</div>}
      <section className="panel">
        <h2>Upcoming demos ({meetings.length})</h2>
        {meetings.length === 0 ? <p className="muted">No demos booked yet.</p> : (
          <table>
            <thead><tr><th>When</th><th>Lead</th><th>Length</th></tr></thead>
            <tbody>
              {meetings.map((m) => (
                <tr key={m.id}><td>{when(m.starts_at)}</td><td>{m.lead_name || "–"}</td><td>{m.duration_min} min</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2>Follow-ups</h2>
        <p className="muted small">
          The scheduler checks every 30 s. Due follow-ups are re-checked against plain rules (did the lead reply? unsubscribe?
          3 sent already?) before the agent writes anything. “Due now” skips the wait for a demo.
        </p>
        {actions.length === 0 ? <p className="muted">No follow-ups planned.</p> : (
          <table>
            <thead><tr><th>Due</th><th>Lead</th><th>Status</th><th>Plan / reason</th><th></th></tr></thead>
            <tbody>
              {actions.map((a) => (
                <tr key={a.id}>
                  <td>{when(a.due_at)}</td>
                  <td>{a.lead_name}</td>
                  <td><span className={`status action-${a.status}`}>{a.status}</span></td>
                  <td className="wrap">{a.skip_reason || a.note || "–"}</td>
                  <td>{a.status === "pending" && <button className="small-btn" onClick={() => dueNow(a.id)}>Due now</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
