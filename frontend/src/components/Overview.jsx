// Overview page: KPI cards and simple CSS charts built from GET /stats and the leads list.
// No chart library: every chart is a few <div>s whose width comes from the data.
import Icon from "./Icon.jsx";
import { Avatar, Empty, Kpi, LABEL_COLOR, ScoreBar, Skeleton, StageBadge, pretty } from "./ui.jsx";

// Fixed orders, so a colour or position never jumps around between refreshes.
const STAGES = ["contacted", "engaged", "meeting_booked", "escalated", "disqualified"];
const LABELS = ["hot", "warm", "cold"];
const OUTCOMES = [
  { id: "reply_drafted", label: "Reply drafted", color: "var(--ok)" },
  { id: "escalated", label: "Escalated to a human", color: "var(--warm)" },
  { id: "disqualified", label: "Disqualified", color: "var(--hot)" },
];

export default function Overview({ stats, leads, onOpenLead }) {
  if (!stats) {
    return (
      <div className="kpis">
        {[1, 2, 3, 4].map((i) => <div key={i} className="kpi"><Skeleton height={60} /></div>)}
      </div>
    );
  }

  const stage = (name) => stats.by_stage[name] || 0;
  const queued = (stats.by_status.new || 0) + (stats.by_status.processing || 0);
  const won = leads.filter((l) => l.converted === true).length;
  const topLeads = leads.filter((l) => l.result && l.converted == null).slice(0, 5); // API sorts by score

  return (
    <>
      <div className="kpis">
        <Kpi icon="leads" tone="accent" label="Total leads" value={stats.total_leads}
             note={queued ? `${queued} being processed` : "all processed"} />
        <Kpi icon="flame" tone="hot" label="Hot leads" value={stats.by_label.hot || 0}
             note={`${stats.by_label.warm || 0} warm · ${stats.by_label.cold || 0} cold`} />
        <Kpi icon="chat" tone="info" label="In conversation" value={stage("contacted") + stage("engaged")}
             note={`${stage("engaged")} replied to us`} />
        <Kpi icon="calendar" tone="ok" label="Demos booked" value={stage("meeting_booked")}
             note={`${stats.meetings_booked} upcoming · ${won} won`} />
        <Kpi icon="inbox" tone="warn" label="Awaiting approval" value={stats.approvals_pending}
             note={`${stats.emails_edited} approved after edits`} />
        <Kpi icon="cpu" tone="violet" label="Tokens per agent run"
             value={stats.avg_agent_tokens != null ? Math.round(stats.avg_agent_tokens).toLocaleString() : "–"}
             note={stats.avg_agent_steps != null ? `${stats.avg_agent_steps} tool calls on average` : "no runs yet"} />
      </div>

      <div className="stack">
        <div className="grid-2">
          <section className="panel">
            <div className="panel-header">
              <div><h2>Pipeline by stage</h2><div className="panel-sub">Where each lead is in the sales funnel</div></div>
            </div>
            <BarList items={STAGES.map((s) => ({ label: pretty(s), value: stage(s) }))} />
          </section>

          <section className="panel">
            <div className="panel-header">
              <div><h2>Lead quality</h2><div className="panel-sub">ML score: hot is 70+, warm is 40–70</div></div>
            </div>
            <Stacked items={LABELS.map((l) => ({ label: l, value: stats.by_label[l] || 0, color: LABEL_COLOR[l] }))} />
            <h3>What leads are asking for</h3>
            <BarList items={Object.entries(stats.by_intent)
              .sort((a, b) => b[1] - a[1])
              .map(([intent, value]) => ({ label: pretty(intent), value }))} />
          </section>
        </div>

        <div className="grid-3">
          <section className="panel">
            <div className="panel-header">
              <div><h2>Hottest open leads</h2><div className="panel-sub">Click one to see the conversation and the agent's steps</div></div>
            </div>
            {topLeads.length === 0 ? <Empty icon="leads" title="No scored leads yet" /> : (
              <div className="table-wrap">
                <table>
                  <tbody>
                    {topLeads.map((lead) => (
                      <tr key={lead.id} className="clickable" onClick={() => onOpenLead(lead.id)}>
                        <td>
                          <div className="person">
                            <Avatar name={lead.name} />
                            <div><div className="person-name">{lead.name}</div><div className="person-sub">{lead.company || "–"}</div></div>
                          </div>
                        </td>
                        <td><ScoreBar result={lead.result} /></td>
                        <td className="muted">{pretty(lead.result.intent)}</td>
                        <td><StageBadge lead={lead} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="panel">
            <div className="panel-header">
              <div><h2>Agent decisions</h2><div className="panel-sub">Outcome of each agent run</div></div>
            </div>
            <Donut items={OUTCOMES.map((o) => ({ ...o, value: stats.agent_outcomes[o.id] || 0 }))} />
            <h3>Agent health</h3>
            <div className="run-stats" style={{ flexDirection: "column", gap: 8, fontSize: 13 }}>
              <span><Icon name="clock" size={14} /> {stats.avg_llm_latency_ms ? `${(stats.avg_llm_latency_ms / 1000).toFixed(1)} s` : "–"} average LLM time</span>
              <span><Icon name="shield" size={14} /> {stats.grounded_rate != null ? `${Math.round(stats.grounded_rate * 100)}%` : "–"} of drafts grounded in sources</span>
              <span><Icon name="send" size={14} /> {stats.followups_sent} follow-ups sent · {stats.followups_skipped} skipped</span>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}

// Horizontal bars. Every bar has its label and number written next to it.
function BarList({ items }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  if (items.length === 0) return <p className="muted small">No data yet.</p>;
  return (
    <div className="bars">
      {items.map((item) => (
        <div key={item.label} className="bar-row" title={`${item.label}: ${item.value}`}>
          <span style={{ textTransform: "capitalize" }}>{item.label}</span>
          <div className="bar-track"><div className="bar-fill" style={{ width: `${(item.value / max) * 100}%` }} /></div>
          <span className="bar-value">{item.value}</span>
        </div>
      ))}
    </div>
  );
}

// One bar split into parts (e.g. hot / warm / cold), plus a legend with counts and percentages.
function Stacked({ items }) {
  const total = items.reduce((sum, i) => sum + i.value, 0) || 1;
  return (
    <>
      <div className="stacked">
        {items.map((i) => i.value > 0 && (
          <div key={i.label} style={{ flexGrow: i.value, background: i.color }} title={`${i.label}: ${i.value}`} />
        ))}
      </div>
      <div className="legend">
        {items.map((i) => (
          <span key={i.label} className="legend-item">
            <span className="swatch" style={{ background: i.color }} />
            <span style={{ textTransform: "capitalize" }}>{i.label}</span>
            <b className="num">{i.value}</b>
            <span className="muted">({Math.round((i.value / total) * 100)}%)</span>
          </span>
        ))}
      </div>
    </>
  );
}

// Donut chart with CSS conic-gradient: each slice is "colour from A% to B%".
function Donut({ items }) {
  const total = items.reduce((sum, i) => sum + i.value, 0);
  let start = 0;
  const slices = items.map((i) => {
    const end = start + (total ? (i.value / total) * 100 : 0);
    const slice = `${i.color} ${start}% ${end}%`;
    start = end;
    return slice;
  });
  const background = total ? `conic-gradient(${slices.join(", ")})` : "var(--surface-2)";
  return (
    <div className="donut-wrap">
      <div className="donut" style={{ background }} title={items.map((i) => `${i.label}: ${i.value}`).join("\n")}>
        <div className="donut-hole"><div><b>{total}</b><span className="small muted">runs</span></div></div>
      </div>
      <div className="legend" style={{ flexDirection: "column", marginTop: 0 }}>
        {items.map((i) => (
          <span key={i.id} className="legend-item">
            <span className="swatch" style={{ background: i.color }} />
            {i.label} <b className="num">{i.value}</b>
          </span>
        ))}
      </div>
    </div>
  );
}
