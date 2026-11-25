import { useEffect, useState } from "react";
import { getEvals, getLearning } from "../api.js";

const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);

// What the platform learns (Phase 14) and how well it performs (Phase 12 evaluation).
// Loaded once when the tab opens: these numbers change rarely, so no polling.
export default function LearningPage() {
  const [learning, setLearning] = useState(null);
  const [evals, setEvals] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([getLearning(), getEvals()])
      .then(([l, e]) => { setLearning(l); setEvals(e); })
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="error">{error}</div>;
  if (!learning || !evals) return <section className="panel muted">Loading…</section>;

  const last = learning.last_retrain;
  const labelled = learning.labels.positive + learning.labels.negative;
  const agent = evals.agent;

  return (
    <div className="stack">
      <section className="panel">
        <h2>Learning loop</h2>
        <div className="two-col">
          <div>
            <h3>Reviewer lessons in the agent's prompt</h3>
            {learning.lessons_in_use.length === 0
              ? <p className="muted">None yet. Reject or edit a draft with a note in the Approvals tab.</p>
              : <ul>{learning.lessons_in_use.map((l) => <li key={l}>{l}</li>)}</ul>}
          </div>
          <div>
            <h3>Training labels from real outcomes</h3>
            <p>
              <b>{labelled}</b> labelled ({learning.labels.positive} converted, {learning.labels.negative} not) ·{" "}
              {learning.labels.unlabelled} still open · {learning.labels.from_sales_team} recorded by sales
            </p>
            {/* progress towards the minimum needed before retraining is allowed */}
            <div className="progress"><div style={{ width: `${Math.min(100, (labelled / learning.min_labels_to_retrain) * 100)}%` }} /></div>
            <p className="muted small">{labelled} of {learning.min_labels_to_retrain} labels needed before retraining is allowed.</p>
          </div>
        </div>

        <h3>Last retrain (champion vs challenger)</h3>
        {!last ? <p className="muted">Never run. <code>python -m ml.retrain</code></p> : (
          <>
            <p>
              {new Date(last.at).toLocaleString()} ·{" "}
              {last.promoted ? <span className="badge ok">promoted</span> : <span className="badge warn">not promoted</span>}
              {last.dry_run && <span className="status">dry run</span>}
            </p>
            <p className="muted">{last.reason}</p>
            {last.champion && (
              <table>
                <thead><tr><th>Model</th><th>Benchmark ROC-AUC</th><th>Our leads ROC-AUC</th></tr></thead>
                <tbody>
                  <tr><td>Champion (current)</td><td>{last.champion.benchmark_auc}</td><td>{last.champion.platform_auc ?? "too few"}</td></tr>
                  <tr><td>Challenger</td><td>{last.challenger.benchmark_auc}</td><td>{last.challenger.platform_auc ?? "too few"}</td></tr>
                </tbody>
              </table>
            )}
            <p className="muted small">{learning.retrain_attempts} attempts logged · model file updated {new Date(learning.model_file_updated).toLocaleString()}</p>
          </>
        )}
      </section>

      <section className="panel">
        <h2>Evaluation (<code>python -m evals.run</code>)</h2>
        <div className="cards">
          <Card label="Retrieval hit@1" value={pct(evals.retrieval?.["hit@1"])} note={evals.retrieval && `MRR ${evals.retrieval.mrr.toFixed(2)} · ${evals.retrieval.n} questions`} />
          <Card label="Retrieval hit@5" value={pct(evals.retrieval?.["hit@5"])} />
          <Card label="Intent accuracy" value={pct(evals.intent?.accuracy)} note={evals.intent && `${evals.intent.n} messages`} />
          <Card label="Agent scenarios passed" value={pct(agent?.summary?.pass_rate)}
                note={agent?.summary && `${agent.summary.n - agent.summary.errors} of ${agent.summary.planned ?? agent.summary.n} run`} />
          <Card label="Tokens per lead" value={agent?.summary ? Math.round(agent.summary.avg_tokens) : "–"}
                note={agent?.summary && `${agent.summary.avg_llm_calls.toFixed(1)} LLM calls`} />
        </div>
        {agent?.partial && <div className="warning">Partial agent results: {agent.stopped} Finish with <code>--suite agent --resume</code>.</div>}
        {agent?.cases?.length > 0 && (
          <table>
            <thead><tr><th>Scenario</th><th>Intent</th><th>Agent outcome</th><th>Passed</th><th>Tokens</th></tr></thead>
            <tbody>
              {agent.cases.map((c) => (
                <tr key={c.id}>
                  <td>{c.id}</td><td>{c.intent ?? "–"}</td><td>{c.error ? "error" : c.outcome}</td>
                  <td>{c.passed ? <span className="badge ok">yes</span> : <span className="badge bad">no</span>}</td>
                  <td>{c.tokens ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

function Card({ label, value, note }) {
  return (
    <div className="card">
      <div className="card-label">{label}</div>
      <div className="card-value">{value}</div>
      {note && <div className="card-note">{note}</div>}
    </div>
  );
}
