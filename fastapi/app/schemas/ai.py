"""AI / vibe-trading request and response schemas."""

from typing import Any

from pydantic import BaseModel, Field


class AIPromptRequest(BaseModel):
    """A natural-language research prompt to send to the vibe-trading agent."""

    prompt: str = Field(..., min_length=1, max_length=8000)
    session_id: str | None = Field(
        default=None,
        description="Optional existing vibe-trading session id to continue.",
    )


class AITaskResponse(BaseModel):
    """Synchronous (non-streaming) result of an agent run."""

    session_id: str | None
    run_id: str | None
    answer: str
    artifacts: list[dict[str, Any]] = Field(default_factory=list)


class AIStreamChunk(BaseModel):
    """One SSE chunk forwarded from the vibe-trading upstream."""

    event: str
    data: dict[str, Any]