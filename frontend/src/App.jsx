import { useEffect, useState } from "react";
import { getLeads, getStats } from "./api.js";
import Icon from "./components/Icon.jsx";
import { ErrorBox } from "./components/ui.jsx";
import Overview from "./components/Overview.jsx";
import LeadForm from "./components/LeadForm.jsx";
import LeadsTable from "./components/LeadsTable.jsx";
import LeadDetail from "./components/LeadDetail.jsx";
import ApprovalsInbox from "./components/ApprovalsInbox.jsx";
import MeetingsPage from "./components/MeetingsPage.jsx";
import LearningPage from "./components/LearningPage.jsx";

const POLL_MS = 3000; // re-fetch every 3 seconds so background agent work shows up

// Pages are just a piece of state: no router library needed for five pages.
const PAGES = [
  { id: "overview", label: "Overview", icon: "overview", subtitle: "How the pipeline and the agent are doing right now." },
  { id: "leads", label: "Leads", icon: "leads", subtitle: "Every lead, scored by the ML model and worked by the agent." },
  { id: "approvals", label: "Approvals", icon: "inbox", subtitle: "Drafts the risk policy held back for a human." },
  { id: "meetings", label: "Meetings & follow-ups", icon: "calendar", subtitle: "Demos the agent booked and follow-ups it planned." },
  { id: "learning", label: "Learning & evals", icon: "sparkles", subtitle: "What the platform learns, and how well it performs." },
];

// The top-level component: owns the shared state, polls the API and switches pages.
export default function App() {
  const [page, setPage] = useState("overview");
  const [leads, setLeads] = useState([]);
  const [stats, setStats] = useState(null);
  const [filters, setFilters] = useState({ label: "", intent: "" });
  const [selectedId, setSelectedId] = useState(null);
  const [showForm, setShowForm] = useState(false);
  const [error, setError] = useState("");
  // Remember the theme between visits (localStorage is built into the browser).
  const [theme, setTheme] = useState(() => localStorage.getItem("theme") || "light");

  async function refresh() {
    try {
      // Fetch both at the same time instead of one after the other.
      const [leadsData, statsData] = await Promise.all([getLeads(filters), getStats()]);
      setLeads(leadsData);
      setStats(statsData);
      setError("");
    } catch (e) {
      setError(`Cannot reach the API: ${e.message}`);
    }
  }

  // Runs after the first render and again whenever `filters` changes.
  useEffect(() => {
    refresh(); // load immediately, don't wait 3 s
    const timer = setInterval(refresh, POLL_MS);
    // Cleanup: stop the old timer before starting a new one (or when the page closes).
    return () => clearInterval(timer);
  }, [filters]);

  // The CSS picks colours from the data-theme attribute on <html>.
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);

  // The selected lead comes from the polled list, so its status/stage update live too.
  const selectedLead = leads.find((lead) => lead.id === selectedId);
  const current = PAGES.find((p) => p.id === page);

  function openLead(id) {
    setPage("leads");
    setSelectedId(id);
  }

  function handleCreated(newId) {
    setShowForm(false);
    openLead(newId); // open the new lead so you can watch the agent work
    refresh();
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <div className="logo"><Icon name="bot" size={20} /></div>
          <div>
            <div className="brand-name">LeadFlow</div>
            <div className="brand-sub">AI Sales Agent</div>
          </div>
        </div>

        <nav>
          {PAGES.map((p) => (
            <button key={p.id} className={page === p.id ? "nav-item active" : "nav-item"} onClick={() => setPage(p.id)}>
              <Icon name={p.icon} />
              {p.label}
              {/* red counter: drafts waiting for a human */}
              {p.id === "approvals" && stats?.approvals_pending > 0 && (
                <span className="nav-count">{stats.approvals_pending}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-row">
            <span>Autonomy</span>
            <span className="mode-pill">{stats?.autonomy_mode?.replace("_", " ") ?? "–"}</span>
          </div>
          <div className="sidebar-row">
            <span className="live">
              <span className={error ? "live-dot down" : "live-dot"} />
              {error ? "API offline" : "Live"}
            </span>
            <span>every {POLL_MS / 1000} s</span>
          </div>
          <button className="theme-toggle" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
            <Icon name={theme === "dark" ? "sun" : "moon"} size={16} />
            {theme === "dark" ? "Light mode" : "Dark mode"}
          </button>
        </div>
      </aside>

      <main className="content">
        <header className="topbar">
          <div>
            <h1>{current.label}</h1>
            <p>{current.subtitle}</p>
          </div>
          <button onClick={() => setShowForm(true)}><Icon name="plus" size={16} /> New lead</button>
        </header>

        {error && <ErrorBox>{error}</ErrorBox>}

        {/* key={page} replays the fade-in each time the page changes */}
        <div key={page} className="page-enter">
          {page === "overview" && <Overview stats={stats} leads={leads} onOpenLead={openLead} />}
          {page === "leads" && (
            <div className={selectedLead ? "leads-layout with-detail" : "leads-layout"}>
              <LeadsTable
                leads={leads}
                filters={filters}
                onFiltersChange={setFilters}
                selectedId={selectedId}
                onSelect={setSelectedId}
              />
              {selectedLead && (
                <LeadDetail lead={selectedLead} onClose={() => setSelectedId(null)} onChanged={refresh} />
              )}
            </div>
          )}
          {page === "approvals" && <ApprovalsInbox pollMs={POLL_MS} onChanged={refresh} />}
          {page === "meetings" && <MeetingsPage pollMs={POLL_MS} />}
          {page === "learning" && <LearningPage />}
        </div>
      </main>

      {showForm && <LeadForm onCreated={handleCreated} onCancel={() => setShowForm(false)} />}
    </div>
  );
}
