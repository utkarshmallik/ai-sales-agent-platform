import { useEffect, useState } from "react";
import { getMeetings, getScheduledActions, makeDueNow } from "../api.js";
import Icon from "./Icon.jsx";
import { Avatar, Empty, ErrorBox } from "./ui.jsx";

// Demos the agent booked, and the follow-ups it planned (with why the scheduler skipped some).
const ACTION_TONE = { pending: "info", queued: "warn", done: "ok", skipped: "neutral", cancelled: "neutral", failed: "bad" };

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
      {error && <ErrorBox>{error}</ErrorBox>}
      <div className="grid-3">
        <section className="panel">
          <div className="panel-header">
            <div>
              <h2>Follow-ups</h2>
              <div className="panel-sub">
                The scheduler checks every 30 s. Before writing, it re-checks plain rules: did the lead reply,
                unsubscribe, or get 3 emails already? “Due now” skips the wait for a demo.
              </div>
            </div>
          </div>
          {actions.length === 0 ? <Empty icon="clock" title="No follow-ups planned" /> : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Lead</th><th>Due</th><th>Status</th><th>Plan / reason</th><th></th></tr></thead>
                <tbody>
                  {actions.map((a) => (
                    <tr key={a.id}>
                      <td><div className="person"><Avatar name={a.lead_name} /><span className="person-name">{a.lead_name}</span></div></td>
                      <td className="muted small">{when(a.due_at)}</td>
                      <td><span className={`badge status-pill ${ACTION_TONE[a.status] || "neutral"}`}>{a.status}</span></td>
                      <td className="wrap small">{a.skip_reason || a.note || "–"}</td>
                      <td>{a.status === "pending" && <button className="small-btn ghost" onClick={() => dueNow(a.id)}>Due now</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-header">
            <div><h2>Upcoming demos</h2><div className="panel-sub">{meetings.length} booked by the agent</div></div>
          </div>
          {meetings.length === 0 ? <Empty icon="calendar" title="No demos booked yet">When a lead picks a slot, the agent books it here.</Empty> : (
            <div className="meeting-list">
              {meetings.map((m) => {
                const d = new Date(m.starts_at);
                return (
                  <div key={m.id} className="meeting">
                    <div className="date-tile">
                      <div className="m">{d.toLocaleString([], { month: "short" })}</div>
                      <div className="d">{d.getDate()}</div>
                    </div>
                    <div>
                      <div className="person-name">{m.lead_name || "–"}</div>
                      <div className="person-sub">
                        <Icon name="clock" size={12} /> {d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · {m.duration_min} min
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
