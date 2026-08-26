"""AI routes: proxy natural-language prompts to the vibe-trading server.

The vibe-trading upstream is session-based, so the /ai routes expose both a
one-shot helper and the underlying session primitives:

    POST /ai/run            one-shot: create/reuse session, send prompt, return answer
    POST /ai/run/stream     one-shot streaming: create/reuse session, send prompt, stream SSE
    GET  /ai/sessions       list upstream sessions
    POST /ai/sessions       create an upstream session
    GET  /ai/sessions/{id}  get an upstream session
    DELETE /ai/sessions/{id} delete an upstream session
    POST /ai/sessions/{id}/messages   send a prompt to a session
    GET  /ai/sessions/{id}/messages   list messages (read the final answer)
    GET  /ai/sessions/{id}/events     SSE stream for a session
    POST /ai/sessions/{id}/cancel     cancel an in-flight run

Streaming routes auto-close after `attempt.completed` or `attempt.failed` and
forward ONLY that terminal event to the client. All intermediate events
(text_delta, tool_call, tool_progress, tool_result, thinking_done, heartbeat,
llm_usage, etc.) are dropped. The client receives exactly 1 event with the
full final answer in `attempt.completed.summary`, then the stream closes.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.models.user import User
from app.schemas.ai import AIPromptRequest, AITaskResponse
from app.services.vibe_trading_client import vibe_trading_client
from app.utils.deps import get_current_user

router = APIRouter(prefix="/ai", tags=["ai"])


# ---------------------------------------------------------------------------
# SSE stream helpers
# ---------------------------------------------------------------------------
# Upstream event types that mark the end of a run. When either is seen, the
# gateway closes the stream so the client doesn't sit on endless heartbeats.
_TERMINAL_EVENTS = {"attempt.completed", "attempt.failed"}

# Forward ALL events to the client so they get live streaming (text_delta,
# tool_call, tool_result, thinking_done, etc.) instead of just the final
# answer.  Only noisy keepalive heartbeats are dropped.
_DROPPED_EVENTS = {"heartbeat"}

# Events that are forwarded: everything except dropped events.
# (computed dynamically in the filter loop below)


def _event_type_from_line(line: str) -> str | None:
    """Return the event type if `line` is an `event: <type>` header, else None."""
    if line.startswith("event: "):
        return line[len("event: "):].strip()
    return None


async def _filtered_event_stream(session_id: str) -> Any:
    """Forward upstream SSE events, dropping only heartbeats and stopping after terminal events.

    Behavior:
      - Each SSE event block is buffered until the terminating blank line.
      - ALL events are forwarded to the client EXCEPT heartbeats (noisy
        keepalives).  This includes text_delta, tool_call, tool_result,
        thinking_done, llm_usage, attempt.completed, attempt.failed, etc.
      - After yielding a terminal event (attempt.completed / attempt.failed),
        the generator returns, closing the stream.

    The client receives a live stream of all meaningful agent events and
    can render the answer typing in real-time, show tool calls, etc.
    """
    buffer: list[str] = []
    current_event_type: str | None = None
    async for line in vibe_trading_client.stream_events(session_id):
        if line == "":
            # End of an SSE event block.
            is_terminal = current_event_type in _TERMINAL_EVENTS
            is_dropped = current_event_type in _DROPPED_EVENTS
            if not is_dropped and buffer:
                for buffered_line in buffer:
                    yield f"{buffered_line}\n"
                yield "\n"  # the blank line that terminates the block
            buffer = []
            current_event_type = None
            if is_terminal:
                return
            continue

        # Track the event type from the `event:` header line.
        if line.startswith("event: "):
            current_event_type = _event_type_from_line(line)

        # Buffer every line; we decide whether to forward at block end.
        buffer.append(line)


# ---------------------------------------------------------------------------
# Lightweight request bodies for the session primitives
# ---------------------------------------------------------------------------
class CreateSessionRequest(BaseModel):
    title: str = Field("", max_length=200)


class SendMessageBody(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)


# ---------------------------------------------------------------------------
# Upstream health
# ---------------------------------------------------------------------------
@router.get("/health")
async def ai_health(_: User = Depends(get_current_user)) -> dict[str, Any]:
    """Check the upstream vibe-trading server health."""
    try:
        return await vibe_trading_client.health()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"vibe-trading upstream unreachable: {exc}",
        ) from exc


# ---------------------------------------------------------------------------
# One-shot helpers
# ---------------------------------------------------------------------------
@router.post("/run", response_model=AITaskResponse)
async def ai_run(
    payload: AIPromptRequest,
    _: User = Depends(get_current_user),
) -> AITaskResponse:
    """One-shot: create/reuse a session, send the prompt, return the final answer."""
    try:
        result = await vibe_trading_client.run_prompt(
            prompt=payload.prompt,
            session_id=payload.session_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"vibe-trading run failed: {exc}",
        ) from exc

    return AITaskResponse(
        session_id=result.get("session_id"),
        run_id=None,
        answer=result.get("answer") or "",
        artifacts=[],
    )


@router.post("/run/stream")
async def ai_run_stream(
    payload: AIPromptRequest,
    _: User = Depends(get_current_user),
) -> StreamingResponse:
    """One-shot streaming: create/reuse a session, send the prompt, stream SSE.

    Uses the combined /messages/stream endpoint when possible (send + stream
    in one request) to avoid race conditions and Bad Gateway errors. Falls
    back to two-step (send + events) if the combined endpoint is unavailable.
    """
    try:
        if payload.session_id:
            await vibe_trading_client.get_session(payload.session_id)
            session_id = payload.session_id
        else:
            session = await vibe_trading_client.create_session(title=payload.prompt[:60])
            session_id = session["session_id"]
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"vibe-trading session setup failed: {exc}",
        ) from exc

    async def event_generator():
        try:
            async for chunk in _filtered_event_stream_from_combined(session_id, payload.prompt):
                yield chunk
        except Exception as exc:  # noqa: BLE001
            yield f"event: error\ndata: {exc}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _filtered_event_stream_from_combined(session_id: str, prompt: str) -> Any:
    """Stream events from the combined send+stream endpoint with filtering.

    Uses vibe_trading_client.send_message_stream() which calls the upstream
    POST /sessions/{id}/messages/stream endpoint. Falls back to two-step
    automatically if the combined endpoint is not available.
    """
    buffer: list[str] = []
    current_event_type: str | None = None
    async for line in vibe_trading_client.send_message_stream(session_id, prompt):
        if line == "":
            # End of an SSE event block.
            is_terminal = current_event_type in _TERMINAL_EVENTS
            is_dropped = current_event_type in _DROPPED_EVENTS
            if not is_dropped and buffer:
                for buffered_line in buffer:
                    yield f"{buffered_line}\n"
                yield "\n"  # the blank line that terminates the block
            buffer = []
            current_event_type = None
            if is_terminal:
                return
            continue

        # Track the event type from the `event:` header line.
        if line.startswith("event: "):
            current_event_type = _event_type_from_line(line)

        # Buffer every line; we decide whether to forward at block end.
        buffer.append(line)


# ---------------------------------------------------------------------------
# Session primitives (pass-through to the upstream)
# ---------------------------------------------------------------------------
@router.get("/sessions")
async def list_sessions(_: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    try:
        return await vibe_trading_client.list_sessions()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(
    body: CreateSessionRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await vibe_trading_client.create_session(title=body.title)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await vibe_trading_client.get_session(session_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: str,
    _: User = Depends(get_current_user),
) -> None:
    try:
        await vibe_trading_client.delete_session(session_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/messages")
async def send_message(
    session_id: str,
    body: SendMessageBody,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await vibe_trading_client.send_message(session_id, body.content)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/messages/stream")
async def send_message_stream(
    session_id: str,
    body: SendMessageBody,
    _: User = Depends(get_current_user),
) -> StreamingResponse:
    """Send a message AND stream the agent events in one request.

    This is the combined endpoint that matches the URL pattern:
        POST /ai/sessions/{session_id}/messages/stream

    It sends the prompt and streams the SSE response in a single request,
    avoiding the race condition that causes Bad Gateway errors.
    """
    async def event_generator():
        try:
            buffer: list[str] = []
            current_event_type: str | None = None
            async for line in vibe_trading_client.send_message_stream(session_id, body.content):
                if line == "":
                    is_terminal = current_event_type in _TERMINAL_EVENTS
                    is_dropped = current_event_type in _DROPPED_EVENTS
                    if not is_dropped and buffer:
                        for buffered_line in buffer:
                            yield f"{buffered_line}\n"
                        yield "\n"
                    buffer = []
                    current_event_type = None
                    if is_terminal:
                        return
                    continue
                if line.startswith("event: "):
                    current_event_type = _event_type_from_line(line)
                buffer.append(line)
        except Exception as exc:  # noqa: BLE001
            yield f"event: error\ndata: {exc}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions/{session_id}/messages")
async def list_messages(
    session_id: str,
    limit: int = 100,
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    try:
        return await vibe_trading_client.list_messages(session_id, limit=limit)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/events")
async def session_events(
    session_id: str,
    _: User = Depends(get_current_user),
) -> StreamingResponse:
    """Forward the upstream SSE event stream for a session.

    Only the terminal event (attempt.completed or attempt.failed) is forwarded;
    all intermediate events are dropped. The stream auto-closes after it.
    """
    async def event_generator():
        try:
            async for chunk in _filtered_event_stream(session_id):
                yield chunk
        except Exception as exc:  # noqa: BLE001
            yield f"event: error\ndata: {exc}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/sessions/{session_id}/cancel")
async def cancel_session(
    session_id: str,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await vibe_trading_client.cancel_session(session_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc