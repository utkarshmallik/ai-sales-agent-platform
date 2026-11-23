// All calls to the backend live here, so components never build URLs themselves.
// "/api" is forwarded to FastAPI by the Vite proxy (see vite.config.js).
const BASE = "/api";

async function request(path, options = {}) {
  const response = await fetch(BASE + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json().catch(() => null); // some errors have no JSON body
  if (!response.ok) {
    // FastAPI puts error details in "detail" (a string, or a list for 422 validation errors).
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join(", ")
      : detail || `HTTP ${response.status}`;
    throw new Error(message);
  }
  return data;
}

export function getLeads({ label, intent }) {
  // URLSearchParams builds "?label=hot&intent=pricing", skipping empty filters.
  const params = new URLSearchParams();
  if (label) params.set("label", label);
  if (intent) params.set("intent", intent);
  const query = params.toString();
  return request(`/leads${query ? `?${query}` : ""}`);
}

export const getStats = () => request("/stats");

export const createLead = (lead) =>
  request("/leads", { method: "POST", body: JSON.stringify(lead) });

export const retryLead = (id) => request(`/leads/${id}/retry`, { method: "POST" });

export function getChunks(ids) {
  const params = new URLSearchParams();
  ids.forEach((id) => params.append("ids", id)); // ?ids=15&ids=14&ids=16
  return request(`/chunks?${params}`);
}
