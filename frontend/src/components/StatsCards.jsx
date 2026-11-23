// Row of summary cards from GET /stats: totals, hot/warm/cold counts, LLM speed, grounding rate.
export default function StatsCards({ stats }) {
  if (!stats) return <div className="cards muted">Loading stats…</div>;

  const pending = (stats.by_status.new || 0) + (stats.by_status.processing || 0);
  const cards = [
    { label: "Total leads", value: stats.total_leads, note: pending ? `${pending} in queue` : "all processed" },
    { label: "Hot", value: stats.by_label.hot || 0, className: "hot" },
    { label: "Warm", value: stats.by_label.warm || 0, className: "warm" },
    { label: "Cold", value: stats.by_label.cold || 0, className: "cold" },
    {
      label: "Avg LLM time",
      value: stats.avg_llm_latency_ms != null ? `${(stats.avg_llm_latency_ms / 1000).toFixed(1)} s` : "–",
    },
    {
      label: "Grounded drafts",
      value: stats.grounded_rate != null ? `${Math.round(stats.grounded_rate * 100)}%` : "–",
      note: "every number found in docs",
    },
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
