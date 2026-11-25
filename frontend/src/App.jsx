import { useEffect, useState } from "react";
import { getLeads, getStats } from "./api.js";
import StatsCards from "./components/StatsCards.jsx";
import LeadForm from "./components/LeadForm.jsx";
import LeadsTable from "./components/LeadsTable.jsx";
import LeadDetail from "./components/LeadDetail.jsx";
import ApprovalsInbox from "./components/ApprovalsInbox.jsx";
import MeetingsPage from "./components/MeetingsPage.jsx";
import LearningPage from "./components/LearningPage.jsx";

const POLL_MS = 3000; // re-fetch every 3 seconds so background agent work shows up

// Tabs are just a piece of state: no router library needed for four pages.
const TABS = [
  { id: "leads", label: "Leads" },
  { id: "approvals", label: "Approvals" },
  { id: "meetings", label: "Meetings & follow-ups" },
  { id: "learning", label: "Learning & evals" },
];

// The top-level component: owns the shared state, polls the API and switches tabs.
export default function App() {
  const [tab, setTab] = useState("leads");
  const [leads, setLeads] = useState([]);
  const [stats, setStats] = useState(null);
  const [filters, setFilters] = useState({ label: "", intent: "" });
  const [selectedId, setSelectedId] = useState(null);
  const [error, setError] = useState("");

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

  // The selected lead comes from the polled list, so its status/stage update live too.
  const selectedLead = leads.find((lead) => lead.id === selectedId);

  function handleCreated(newId) {
    setSelectedId(newId); // open the new lead so you can watch the agent work
    refresh();
  }

  return (
    <div className="page">
      <header className="header">
        <h1>LeadFlow AI Sales Agent</h1>
        <span className="muted">
          Autonomy: <b>{stats?.autonomy_mode ?? "–"}</b> · auto-refreshes every {POLL_MS / 1000} s
        </span>
      </header>

      {error && <div className="error">{error}</div>}

      <StatsCards stats={stats} />

      <nav className="tabs">
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? "tab active" : "tab"} onClick={() => setTab(t.id)}>
            {t.label}
            {/* small red counter: drafts waiting for a human */}
            {t.id === "approvals" && stats?.approvals_pending > 0 && (
              <span className="count">{stats.approvals_pending}</span>
            )}
          </button>
        ))}
      </nav>

      {tab === "leads" && (
        <div className="layout">
          <main>
            <LeadsTable
              leads={leads}
              filters={filters}
              onFiltersChange={setFilters}
              selectedId={selectedId}
              onSelect={setSelectedId}
            />
          </main>
          <aside>
            {selectedLead ? (
              <LeadDetail lead={selectedLead} onClose={() => setSelectedId(null)} onChanged={refresh} />
            ) : (
              <LeadForm onCreated={handleCreated} />
            )}
          </aside>
        </div>
      )}
      {tab === "approvals" && <ApprovalsInbox pollMs={POLL_MS} onChanged={refresh} />}
      {tab === "meetings" && <MeetingsPage pollMs={POLL_MS} />}
      {tab === "learning" && <LearningPage />}
    </div>
  );
}
