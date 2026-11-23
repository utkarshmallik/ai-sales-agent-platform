import { useState } from "react";
import { createLead } from "../api.js";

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

// Small form that POSTs a new lead; the API replies 202 at once and the worker does the rest.
export default function LeadForm({ onCreated }) {
  const [form, setForm] = useState(EMPTY);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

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
      setForm(EMPTY);
      onCreated(created.id);
    } catch (err) {
      setError(err.message); // e.g. 422 validation message from FastAPI
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="panel">
      <h2>Add a lead</h2>
      <form onSubmit={handleSubmit} className="form">
        <label>Name<input name="name" value={form.name} onChange={handleChange} required /></label>
        <label>Email<input name="email" type="email" value={form.email} onChange={handleChange} required /></label>
        <label>Company<input name="company" value={form.company} onChange={handleChange} /></label>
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
        <label>Message
          <textarea name="message" rows="4" value={form.message} onChange={handleChange}
            placeholder="e.g. How much is the Pro plan per user?" />
        </label>
        {error && <div className="error">{error}</div>}
        <button type="submit" disabled={submitting}>{submitting ? "Sending…" : "Add lead"}</button>
      </form>
    </section>
  );
}
