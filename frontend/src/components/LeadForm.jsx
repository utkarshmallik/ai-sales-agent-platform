import { useEffect, useState } from "react";
import { createLead } from "../api.js";
import Icon from "./Icon.jsx";
import { ErrorBox } from "./ui.jsx";

// Same values the ML model was trained on (must match backend/app/schemas.py).
const SOURCES = ["Google", "Direct Traffic", "Olark Chat", "Organic Search", "Reference",
  "Welingak Website", "Referral Sites", "Facebook", "bing", "Click2call", "Live Chat", "Social Media"];
const ACTIVITIES = ["Email Opened", "SMS Sent", "Olark Chat Conversation", "Page Visited on Website",
  "Converted to Lead", "Email Bounced", "Email Link Clicked", "Form Submitted on Website",
  "Unreachable", "Unsubscribed", "Had a Phone Conversation"];

const EMPTY = {
  name: "", email: "", company: "", source: "Google", last_activity: "Email Opened",
  total_visits: 3, time_on_site: 600, pages_per_visit: 2, message: "",
};

// Pop-up form that POSTs a new lead; the API replies 202 at once and the worker does the rest.
export default function LeadForm({ onCreated, onCancel }) {
  const [form, setForm] = useState(EMPTY);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  // Close the pop-up with the Escape key. The cleanup removes the listener when it closes.
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // One change handler for every input: uses the input's `name` to know which field to update.
  function handleChange(e) {
    const { name, value, type } = e.target;
    setForm({ ...form, [name]: type === "number" ? Number(value) : value });
  }

  async function handleSubmit(e) {
    e.preventDefault(); // stop the browser's default full-page form submit
    setSubmitting(true);
    setError("");
    try {
      const created = await createLead({ ...form, company: form.company || null });
      onCreated(created.id);
    } catch (err) {
      setError(err.message); // e.g. 422 validation message from FastAPI
      setSubmitting(false);
    }
  }

  return (
    // Clicking the dark background closes the pop-up; clicks inside the box don't (stopPropagation).
    <div className="overlay" onClick={onCancel}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="new-lead-title" onClick={(e) => e.stopPropagation()}>
        <div className="panel-header">
          <div>
            <h2 id="new-lead-title" style={{ fontSize: 18 }}>New lead</h2>
            <div className="panel-sub">The ML model scores it and the agent writes the first email.</div>
          </div>
          <button className="icon-btn" onClick={onCancel} aria-label="Close"><Icon name="close" /></button>
        </div>

        <form onSubmit={handleSubmit} className="form">
          <div className="row">
            <label>Name<input name="name" value={form.name} onChange={handleChange} required autoFocus /></label>
            <label>Company<input name="company" value={form.company} onChange={handleChange} /></label>
          </div>
          <label>Email<input name="email" type="email" value={form.email} onChange={handleChange} required /></label>
          <div className="row">
            <label>Source
              <select name="source" value={form.source} onChange={handleChange}>
                {SOURCES.map((s) => <option key={s}>{s}</option>)}
              </select>
            </label>
            <label>Last activity
              <select name="last_activity" value={form.last_activity} onChange={handleChange}>
                {ACTIVITIES.map((a) => <option key={a}>{a}</option>)}
              </select>
            </label>
          </div>
          <div className="row">
            <label>Visits<input name="total_visits" type="number" min="0" value={form.total_visits} onChange={handleChange} /></label>
            <label>Seconds on site<input name="time_on_site" type="number" min="0" value={form.time_on_site} onChange={handleChange} /></label>
            <label>Pages / visit<input name="pages_per_visit" type="number" min="0" step="0.5" value={form.pages_per_visit} onChange={handleChange} /></label>
          </div>
          <label>Message from the lead
            <textarea name="message" rows="4" value={form.message} onChange={handleChange}
              placeholder="e.g. How much is the Pro plan per user?" />
          </label>
          {error && <ErrorBox>{error}</ErrorBox>}
          <div className="button-row" style={{ justifyContent: "flex-end" }}>
            <button type="button" className="ghost" onClick={onCancel}>Cancel</button>
            <button type="submit" disabled={submitting}>
              {submitting ? <><span className="spinner" /> Adding…</> : <><Icon name="plus" size={16} /> Add lead</>}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
