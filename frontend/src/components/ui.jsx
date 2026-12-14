// Small building blocks shared by several pages, so each page stays short.
import Icon from "./Icon.jsx";

// Colours for hot/warm/cold, read from the CSS variables (so they follow the theme).
export const LABEL_COLOR = { hot: "var(--hot)", warm: "var(--warm)", cold: "var(--cold)" };

// "Meera Nair" -> "MN". Used for avatars.
export function initials(name = "") {
  return name.split(" ").filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";
}

// Each person always gets the same avatar colour: a simple hash of their name picks one.
const AVATAR_COLORS = ["#6366f1", "#0ea5e9", "#14b8a6", "#f97316", "#ec4899", "#8b5cf6", "#22c55e", "#eab308"];
export function avatarColor(name = "") {
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) % 1000;
  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}

export function Avatar({ name, large = false }) {
  return (
    <span className={large ? "avatar lg" : "avatar"} style={{ background: avatarColor(name) }}>
      {initials(name)}
    </span>
  );
}

// "demo_request" -> "demo request"
export const pretty = (text) => (text ? text.replaceAll("_", " ") : "–");

// "3 min ago", "2 h ago", "4 d ago": easier to scan than a full date.
export function timeAgo(iso) {
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

// Score number with a thin bar under it, coloured by hot/warm/cold.
export function ScoreBar({ result }) {
  if (!result) return <span className="muted">–</span>;
  return (
    <div className="score">
      <b className="num">{result.score.toFixed(0)}</b>
      <div className="score-bar">
        <div style={{ width: `${result.score}%`, background: LABEL_COLOR[result.score_label] }} />
      </div>
      <span className={`badge ${result.score_label}`}>{result.score_label}</span>
    </div>
  );
}

// Sales funnel stage. A recorded real outcome (won/lost) is shown instead once the deal is closed.
const STAGE_TONE = {
  new: "neutral", contacted: "info", engaged: "violet", meeting_booked: "ok",
  escalated: "warn", disqualified: "bad",
};
export function StageBadge({ lead }) {
  if (lead.converted === true) return <span className="badge ok">won</span>;
  if (lead.converted === false) return <span className="badge bad">lost</span>;
  return <span className={`badge ${STAGE_TONE[lead.stage] || "neutral"}`}>{pretty(lead.stage)}</span>;
}

// Background job status (new / processing / done / failed).
const JOB_TONE = { new: "neutral", processing: "warn", done: "ok", failed: "bad" };
export function JobBadge({ status }) {
  return <span className={`badge ${JOB_TONE[status] || "neutral"}`}>{status}</span>;
}

// One KPI card: icon, label, big number, small note.
export function Kpi({ icon, tone, label, value, note }) {
  return (
    <div className="kpi">
      <div className={`kpi-icon tone-${tone}`}><Icon name={icon} size={20} /></div>
      <div>
        <div className="kpi-label">{label}</div>
        <div className="kpi-value">{value}</div>
        {note && <div className="kpi-note">{note}</div>}
      </div>
    </div>
  );
}

// Friendly "nothing here yet" box.
export function Empty({ icon = "inbox", title, children }) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon name={icon} size={24} /></div>
      <b>{title}</b>
      {children && <div className="small">{children}</div>}
    </div>
  );
}

export function ErrorBox({ children }) {
  return <div className="error"><Icon name="alert" size={16} /><div>{children}</div></div>;
}

// Grey shimmering blocks shown while data loads.
export function Skeleton({ height = 16, width = "100%" }) {
  return <div className="skeleton" style={{ height, width }} />;
}
