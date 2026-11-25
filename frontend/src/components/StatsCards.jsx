// Row of summary cards from GET /stats: the sales funnel, the agent's work and its cost.
export default function StatsCards({ stats }) {
  if (!stats) return <div className="cards muted">Loading stats…</div>;

  const queued = (stats.by_status.new || 0) + (stats.by_status.processing || 0);
  const stage = (name) => stats.by_stage[name] || 0;
  const cards = [
    { label: "Total leads", value: stats.total_leads, note: queued ? `${queued} being processed` : "all processed" },
    { label: "Hot leads", value: stats.by_label.hot || 0, className: "hot",
      note: `${stats.by_label.warm || 0} warm · ${stats.by_label.cold || 0} cold` },
    { label: "In conversation", value: stage("contacted") + stage("engaged"),
      note: `${stage("engaged")} replied to us` },
    { label: "Demos booked", value: stats.meetings_booked, className: "good", note: "upcoming" },
    { label: "Awaiting approval", value: stats.approvals_pending, className: stats.approvals_pending ? "warm" : "",
      note: `${stats.emails_edited} approved after edits` },
    { label: "Follow-ups", value: stats.followups_pending, note: `${stats.followups_sent} sent · ${stats.followups_skipped} skipped` },
    { label: "Escalated / disqualified", value: `${stage("escalated")} / ${stage("disqualified")}` },
    { label: "Agent cost", value: stats.avg_agent_tokens != null ? `${stats.avg_agent_tokens}` : "–",
      note: stats.avg_agent_steps != null ? `tokens per run · ${stats.avg_agent_steps} tool calls` : "tokens per run" },
  ];

  return (
    <div className="cards">
      {cards.map((card) => (
        // `key` helps React track list items between re-renders.
        <div key={card.label} className={`card ${card.className || ""}`}>
          <div className="card-label">{card.label}</div>
          <div className="card-value">{card.value}</div>
          {card.note && <div className="card-note">{card.note}</div>}
        </div>
      ))}
    </div>
  );
}
