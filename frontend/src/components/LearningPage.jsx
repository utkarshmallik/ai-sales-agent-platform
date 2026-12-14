import { useEffect, useState } from "react";
import { getEvals, getLearning } from "../api.js";
import { Empty, ErrorBox, Kpi, Skeleton } from "./ui.jsx";

const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);

// What the platform learns (Phase 14) and how well it performs (Phase 12 evaluation).
// Loaded once when the page opens: these numbers change rarely, so no polling.
export default function LearningPage() {
  const [learning, setLearning] = useState(null);
  const [evals, setEvals] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([getLearning(), getEvals()])
      .then(([l, e]) => { setLearning(l); setEvals(e); })
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <ErrorBox>{error}</ErrorBox>;
  if (!learning || !evals) return <section className="panel"><Skeleton height={200} /></section>;

  const last = learning.last_retrain;
  const labelled = learning.labels.positive + learning.labels.negative;
  const agent = evals.agent;

  return (
    <div className="stack">
      {/* ---------------------------------------------------------------- evaluation */}
      <div className="kpis" style={{ marginBottom: 0 }}>
        <Kpi icon="search" tone="accent" label="Retrieval hit@5" value={pct(evals.retrieval?.["hit@5"])}
             note={evals.retrieval && `hit@1 ${pct(evals.retrieval["hit@1"])} · MRR ${evals.retrieval.mrr.toFixed(2)}`} />
        <Kpi icon="target" tone="info" label="Intent accuracy" value={pct(evals.intent?.accuracy)}
             note={evals.intent && `${evals.intent.n} test messages`} />
        <Kpi icon="bot" tone="ok" label="Agent scenarios passed" value={pct(agent?.summary?.pass_rate)}
             note={agent?.summary && `${agent.summary.n - agent.summary.errors} of ${agent.summary.planned ?? agent.summary.n} run`} />
        <Kpi icon="cpu" tone="violet" label="Tokens per lead"
             value={agent?.summary ? Math.round(agent.summary.avg_tokens).toLocaleString() : "–"}
             note={agent?.summary && `${agent.summary.avg_llm_calls.toFixed(1)} LLM calls`} />
      </div>

      <section className="panel">
        <div className="panel-header">
          <div><h2>Agent test scenarios</h2><div className="panel-sub">From <code>python -m evals.run</code></div></div>
        </div>
        {agent?.partial && <div className="warning">Partial agent results: {agent.stopped} Finish with <code>--suite agent --resume</code>.</div>}
        {!agent?.cases?.length ? <Empty icon="bot" title="No agent eval results yet" /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Scenario</th><th>Intent</th><th>Agent outcome</th><th>Result</th><th>Tokens</th></tr></thead>
              <tbody>
                {agent.cases.map((c) => (
                  <tr key={c.id}>
                    <td><code>{c.id}</code></td>
                    <td className="muted">{c.intent ?? "–"}</td>
                    <td>{c.error ? "error" : c.outcome}</td>
                    <td>{c.passed ? <span className="badge ok">passed</span> : <span className="badge bad">failed</span>}</td>
                    <td className="num muted">{c.tokens?.toLocaleString() ?? "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------------------------------------------------------------- learning loop */}
      <div className="grid-2">
        <section className="panel">
          <div className="panel-header">
            <div><h2>Reviewer lessons</h2><div className="panel-sub">Added to the agent's prompt from approval notes</div></div>
          </div>
          {learning.lessons_in_use.length === 0
            ? <Empty icon="sparkles" title="No lessons yet">Reject or edit a draft with a note in Approvals.</Empty>
            : <ul className="list">{learning.lessons_in_use.map((l) => <li key={l}>{l}</li>)}</ul>}
        </section>

        <section className="panel">
          <div className="panel-header">
            <div><h2>Training labels</h2><div className="panel-sub">Real outcomes the model can retrain on</div></div>
          </div>
          <div className="kpi-value">{labelled} <span className="small muted" style={{ fontWeight: 400 }}>of {learning.min_labels_to_retrain} needed</span></div>
          {/* progress towards the minimum needed before retraining is allowed */}
          <div className="progress"><div style={{ width: `${Math.min(100, (labelled / learning.min_labels_to_retrain) * 100)}%` }} /></div>
          <p className="small muted" style={{ margin: 0 }}>
            {learning.labels.positive} converted · {learning.labels.negative} not · {learning.labels.unlabelled} still open ·{" "}
            {learning.labels.from_sales_team} recorded by sales
          </p>
        </section>
      </div>

      <section className="panel">
        <div className="panel-header">
          <div><h2>Last retrain: champion vs challenger</h2>
            <div className="panel-sub">The new model only replaces the current one if it scores better</div></div>
          {last && (last.promoted ? <span className="badge ok">promoted</span> : <span className="badge warn">not promoted</span>)}
        </div>
        {!last ? <Empty icon="refresh" title="Never run">Run <code>python -m ml.retrain</code></Empty> : (
          <>
            <p className="small muted" style={{ marginTop: 0 }}>
              {new Date(last.at).toLocaleString()} {last.dry_run && <span className="tag">dry run</span>} · {last.reason}
            </p>
            {last.champion && (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Model</th><th>Benchmark ROC-AUC</th><th>Our leads ROC-AUC</th></tr></thead>
                  <tbody>
                    <tr><td>Champion (current)</td><td className="num">{last.champion.benchmark_auc}</td><td className="num">{last.champion.platform_auc ?? "too few"}</td></tr>
                    <tr><td>Challenger</td><td className="num">{last.challenger.benchmark_auc}</td><td className="num">{last.challenger.platform_auc ?? "too few"}</td></tr>
                  </tbody>
                </table>
              </div>
            )}
            <p className="small muted" style={{ marginBottom: 0 }}>
              {learning.retrain_attempts} attempts logged · model file updated {new Date(learning.model_file_updated).toLocaleString()}
            </p>
          </>
        )}
      </section>
    </div>
  );
}
