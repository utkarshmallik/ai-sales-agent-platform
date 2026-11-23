"""Pydantic models: the exact shape of data going into and out of the API.
FastAPI uses them to validate input, convert output to JSON, and draw the /docs page."""

from typing import Literal

from pydantic import BaseModel, Field

# The only labels the LLM is allowed to return.
Intent = Literal["pricing", "demo_request", "support", "not_interested", "spam"]


class IngestResponse(BaseModel):
    docs: int    # how many markdown files were read
    chunks: int  # how many chunks were stored


class ChunkResult(BaseModel):
    id: int
    doc_name: str
    chunk_text: str
    distance: float  # cosine distance to the query: smaller = more relevant


class IntentResult(BaseModel):
    """Validates the LLM's intent JSON. Anything else (wrong label, confidence 1.7,
    missing field) raises a ValidationError, so bad LLM output never reaches the DB."""
    intent: Intent
    confidence: float = Field(ge=0, le=1)  # ge/le = greater-or-equal / less-or-equal
    reason: str
