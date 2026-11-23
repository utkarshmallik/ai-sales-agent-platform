"""The sales agent: an LLM in a loop that chooses tools until it reaches an outcome.

    observe (lead + previous tool results) -> decide (LLM picks a tool) -> act (we run it) -> repeat

Every tool call is saved as an AgentStep, so any decision can be traced and explained.

Demo on an existing lead (from the backend folder):  python -m app.agent 5
"""

import json
import logging
from datetime import datetime

from sqlalchemy.orm import Session

from app.llm import complete
from app.models import AgentRun, AgentStep, Lead
from app.tools import IST, AgentContext, execute_tool, tool_specs

log = logging.getLogger(__name__)

MAX_LLM_CALLS = 8   # hard stop: a confused model can't loop forever or burn tokens
MAX_NUDGES = 1      # times we remind the model to pick an outcome before giving up

SYSTEM_PROMPT = """You are an autonomous sales development agent for LeadFlow CRM, a sales CRM software product.
You handle one inbound lead at a time by calling tools. Your job: move good leads toward a demo or purchase, answer questions accurately, and stop contacting people who don't want it.

Rules:
1. Finish with EXACTLY ONE outcome tool: draft_reply, escalate_to_human, or disqualify_lead.
2. Before stating any product fact (price, limit, feature, integration, policy), call search_product_docs and use ONLY what it returns. If the docs don't answer something, say the team will follow up. Never invent numbers or features. Do not repeat numbers from the lead's message unless the docs contain them.
3. Demo requests or highly engaged leads: call propose_meeting_slots and offer 2-3 slots in the email. Respect timing the lead asks for (e.g. "next week" means slots starting next Monday). Never describe the slots differently from what the tool returned.
4. Spam, "not interested", "stop emailing" or unsubscribe requests: call disqualify_lead. Never email them.
5. Existing customers reporting something broken (sync stopped, errors, bugs, billing problems): call escalate_to_human with priority "high". Do NOT give troubleshooting steps, settings menus or instructions: the docs contain none, and invented steps are hallucinations.
6. Also escalate: custom contracts or discounts beyond the docs, legal/compliance questions the docs don't cover, or angry leads.
7. Never calculate new numbers from the docs (e.g. a discounted price); quote the facts as written.
8. When you draft a reply, also call schedule_followup (3 days for hot/warm leads, 7 days for cold leads).
9. Emails: friendly, specific to the lead, max 120 words, greet by first name, include a subject line, sign off as "The LeadFlow Team".
10. If a tool returns an error, read it and fix your call.
11. When done, answer with one sentence (no tool call) summarising what you did and why."""


def build_lead_brief(lead: Lead, score: float, label: str, intent: dict, now: datetime) -> str:
    """The agent's starting observation: who the lead is and what we already know."""
    profile = {
        "lead_id": lead.id, "name": lead.name, "company": lead.company, "email": lead.email,
        "source": lead.source, "last_activity": lead.last_activity,
        "website_visits": lead.total_visits, "seconds_on_site": lead.time_on_site,
        "pages_per_visit": lead.pages_per_visit,
        "ml_conversion_score": score, "ml_label": label,
        "classified_intent": intent["intent"], "intent_confidence": intent["confidence"],
    }
    return (f"Current time: {now.strftime('%A %d %B %Y, %H:%M IST')}\n\n"
            f"LEAD PROFILE:\n{json.dumps(profile, indent=2)}\n\n"
            f"LEAD MESSAGE:\n{lead.message or '(no message)'}\n\n"
            "Decide what to do and use your tools.")


def run_agent(db: Session, lead: Lead, score: float, label: str, intent: dict,
              trigger: str = "new_lead") -> tuple[AgentRun, AgentContext]:
    """Run the agent loop for one lead. Returns the saved run and the context
    (which holds the retrieved chunks, used by the dashboard)."""
    run = AgentRun(lead_id=lead.id, trigger=trigger, status="running")
    db.add(run)
    db.commit()  # visible as "running" straight away

    ctx = AgentContext(db=db, lead=lead, run=run, intent=intent["intent"])
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_lead_brief(lead, score, label, intent, ctx.now)},
    ]
    tools = tool_specs()
    nudges = 0

    try:
        for _ in range(MAX_LLM_CALLS):
            reply = complete(messages, tools=tools)               # DECIDE
            run.llm_calls += 1
            run.total_tokens += reply.tokens
            run.llm_latency_ms += reply.latency_ms
            messages.append(reply.message)  # the model must see its own tool calls next time

            if not reply.tool_calls:
                if ctx.outcome:                                   # finished properly
                    run.summary = reply.text.strip()[:1000]
                    break
                if nudges >= MAX_NUDGES:
                    break
                nudges += 1
                messages.append({"role": "user", "content":
                                 "You have not finished. Call exactly one outcome tool: "
                                 "draft_reply, escalate_to_human or disqualify_lead."})
                continue

            for call in reply.tool_calls:                         # ACT
                name = call["function"]["name"]
                ok, arguments, result = execute_tool(ctx, name, call["function"]["arguments"])
                run.steps_count += 1
                db.add(AgentStep(run_id=run.id, step_no=run.steps_count, tool_name=name,
                                 arguments=arguments, result=result, ok=ok))
                db.commit()  # the trace grows live, step by step
                # OBSERVE: the result goes back to the model as a "tool" message.
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(result, default=str)})

        if not ctx.outcome:
            # Safety net: never leave a lead without a decision. A human takes over.
            ctx.outcome = "escalated"
            run.steps_count += 1
            db.add(AgentStep(run_id=run.id, step_no=run.steps_count, tool_name="escalate_to_human",
                             arguments={"reason": "Agent did not reach an outcome (system safety net)"},
                             result={"escalated": True, "by": "system"}, ok=True))
            run.summary = run.summary or "Escalated automatically: the agent did not finish."

        run.outcome = ctx.outcome
        run.status = "done"
        run.finished_at = datetime.now(IST)
        db.commit()
        return run, ctx
    except Exception as error:
        db.rollback()
        run.status, run.error = "failed", f"{type(error).__name__}: {error}"[:1000]
        run.finished_at = datetime.now(IST)
        db.commit()
        raise


# ----------------------------------------------------------------------------- demo

if __name__ == "__main__":
    import sys

    from app.db import SessionLocal
    from app.outreach import classify_intent
    from app.scoring import score_lead

    logging.basicConfig(level=logging.WARNING)
    lead_id = int(sys.argv[1])
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        score, label = score_lead(lead)
        intent = classify_intent(lead.message)
        print(f"LEAD {lead.id}: {lead.name} ({lead.company}) | ML {score} {label} | "
              f"intent {intent['intent']} ({intent['confidence']})")
        print(f"MESSAGE: {lead.message}\n")
        run, _ = run_agent(db, lead, score, label, intent, trigger="manual")
        for step in run.steps:
            mark = "OK " if step.ok else "REJ"
            print(f"[{step.step_no}] {mark} {step.tool_name}({json.dumps(step.arguments)[:160]})")
            print(f"        -> {json.dumps(step.result, default=str)[:220]}")
        print(f"\nOUTCOME: {run.outcome} | {run.llm_calls} LLM calls | {run.total_tokens} tokens | "
              f"{run.llm_latency_ms} ms\nSUMMARY: {run.summary}")
        if run.draft_body:
            print(f"\nSUBJECT: {run.draft_subject}\n{run.draft_body}")
