// Table of leads (already sorted by score by the API) with label/intent filters; click a row to select it.
const LABELS = ["hot", "warm", "cold"];
const INTENTS = ["pricing", "demo_request", "support", "later", "not_interested", "spam", "unknown"];

export default function LeadsTable({ leads, filters, onFiltersChange, selectedId, onSelect }) {
  // Update one filter while keeping the other: {...filters, label: "hot"}.
  const setFilter = (name, value) => onFiltersChange({ ...filters, [name]: value });

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Leads</h2>
        <div className="filters">
          <select value={filters.label} onChange={(e) => setFilter("label", e.target.value)}>
            <option value="">All labels</option>
            {LABELS.map((l) => <option key={l} value={l}>{l}</option>)}
          </select>
          <select value={filters.intent} onChange={(e) => setFilter("intent", e.target.value)}>
            <option value="">All intents</option>
            {INTENTS.map((i) => <option key={i} value={i}>{i}</option>)}
          </select>
        </div>
      </div>

      {leads.length === 0 ? (
        <p className="muted">No leads match.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th><th>Company</th><th>Score</th><th>Intent</th><th>Stage</th><th>Job</th>
            </tr>
          </thead>
          <tbody>
            {leads.map((lead) => (
              <tr
                key={lead.id}
                className={lead.id === selectedId ? "selected" : ""}
                onClick={() => onSelect(lead.id)}
              >
                <td>{lead.name}</td>
                <td className="muted">{lead.company || "–"}</td>
                <td><ScoreBadge result={lead.result} /></td>
                <td>{lead.result?.intent ?? "–"}</td>
                <td><StageBadge lead={lead} /></td>
                <td><span className={`status status-${lead.status}`}>{lead.status}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

// Sales funnel stage. A recorded real outcome (won/lost) is shown instead once the deal is closed.
export function StageBadge({ lead }) {
  if (lead.converted === true) return <span className="stage stage-won">won</span>;
  if (lead.converted === false) return <span className="stage stage-lost">lost</span>;
  return <span className={`stage stage-${lead.stage}`}>{lead.stage.replace("_", " ")}</span>;
}

// Coloured pill: score + hot/warm/cold. `?.` = "if result exists" (it's null until processed).
function ScoreBadge({ result }) {
  if (!result) return <span className="muted">–</span>;
  return <span className={`badge ${result.score_label}`}>{result.score.toFixed(0)} {result.score_label}</span>;
}
