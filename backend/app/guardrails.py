"""Guardrails that decide whether an email is TRUE and whether it may go out WITHOUT a human.

1. fact_check(): an LLM-as-judge compares every claim about LeadFlow in a draft with the exact
   sources the agent used (doc chunks + tool results). The number check in tools.py runs first
   because it is free; this catches what numbers can't ("up to 4 people can join",
   "a $30 difference", invented features or settings menus).
2. needs_approval(): plain-code risk rules (no LLM) for the approval inbox.
"""

import json
import logging
import os
import re
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from app.llm import LLMError, complete, is_invalid_json_error

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------- fact check

JUDGE_SYSTEM = """You are a strict fact checker for sales emails written by LeadFlow CRM.
You get SOURCES (product documentation excerpts and tool results) and a DRAFT email.

Find every claim in the DRAFT about LeadFlow: prices, discounts, limits, numbers, features, integrations, policies, what is included, who/how many can join, how something works, settings or steps, dates/times of meetings.
A claim is SUPPORTED only if the SOURCES state it (same meaning; wording may differ). A claim calculated or inferred from the sources (e.g. a price difference, a discounted price) is NOT supported.

Not claims (ignore them): greetings, thanks, sign-offs, offers to help, questions to the lead, "the team will follow up", and restating what the lead told us.

Reply with ONLY JSON: {"unsupported_claims": ["<short quote from the draft>", ...]}
Use an empty list if every claim is supported."""


class JudgeVerdict(BaseModel):
    # Required on purpose (no default): a reply WITHOUT this key must not count as "all fine".
    unsupported_claims: list[str]


@dataclass
class FactCheckResult:
    ok: bool
    unsupported_claims: list[str]
    tokens: int
    latency_ms: int


def judge(sources: list[str], draft: str) -> FactCheckResult:
    """Ask the judge model. Tests replace this function so they never call the real API."""
    user = ("SOURCES:\n" + "\n\n".join(f"[{i + 1}] {s}" for i, s in enumerate(sources))
            + f"\n\nDRAFT:\n{draft}")
    try:
        reply = complete([{"role": "system", "content": JUDGE_SYSTEM},
                          {"role": "user", "content": user}], json_mode=True)
    except LLMError as error:
        if not is_invalid_json_error(error):
            raise
        # The draft hijacked the judge (it wrote text, not JSON): fail CLOSED, like invalid JSON.
        return FactCheckResult(False, ["(fact check could not be completed)"], 0, 0)
    try:
        verdict = JudgeVerdict.model_validate(json.loads(reply.text))
    except (json.JSONDecodeError, ValidationError):
        # A judge that can't answer must not wave the email through: fail CLOSED.
        log.warning("Fact-check judge returned invalid JSON: %r", reply.text[:200])
        return FactCheckResult(False, ["(fact check could not be completed)"], reply.tokens, reply.latency_ms)
    claims = [c.strip() for c in verdict.unsupported_claims if c.strip()]
    return FactCheckResult(not claims, claims, reply.tokens, reply.latency_ms)


def fact_check(sources: list[str], subject: str, body: str) -> FactCheckResult:
    return judge(sources, f"Subject: {subject}\n\n{body}")


# ---------------------------------------------------------------------------- approval policy

# review_all = a human approves every email; full_auto = never; risk_based = only risky ones.
AUTONOMY_MODES = ("review_all", "risk_based", "full_auto")
PRICE_RE = re.compile(r"[$₹€£]\s?\d|\b\d[\d,.]*\s?(?:USD|INR|dollars|rupees)\b|\b\d+\s?%", re.IGNORECASE)


def autonomy_mode() -> str:
    mode = os.getenv("AGENT_AUTONOMY", "risk_based")
    return mode if mode in AUTONOMY_MODES else "risk_based"


def needs_approval(score_label: str | None, body: str, was_corrected: bool,
                   mode: str | None = None, injection_signals: list[str] | None = None) -> list[str]:
    """Reasons this email needs a human before sending. Empty list = send automatically.
    Plain rules: predictable, explainable, free (no LLM)."""
    mode = mode or autonomy_mode()
    # Phase 15: security beats autonomy. If the lead's text looked like an attack on the agent,
    # a human checks the email in EVERY mode, full_auto included.
    reasons = [f"possible prompt injection ({', '.join(injection_signals)})"] if injection_signals else []
    if mode == "full_auto":
        return reasons
    if mode == "review_all":
        return ["review_all mode: every email is reviewed"] + reasons
    if score_label == "hot":
        reasons.append("hot lead: high value, a human should check")
    if PRICE_RE.search(body):
        reasons.append("quotes prices or discounts")
    if was_corrected:
        reasons.append("guardrails rejected an earlier draft in this run")
    return reasons
