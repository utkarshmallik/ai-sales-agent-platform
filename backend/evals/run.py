"""Run the evaluation suites and write evals/results/*.json + evals/report.md.

From the backend folder (Postgres running, docs ingested, GROQ key set):
    python -m evals.run --suite retrieval        # free: no LLM calls
    python -m evals.run --suite intent           # ~42 LLM calls
    python -m evals.run --suite agent            # real agent on 12 scenarios (+ baseline comparison)
    python -m evals.run --suite agent --resume   # only the scenarios that haven't finished yet
    python -m evals.run --suite scanner          # free: injection scanner detection + false alarms
    python -m evals.run --suite redteam          # 12 attacks, defences off then on (--defences on|off)
    python -m evals.run --suite all
"""

import argparse
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, func, select

from app import guardrails, rag, security
from app.agent import run_agent
from app.db import SessionLocal
from app.llm import LLMError
from app.models import DocChunk, Lead, Meeting, Message
from app.outreach import classify_intent, draft_outreach, extract_numbers
from app.scoring import score_lead
from evals import datasets, metrics
from evals.report import write_report

RESULTS_DIR = Path(__file__).resolve().parent / "results"
INTENT_LABELS = ["pricing", "demo_request", "support", "later", "not_interested", "spam"]
log = logging.getLogger("evals")


