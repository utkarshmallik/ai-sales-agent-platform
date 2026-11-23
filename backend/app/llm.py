"""The ONLY place in the project that talks to an LLM.

It uses the "OpenAI-compatible" chat completions format, which Groq, OpenAI and Gemini all
accept. To switch provider, change LLM_BASE_URL / LLM_MODEL / LLM_API_KEY in .env; no code changes.
"""

import logging
import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

log = logging.getLogger(__name__)

BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
# The brief named llama-3.3-70b-versatile, but Groq has retired it (404 model_not_found),
# so the default is gpt-oss-120b. Any model can be chosen with LLM_MODEL in .env.
MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
TIMEOUT_SECONDS = 30
TEMPERATURE = 0.2  # low = more predictable, factual answers (we want facts, not creativity)
MAX_RATE_LIMIT_WAITS = 3  # free tiers have low tokens-per-minute limits; a queue can afford to wait


class LLMError(Exception):
    """Raised when the LLM still fails after the retry."""


def _api_key() -> str:
    # Read at call time (not import time) so the app can start even before a key is set.
    key = os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY")
    if not key:
        raise LLMError("No API key: set GROQ_API_KEY (or LLM_API_KEY) in .env")
    return key


def chat(system: str, user: str, json_mode: bool = False) -> tuple[str, int]:
    """Send one system + user message to the LLM.
    Returns (reply_text, latency_ms of the successful call).
    Retries once on network/server errors; waits and retries on rate limits (429)."""
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},  # rules / role for the model
            {"role": "user", "content": user},      # the actual task
        ],
        "temperature": TEMPERATURE,
    }
    if json_mode:
        # Asks the provider to guarantee the reply is a valid JSON object.
        payload["response_format"] = {"type": "json_object"}

    headers = {"Authorization": f"Bearer {_api_key()}"}
    errors_retried = 0    # real errors (network, 5xx): retried ONCE
    rate_limit_waits = 0  # 429 "slow down": not a real error, wait and try again up to 3 times
    while True:
        start = time.perf_counter()
        status = None  # stays None if the request never got a response (network error)
        try:
            response = httpx.post(
                f"{BASE_URL}/chat/completions",
                json=payload, headers=headers, timeout=TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as error:
            last_error = str(error)
        else:
            if response.status_code == 200:
                text = response.json()["choices"][0]["message"]["content"] or ""
                latency_ms = int((time.perf_counter() - start) * 1000)
                return text, latency_ms
            status = response.status_code
            # Include the provider's own explanation (e.g. "model does not exist").
            last_error = f"HTTP {status}: {response.text[:300]}"

        # 429 = rate limit: wait as long as the provider asks (Retry-After) plus a small margin.
        if status == 429 and rate_limit_waits < MAX_RATE_LIMIT_WAITS:
            rate_limit_waits += 1
            wait = _retry_after_seconds(response) + 0.5
            log.info("Rate limited, waiting %.1f s (%d/%d)", wait, rate_limit_waits, MAX_RATE_LIMIT_WAITS)
            time.sleep(wait)
            continue

        # Network error or 5xx (provider problem): one retry may work.
        # Other 4xx (bad key, unknown model, bad request) would just fail again.
        if (status is None or status >= 500) and errors_retried == 0:
            errors_retried += 1
            log.warning("LLM call failed, retrying once: %s", last_error)
            time.sleep(1)
            continue

        raise LLMError(f"LLM call failed: {last_error}")


def _retry_after_seconds(response: httpx.Response) -> float:
    """Seconds the provider asked us to wait (Retry-After header), capped at 20; 5 if missing."""
    try:
        return min(float(response.headers.get("retry-after", 5)), 20)
    except ValueError:
        return 5.0
