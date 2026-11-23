import { useEffect, useState } from "react";
import { getLeads, getStats } from "./api.js";
import StatsCards from "./components/StatsCards.jsx";
import LeadForm from "./components/LeadForm.jsx";
import LeadsTable from "./components/LeadsTable.jsx";
import LeadDetail from "./components/LeadDetail.jsx";

const POLL_MS = 3000; // re-fetch every 3 seconds so background job progress shows up

// The top-level component: owns the shared state and polls the API.
export default function App() {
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
    // Without this, every filter change would add another timer.
    return () => clearInterval(timer);
  }, [filters]);

  // The selected lead comes from the polled list, so its status/result updates live too.
  const selectedLead = leads.find((lead) => lead.id === selectedId);

  function handleCreated(newId) {
    setSelectedId(newId); // open the new lead so you can watch it process
    refresh();
  }

  return (
    <div className="page">
      <header className="header">
        <h1>LeadFlow AI Sales Dashboard</h1>
        <span className="muted">Auto-refreshes every {POLL_MS / 1000} s</span>
      </header>

      {error && <div className="error">{error}</div>}

      <StatsCards stats={stats} />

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
            <LeadDetail lead={selectedLead} onClose={() => setSelectedId(null)} onRetried={refresh} />
          ) : (
            <LeadForm onCreated={handleCreated} />
          )}
        </aside>
      </div>
    </div>
  );
}
