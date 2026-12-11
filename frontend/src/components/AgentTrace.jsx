// The agent's decision trace: every run (newest first) and every tool call in it.
// Rejected steps (a guardrail said no) are red: you can see the agent fix its own mistake.

const OUTCOME_CLASS = { reply_drafted: "ok", escalated: "warn", disqualified: "bad" };

export default function AgentTrace({ runs }) {
  if (runs.length === 0) return <p className="muted">The agent has not run yet.</p>;

  return runs.map((run, index) => (
    // <details> is a built-in HTML collapsible: only the newest run starts open.
    <details key={run.id} className="run" open={index === 0}>
      <summary>
        <b>Run {run.id}</b> · {run.trigger.replace("_", " ")} ·{" "}
        {run.outcome ? <span className={`badge ${OUTCOME_CLASS[run.outcome] || ""}`}>{run.outcome}</span>
                     : <span className="status">{run.status}</span>}
        <span className="muted small">
          {run.llm_calls} LLM calls · {run.total_tokens} tokens · {(run.llm_latency_ms / 1000).toFixed(1)} s
        </span>
      </summary>

      {run.summary && <p className="run-summary">“{run.summary}”</p>}
      {run.error && <div className="error">{run.error}</div>}
      {run.injection_signals?.length > 0 && (
        <div className="error small">
          <b>Possible prompt injection</b> in the lead's text ({run.injection_signals.join(", ")}).
          Any email from this run goes to a human.
        </div>
      )}
      {run.lessons_used?.length > 0 && (
        <div className="lessons small">
          <b>Reviewer lessons in the prompt:</b>
          <ul>{run.lessons_used.map((l) => <li key={l}>{l}</li>)}</ul>
        </div>
      )}

      <ol className="steps">
        {run.steps.map((step) => (
          <li key={step.step_no} className={step.ok ? "step" : "step rejected"}>
            <div>
              <code>{step.tool_name}</code>
              {!step.ok && <span className="badge bad">rejected</span>}
            </div>
            <StepDetail label="arguments" value={step.arguments} />
            <StepDetail label="result" value={step.result} />
          </li>
        ))}
      </ol>
    </details>
  ));
}

// Tool arguments/results are JSON of any shape: show a one-line preview, click for all of it.
function StepDetail({ label, value }) {
  const text = JSON.stringify(value, null, 2);
  const preview = JSON.stringify(value);
  return (
    <details className="step-detail">
      <summary><span className="muted">{label}:</span> {preview.length > 110 ? preview.slice(0, 110) + "…" : preview}</summary>
      <pre>{text}</pre>
    </details>
  );
}
