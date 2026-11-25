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

// Small helper for POST requests with a JSON body.
const post = (path, body) =>
  request(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

// ---------------------------------------------------------------- leads
export function getLeads({ label, intent }) {
  // URLSearchParams builds "?label=hot&intent=pricing", skipping empty filters.
  const params = new URLSearchParams();
  if (label) params.set("label", label);
  if (intent) params.set("intent", intent);
  const query = params.toString();
  return request(`/leads${query ? `?${query}` : ""}`);
}

export const getStats = () => request("/stats");
export const createLead = (lead) => post("/leads", lead);
export const retryLead = (id) => post(`/leads/${id}/retry`);

export function getChunks(ids) {
  const params = new URLSearchParams();
  ids.forEach((id) => params.append("ids", id)); // ?ids=15&ids=14&ids=16
  return request(`/chunks?${params}`);
}

// ---------------------------------------------------------------- agent (Phases 8-11, 14)
export const getMessages = (leadId) => request(`/leads/${leadId}/messages`);
export const getAgentRuns = (leadId) => request(`/leads/${leadId}/agent-runs`);
// Pretend the lead emailed us back (an email provider's webhook would do this in production).
export const sendReply = (leadId, body) => post(`/leads/${leadId}/messages`, { body });
export const recordOutcome = (leadId, converted) => post(`/leads/${leadId}/outcome`, { converted });

export const getApprovals = () => request("/approvals");
// body/subject only sent when the human changed them; the API marks the email as edited.
export const approveMessage = (id, changes) => post(`/messages/${id}/approve`, changes);
export const rejectMessage = (id, note) => post(`/messages/${id}/reject`, { note });

export const getMeetings = () => request("/meetings");
export const getScheduledActions = () => request("/scheduled-actions");
export const makeDueNow = (id) => post(`/admin/scheduled-actions/${id}/due-now`);

export const getLearning = () => request("/learning");
export const getEvals = () => request("/evals");