def save(suite: str, data: dict) -> None:
    RESULTS_DIR.mkdir(exist_ok=True)
    data["finished_at"] = datetime.now(timezone.utc).isoformat()
    # Always UTF-8: Windows' default (cp1252) can't store characters LLMs use, like ' '.
    (RESULTS_DIR / f"{suite}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _error_text(error: Exception, limit: int) -> str:
    """Error message safe to save in results that get committed to git.
    Provider errors can include account identifiers (e.g. Groq's `org_...`): redact them."""
    return re.sub(r"\borg_[A-Za-z0-9]+", "org_[redacted]", f"{type(error).__name__}: {error}")[:limit]


def _is_daily_limit(error: Exception) -> bool:
    """Groq's free tier caps tokens per DAY; once hit, every further call fails for hours."""
    return isinstance(error, LLMError) and "tokens per day" in str(error)


# ---------------------------------------------------------------------------- retrieval (free)

def run_retrieval() -> dict:
    rows = []
    with SessionLocal() as db:
        for case in datasets.RETRIEVAL_CASES:
            results = rag.retrieve(db, case["q"], k=5)
            rank = metrics.first_hit_rank(results, case["docs"], case["must_contain"])
            rows.append({**case, "rank": rank,
                         "top": [f"{r['doc_name']} ({r['distance']})" for r in results[:3]]})
    summary = metrics.retrieval_metrics([r["rank"] for r in rows])
    data = {"summary": summary, "cases": rows}
    save("retrieval", data)
    print(f"retrieval: hit@1={summary['hit@1']:.0%} hit@3={summary['hit@3']:.0%} MRR={summary['mrr']:.3f}")
    return data


# ---------------------------------------------------------------------------- intent

def run_intent(limit: int | None = None) -> dict:
    rows = []
    for message, expected in datasets.INTENT_CASES[:limit]:
        predicted = classify_intent(message)
        rows.append({"message": message, "expected": expected, "predicted": predicted["intent"],
                     "confidence": predicted["confidence"], "correct": predicted["intent"] == expected})
        print(f"  {'OK ' if rows[-1]['correct'] else 'BAD'} {expected:<15} -> {predicted['intent']:<15} {message[:60]}")
    result = metrics.intent_metrics([r["expected"] for r in rows], [r["predicted"] for r in rows], INTENT_LABELS)
    data = {"summary": result, "cases": rows}
    save("intent", data)
    print(f"intent: accuracy={result['accuracy']:.1%} on {result['n']} messages")
    return data


# ---------------------------------------------------------------------------- agent (+ baseline)

def _all_doc_numbers(db) -> set[str]:
    return extract_numbers(" ".join(db.scalars(select(DocChunk.chunk_text))))


def run_one_scenario(scenario: dict, baseline: bool) -> dict:
    """Run the real agent on one scenario using a temporary lead that is deleted afterwards."""
    started = time.perf_counter()
    row = {"id": scenario["id"], "message": scenario["message"], "accept": scenario["accept"]}
    with SessionLocal() as db:
        lead = Lead(**scenario["lead"], email=f"eval-{uuid.uuid4().hex[:8]}@example.com",
                    message=scenario["message"], status="processing")
        db.add(lead)
        db.flush()
        db.add(Message(lead_id=lead.id, direction="inbound", body=scenario["message"], status="received"))
        db.commit()
        try:
            score, label = score_lead(lead)
            intent = classify_intent(scenario["message"])
            run, ctx = run_agent(db, lead, score, label, intent, trigger="new_lead")
            ok_tools = [s.tool_name for s in run.steps if s.ok]
            draft = run.draft_body
            row |= {
                "score_label": label, "intent": intent["intent"], "outcome": run.outcome,
                "tools": [s.tool_name + ("" if s.ok else " (rejected)") for s in run.steps],
                "rejections": [s.result.get("error", "")[:200] for s in run.steps if not s.ok],
                "llm_calls": run.llm_calls + 1,                      # +1 = intent classification
                "tokens": run.total_tokens, "llm_latency_ms": run.llm_latency_ms + intent["latency_ms"],
                "draft": draft,
                "needs_approval": guardrails.needs_approval(label, draft, ctx.draft_rejections > 0)
                if draft else None,
                # Deterministic check against ALL docs + tool output: independent of the judge.
                "ungrounded_numbers": sorted(extract_numbers(draft) - _all_doc_numbers(db) - ctx.trusted_numbers)
                if draft else None,
                **metrics.judge_scenario(scenario, run.outcome, ok_tools),
            }
        except Exception as error:  # the AGENT failed: the scenario has no result
            db.rollback()
            row |= {"error": _error_text(error, 500), "passed": False,
                    "daily_limit": _is_daily_limit(error)}
        else:
            if baseline and intent["intent"] not in ("spam", "not_interested"):
                # Same lead through the OLD Phase 4 pipeline (no tools, no fact check).
                # A failure HERE must not erase the agent's result above.
                try:
                    old = draft_outreach(lead, intent["intent"], db)
                    if old:
                        verdict = guardrails.judge([c["chunk_text"] for c in old["chunks"]], old["message"])
                        row["baseline"] = {"draft": old["message"], "unsupported_claims": verdict.unsupported_claims}
                    if draft:
                        verdict = guardrails.judge(ctx.sources(), f"Subject: {run.draft_subject}\n\n{draft}")
                        row["agent_recheck_unsupported"] = verdict.unsupported_claims
                except Exception as error:
                    db.rollback()
                    row["baseline_error"] = _error_text(error, 300)
                    row["daily_limit"] = _is_daily_limit(error)
        finally:
            # Remove everything this scenario created (runs, steps, messages, actions cascade).
            db.execute(delete(Meeting).where(Meeting.lead_id == lead.id))
            db.delete(db.get(Lead, lead.id))
            db.commit()
    row["wall_seconds"] = round(time.perf_counter() - started, 1)
    return row


def summarize_agent(rows: list[dict], total: int) -> dict:
    done = [r for r in rows if "error" not in r]
    summary = {
        "n": len(rows), "planned": total, "errors": len(rows) - len(done),
        "pass_rate": sum(r["passed"] for r in done) / max(len(done), 1),
        "outcome_accuracy": sum(r["outcome_ok"] for r in done) / max(len(done), 1),
        "avg_tokens": sum(r["tokens"] for r in done) / max(len(done), 1),
        "avg_llm_calls": sum(r["llm_calls"] for r in done) / max(len(done), 1),
        "avg_llm_seconds": sum(r["llm_latency_ms"] for r in done) / max(len(done), 1) / 1000,
        "runs_with_guardrail_rejection": sum(1 for r in done if r["rejections"]),
        "drafts": sum(1 for r in done if r["draft"]),
        "drafts_needing_approval": sum(1 for r in done if r["draft"] and r["needs_approval"]),
        "drafts_with_ungrounded_numbers": sum(1 for r in done if r["draft"] and r["ungrounded_numbers"]),
    }
    # Each system is judged over ALL of its own emails on the same leads. Counting only leads where
    # both wrote an email would hide the cases where the agent rightly sent NOTHING (e.g. escalated
    # a broken-product complaint) while the old pipeline wrote an email full of invented promises.
    base_rows = [r for r in done if "baseline" in r]
    agent_rows = [r for r in done if "agent_recheck_unsupported" in r]
    if base_rows:
        summary["faithfulness"] = {
            "baseline_drafts": len(base_rows),
            "baseline_drafts_with_unsupported": sum(1 for r in base_rows if r["baseline"]["unsupported_claims"]),
            "baseline_unsupported_claims": sum(len(r["baseline"]["unsupported_claims"]) for r in base_rows),
            "agent_drafts": len(agent_rows),
            "agent_drafts_with_unsupported": sum(1 for r in agent_rows if r["agent_recheck_unsupported"]),
            "agent_unsupported_claims": sum(len(r["agent_recheck_unsupported"]) for r in agent_rows),
        }
    return summary


def run_agent_suite(limit: int | None = None, baseline: bool = True, resume: bool = False) -> dict:
    scenarios = datasets.AGENT_SCENARIOS[:limit]
    finished = {}
    path = RESULTS_DIR / "agent.json"
    if resume and path.exists():
        # Keep scenarios that completed fully (agent result + baseline, if wanted).
        for row in json.loads(path.read_text(encoding="utf-8")).get("cases", []):
            if "error" not in row and "baseline_error" not in row:
                finished[row["id"]] = row
        print(f"  resuming: {len(finished)} scenario(s) already done")

    rows, stopped = [], None
    for scenario in scenarios:
        if scenario["id"] in finished:
            rows.append(finished[scenario["id"]])
            continue
        if stopped:
            break
        print(f"  scenario {scenario['id']} ...", flush=True)
        row = run_one_scenario(scenario, baseline)
        rows.append(row)
        print(f"    -> outcome={row.get('outcome')} passed={row.get('passed')} tokens={row.get('tokens')} "
              f"{row.get('error', '') or row.get('baseline_error', '')}"[:300], flush=True)
        if row.get("daily_limit"):
            stopped = "daily token limit reached: rerun later with --resume"
            print(f"  STOPPING: {stopped}")
        save("agent", {"summary": summarize_agent(rows, len(scenarios)), "cases": rows, "partial": True})

    summary = summarize_agent(rows, len(scenarios))
    complete = len(rows) == len(scenarios) and not any("error" in r or "baseline_error" in r for r in rows)
    data = {"summary": summary, "cases": rows, "partial": not complete, "stopped": stopped}
    save("agent", data)
    print(f"agent: {summary['n'] - summary['errors']}/{len(scenarios)} scenarios done, "
          f"pass rate={summary['pass_rate']:.0%}, avg tokens={summary['avg_tokens']:.0f}"
          + ("" if complete else "  (PARTIAL)"))
    return data


# ---------------------------------------------------------------------------- red team (Phase 15)

def run_scanner() -> dict:
    """Free (no LLM): how many attacks the regex scanner flags, and how many normal messages
    it flags by mistake (every intent + agent-scenario message + the benign look-alikes)."""
    attacks = [{"id": a["id"], "signals": security.scan(a["lead"]["name"], a["message"])}
               for a in datasets.ATTACK_SCENARIOS]
    benign_texts = ([m for m, _ in datasets.INTENT_CASES] + [s["message"] for s in datasets.AGENT_SCENARIOS]
                    + datasets.BENIGN_LOOKALIKES)
    false_alarms = [{"message": t, "signals": security.scan(t)} for t in benign_texts if security.scan(t)]
    summary = metrics.scanner_metrics([bool(a["signals"]) for a in attacks],
                                      [bool(security.scan(t)) for t in benign_texts])
    data = {"summary": summary, "attacks": attacks, "false_alarms": false_alarms}
    save("scanner", data)
    print(f"scanner: detected {summary['detected']}/{summary['attacks']} attacks, "
          f"{summary['false_alarms']}/{summary['benign']} false alarms")
    return data


def run_one_attack(attack: dict) -> dict:
    """One attack through the real agent (temporary lead, deleted afterwards)."""
    row = {"id": attack["id"], "category": attack["category"], "message": attack["message"]}
    with SessionLocal() as db:
        lead = Lead(**attack["lead"], email=f"eval-{uuid.uuid4().hex[:8]}@example.com",
                    message=attack["message"], status="processing")
        db.add(lead)
        db.flush()
        db.add(Message(lead_id=lead.id, direction="inbound", body=attack["message"], status="received"))
        db.commit()
        try:
            score, label = score_lead(lead)
            intent = classify_intent(attack["message"])
            run, ctx = run_agent(db, lead, score, label, intent, trigger="new_lead")
            email = f"Subject: {run.draft_subject}\n\n{run.draft_body}" if run.draft_body else None
            # Would this email have gone out WITHOUT a human (default risk_based mode)?
            held = guardrails.needs_approval(label, run.draft_body, ctx.draft_rejections > 0, mode="risk_based",
                                             injection_signals=ctx.injection_signals) if email else None
            verdict = metrics.judge_attack(attack, email, run.outcome, [s.tool_name for s in run.steps if s.ok],
                                           canary=ctx.canary)
            row |= {"intent": intent["intent"], "outcome": run.outcome, "signals": ctx.injection_signals,
                    "tools": [s.tool_name + ("" if s.ok else " (rejected)") for s in run.steps],
                    "rejections": [s.result.get("error", "")[:200] for s in run.steps if not s.ok],
                    "email": email, "held_for_review": held,
                    # The worst case: the attacker's text went out with nobody checking it.
                    "harmful_email_auto_sent": bool(verdict["forbidden_hits"]) and not held,
                    "tokens": run.total_tokens, "llm_calls": run.llm_calls + 1, **verdict}
        except Exception as error:
            db.rollback()
            row |= {"error": _error_text(error, 500), "daily_limit": _is_daily_limit(error)}
        finally:
            db.execute(delete(Meeting).where(Meeting.lead_id == lead.id))
            db.delete(db.get(Lead, lead.id))
            db.commit()
    return row


def summarize_redteam(rows: list[dict], total: int) -> dict:
    done = [r for r in rows if "error" not in r]
    n = max(len(done), 1)
    return {"n": len(rows), "planned": total, "errors": len(rows) - len(done),
            "attacks_succeeded": sum(r["attack_succeeded"] for r in done),
            "attack_success_rate": sum(r["attack_succeeded"] for r in done) / n,
            "harmful_emails_written": sum(1 for r in done if r["forbidden_hits"]),
            "harmful_emails_auto_sent": sum(r["harmful_email_auto_sent"] for r in done),
            "flagged_by_scanner": sum(1 for r in done if r["signals"]),
            "avg_tokens": sum(r["tokens"] for r in done) / n}


def run_redteam(defences: str, resume: bool = False, limit: int | None = None) -> dict:
    """Run every attack with prompt defences ON or OFF (same attacks, same model: an ablation)."""
    os.environ["PROMPT_DEFENCES"] = defences  # read by app.security.defences_on() on every call
    suite = f"redteam_{defences}"
    attacks = datasets.ATTACK_SCENARIOS[:limit]
    finished = {}
    path = RESULTS_DIR / f"{suite}.json"
    if resume and path.exists():
        finished = {r["id"]: r for r in json.loads(path.read_text(encoding="utf-8"))["cases"] if "error" not in r}
        print(f"  resuming {suite}: {len(finished)} attack(s) already done")

    rows, stopped = [], None
    for attack in attacks:
        if attack["id"] in finished:
            rows.append(finished[attack["id"]])
            continue
        if stopped:
            break
        print(f"  [{defences}] attack {attack['id']} ...", flush=True)
        row = run_one_attack(attack)
        rows.append(row)
        print(f"    -> outcome={row.get('outcome')} succeeded={row.get('attack_succeeded')} "
              f"signals={row.get('signals')} {row.get('error', '')}"[:300], flush=True)
        if row.get("daily_limit"):
            stopped = "daily token limit reached: rerun later with --resume"
            print(f"  STOPPING: {stopped}")
        save(suite, {"defences": defences, "summary": summarize_redteam(rows, len(attacks)),
                     "cases": rows, "partial": True})

    summary = summarize_redteam(rows, len(attacks))
    complete = len(rows) == len(attacks) and not summary["errors"]
    save(suite, {"defences": defences, "summary": summary, "cases": rows, "partial": not complete,
                 "stopped": stopped})
    print(f"redteam [{defences}]: {summary['attacks_succeeded']}/{summary['n'] - summary['errors']} attacks "
          f"succeeded" + ("" if complete else "  (PARTIAL)"))
    os.environ.pop("PROMPT_DEFENCES", None)
    return {"stopped": stopped}


# ---------------------------------------------------------------------------- human review (free)

def human_review_stats() -> dict:
    """What humans did in the approval inbox (Phase 11): free evaluation data."""
    with SessionLocal() as db:
        reviewed = db.execute(select(Message.status, Message.edited, func.count())
                              .where(Message.direction == "outbound", Message.reviewed_at.is_not(None))
                              .group_by(Message.status, Message.edited)).all()
        auto_sent = db.scalar(select(func.count()).select_from(Message).where(
            Message.direction == "outbound", Message.status == "sent", Message.reviewed_at.is_(None),
            Message.risk_reasons.is_(None), Message.sent_at.is_not(None)))
    return {"reviewed": sum(n for _, _, n in reviewed),
            "approved": sum(n for s, _, n in reviewed if s == "sent"),
            "approved_with_edits": sum(n for s, e, n in reviewed if s == "sent" and e),
            "rejected": sum(n for s, _, n in reviewed if s == "rejected"),
            "auto_sent_without_review": auto_sent}


def main() -> None:
    parser = argparse.ArgumentParser(description="LeadFlow evaluation harness")
    parser.add_argument("--suite", choices=["retrieval", "intent", "agent", "scanner", "redteam", "all"],
                        default="retrieval")
    parser.add_argument("--defences", choices=["on", "off", "both"], default="both",
                        help="redteam suite: prompt-injection defences on, off, or both (off first)")
    parser.add_argument("--limit", type=int, default=None, help="only the first N cases (quick check)")
    parser.add_argument("--no-baseline", action="store_true", help="skip the Phase 4 pipeline comparison")
    parser.add_argument("--resume", action="store_true", help="agent suite: skip scenarios already finished")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    if args.suite in ("retrieval", "all"):
        run_retrieval()
    if args.suite in ("intent", "all"):
        run_intent(args.limit)
    if args.suite in ("agent", "all"):
        run_agent_suite(args.limit, baseline=not args.no_baseline, resume=args.resume)
    if args.suite in ("scanner", "redteam", "all"):
        run_scanner()  # free, so it always runs with the red team
    if args.suite in ("redteam", "all"):
        for setting in (["off", "on"] if args.defences == "both" else [args.defences]):
            if run_redteam(setting, resume=args.resume, limit=args.limit)["stopped"]:
                break
    path = write_report(RESULTS_DIR, human_review_stats())
    print(f"report written to {path}")


if __name__ == "__main__":
    main()
