import Icon from "./Icon.jsx";
import { Empty, pretty } from "./ui.jsx";

// The agent's decision trace: every run (newest first) and every tool call in it, as a timeline.
// Rejected steps (a guardrail said no) are red: you can see the agent fix its own mistake.
const OUTCOME_TONE = { reply_drafted: "ok", escalated: "warn", disqualified: "bad" };

export default function AgentTrace({ runs }) {
  if (runs.length === 0) return <Empty icon="bot" title="The agent has not run yet" />;

  return runs.map((run, index) => (
    // <details> is a built-in HTML collapsible: only the newest run starts open.
    <details key={run.id} className="run" open={index === 0}>
      <summary>
        <b>Run {run.id}</b>
        <span className="tag">{pretty(run.trigger)}</span>
        {run.outcome
          ? <span className={`badge ${OUTCOME_TONE[run.outcome] || "neutral"}`}>{pretty(run.outcome)}</span>
          : <span className="badge neutral">{run.status}</span>}
      </summary>

      <div className="run-body">
        <div className="run-stats" style={{ marginBottom: 10 }}>
          <span><Icon name="cpu" size={13} /> {run.llm_calls} LLM calls</span>
          <span>{run.total_tokens?.toLocaleString()} tokens</span>
          <span><Icon name="clock" size={13} /> {(run.llm_latency_ms / 1000).toFixed(1)} s</span>
        </div>

        {run.summary && <div className="run-summary">“{run.summary}”</div>}
        {run.error && <div className="error small">{run.error}</div>}
        {run.injection_signals?.length > 0 && (
          <div className="error small">
            <Icon name="shield" size={15} />
            <div>
              <b>Possible prompt injection</b> in the lead's text ({run.injection_signals.join(", ")}).
              Any email from this run goes to a human.
            </div>
          </div>
        )}
        {run.lessons_used?.length > 0 && (
          <div className="lessons">
            <b>Reviewer lessons in the prompt:</b>
            <ul>{run.lessons_used.map((l) => <li key={l}>{l}</li>)}</ul>
          </div>
        )}

        <ol className="timeline">
          {run.steps.map((step) => (
            <li key={step.step_no} className={step.ok ? "step" : "step rejected"}>
              <span className="step-dot">{step.ok ? step.step_no : "✕"}</span>
              <div className="step-name">
                <code>{step.tool_name}</code>
                {!step.ok && <span className="badge bad">rejected by guardrail</span>}
              </div>
              <StepDetail label="arguments" value={step.arguments} />
              <StepDetail label="result" value={step.result} />
            </li>
          ))}
        </ol>
      </div>
    </details>
  ));
}

// Tool arguments/results are JSON of any shape: show a one-line preview, click for all of it.
function StepDetail({ label, value }) {
  const text = JSON.stringify(value, null, 2);
  const preview = JSON.stringify(value) ?? "";
  return (
    <details className="step-detail">
      <summary>{label}: {preview.length > 90 ? preview.slice(0, 90) + "…" : preview}</summary>
      <pre>{text}</pre>
    </details>
  );
}
