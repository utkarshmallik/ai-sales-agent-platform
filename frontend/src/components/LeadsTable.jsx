import { useState } from "react";
import Icon from "./Icon.jsx";
import { Avatar, Empty, JobBadge, ScoreBar, StageBadge, pretty, timeAgo } from "./ui.jsx";

// Table of leads (already sorted by score by the API).
// Label/intent filters are sent to the API; the search box filters in the browser.
const LABELS = ["", "hot", "warm", "cold"];
const INTENTS = ["pricing", "demo_request", "support", "later", "not_interested", "spam", "unknown"];

export default function LeadsTable({ leads, filters, onFiltersChange, selectedId, onSelect }) {
  const [search, setSearch] = useState("");
  // Update one filter while keeping the other: {...filters, label: "hot"}.
  const setFilter = (name, value) => onFiltersChange({ ...filters, [name]: value });

  const query = search.trim().toLowerCase();
  const shown = query
    ? leads.filter((l) => `${l.name} ${l.company || ""} ${l.email}`.toLowerCase().includes(query))
    : leads;

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2>All leads</h2>
          <div className="panel-sub">{shown.length} shown · sorted by ML score</div>
        </div>
        <div className="toolbar">
          <div className="search">
            <Icon name="search" size={16} />
            <input placeholder="Search name, company, email" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          {/* segmented control instead of a dropdown: one click to filter */}
          <div className="chips">
            {LABELS.map((l) => (
              <button key={l || "all"} className={filters.label === l ? "chip active" : "chip"} onClick={() => setFilter("label", l)}>
                {l || "All"}
              </button>
            ))}
          </div>
          <select value={filters.intent} onChange={(e) => setFilter("intent", e.target.value)}>
            <option value="">All intents</option>
            {INTENTS.map((i) => <option key={i} value={i}>{pretty(i)}</option>)}
          </select>
        </div>
      </div>

      {shown.length === 0 ? (
        <Empty icon="search" title="No leads match">Try another filter, or add a lead with “New lead”.</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Lead</th><th>Score</th><th>Intent</th><th>Stage</th><th>Job</th><th>Added</th></tr>
            </thead>
            <tbody>
              {shown.map((lead) => (
                <tr
                  key={lead.id}
                  className={lead.id === selectedId ? "clickable selected" : "clickable"}
                  onClick={() => onSelect(lead.id)}
                >
                  <td>
                    <div className="person">
                      <Avatar name={lead.name} />
                      <div>
                        <div className="person-name">{lead.name}</div>
                        <div className="person-sub">{lead.company || lead.email}</div>
                      </div>
                    </div>
                  </td>
                  <td><ScoreBar result={lead.result} /></td>
                  <td className="muted">{pretty(lead.result?.intent)}</td>
                  <td><StageBadge lead={lead} /></td>
                  <td><JobBadge status={lead.status} /></td>
                  <td className="muted small">{lead.created_at ? timeAgo(lead.created_at) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
