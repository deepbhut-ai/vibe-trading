"""HTTP client that proxies requests to the upstream vibe-trading server.

The vibe-trading server (started with `vibe-trading serve`) exposes a
session-based agent API. The real flow is:

    1. POST /sessions                       -> create a session
    2. POST /sessions/{id}/messages         -> send a natural-language prompt
    3. GET  /sessions/{id}/events           -> SSE stream of agent events
    4. GET  /sessions/{id}/messages         -> fetch the final messages
    5. POST /sessions/{id}/cancel           -> cancel an in-flight run
    6. POST /sessions/{id}/messages/stream  -> send + stream in one request

This client wraps those endpoints so the gateway's /ai routes can drive the
upstream agent without knowing those details.

All requests include automatic retry with backoff for transient failures
(connection refused, timeout, 5xx) to reduce Bad Gateway errors.
"""

import asyncio
import logging
from typing import Any, AsyncIterator, Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# Retry config
_MAX_RETRIES = 3
_RETRY_BACKOFF = [1, 2, 4]  # seconds between retries
_RETRYABLE_EXCEPTIONS = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx.RemoteProtocolError,
)


class VibeTradingClient:
    """Thin async wrapper around the vibe-trading FastAPI server."""

    def __init__(
        self,
        base_url: str = str(settings.VIBE_TRADING_BASE_URL),
        api_key: str = settings.VIBE_TRADING_API_KEY,
        timeout: float = float(settings.VIBE_TRADING_TIMEOUT_SECONDS),
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._headers: dict[str, str] = {}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"

    async def _request_with_retry(
        self,
        method: str,
        url: str,
        **kwargs: Any,
    ) -> httpx.Response:
        """Execute an HTTP request with automatic retry on transient failures."""
        last_exc: Exception | None = None
        for attempt in range(_MAX_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.request(method, url, headers=self._headers, **kwargs)
                    # Retry on 5xx server errors
                    if resp.status_code >= 500 and attempt < _MAX_RETRIES - 1:
                        wait = _RETRY_BACKOFF[min(attempt, len(_RETRY_BACKOFF) - 1)]
                        logger.warning(
                            "Upstream returned %d (attempt %d/%d), retrying in %ds...",
                            resp.status_code, attempt + 1, _MAX_RETRIES, wait,
                        )
                        await asyncio.sleep(wait)
                        continue
                    resp.raise_for_status()
                    return resp
            except _RETRYABLE_EXCEPTIONS as exc:
                last_exc = exc
                if attempt < _MAX_RETRIES - 1:
                    wait = _RETRY_BACKOFF[min(attempt, len(_RETRY_BACKOFF) - 1)]
                    logger.warning(
                        "Upstream connection failed (attempt %d/%d): %s, retrying in %ds...",
                        attempt + 1, _MAX_RETRIES, exc, wait,
                    )
                    await asyncio.sleep(wait)
                else:
                    raise
        # Should not reach here, but just in case
        if last_exc:
            raise last_exc
        raise httpx.ConnectError("Max retries exceeded")

    # ------------------------------------------------------------------ helpers
    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}"

    # ------------------------------------------------------------------ health
    async def health(self) -> dict[str, Any]:
        resp = await self._request_with_retry("GET", self._url("/health"))
        return resp.json()

    # ----------------------------------------------------------- sessions
    async def create_session(self, title: str = "") -> dict[str, Any]:
        """Create a new vibe-trading session. Returns the SessionResponse dict."""
        resp = await self._request_with_retry(
            "POST", self._url("/sessions"), json={"title": title}
        )
        return resp.json()

    async def list_sessions(self) -> list[dict[str, Any]]:
        resp = await self._request_with_retry("GET", self._url("/sessions"))
        return resp.json()

    async def get_session(self, session_id: str) -> dict[str, Any]:
        resp = await self._request_with_retry("GET", self._url(f"/sessions/{session_id}"))
        return resp.json()

    async def delete_session(self, session_id: str) -> None:
        await self._request_with_retry("DELETE", self._url(f"/sessions/{session_id}"))

    # ----------------------------------------------------------- messages
    async def send_message(self, session_id: str, content: str) -> dict[str, Any]:
        """Send a natural-language prompt to a session and start the agent loop."""
        resp = await self._request_with_retry(
            "POST", self._url(f"/sessions/{session_id}/messages"), json={"content": content}
        )
        return resp.json()

    async def list_messages(self, session_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Fetch stored messages for a session (use to read the final answer)."""
        resp = await self._request_with_retry(
            "GET", self._url(f"/sessions/{session_id}/messages"), params={"limit": limit}
        )
        return resp.json()

    async def cancel_session(self, session_id: str) -> dict[str, Any]:
        resp = await self._request_with_retry("POST", self._url(f"/sessions/{session_id}/cancel"))
        return resp.json()

    # ----------------------------------------------------------- events (SSE)
    async def stream_events(
        self,
        session_id: str,
        last_event_id: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Stream SSE events for a session (agent progress + final answer).

        Retries on connection failure up to _MAX_RETRIES times.
        """
        params: dict[str, str] = {}
        if last_event_id:
            params["Last-Event-ID"] = last_event_id
        stream_headers = {**self._headers, "Accept": "text/event-stream"}

        for attempt in range(_MAX_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    async with client.stream(
                        "GET",
                        self._url(f"/sessions/{session_id}/events"),
                        params=params,
                        headers=stream_headers,
                    ) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            yield line
                        return  # stream completed successfully
            except _RETRYABLE_EXCEPTIONS as exc:
                if attempt < _MAX_RETRIES - 1:
                    wait = _RETRY_BACKOFF[min(attempt, len(_RETRY_BACKOFF) - 1)]
                    logger.warning(
                        "SSE stream failed (attempt %d/%d): %s, reconnecting in %ds...",
                        attempt + 1, _MAX_RETRIES, exc, wait,
                    )
                    await asyncio.sleep(wait)
                else:
                    raise

    # ----------------------------------------------------------- combined stream
    async def send_message_stream(
        self,
        session_id: str,
        content: str,
    ) -> AsyncIterator[str]:
        """Send a message AND stream the agent events in one request.

        Uses the upstream POST /sessions/{id}/messages/stream endpoint.
        Falls back to two-step (send + stream_events) if the combined endpoint
        is not available (404/405).
        """
        stream_headers = {**self._headers, "Accept": "text/event-stream"}
        url = self._url(f"/sessions/{session_id}/messages/stream")

        for attempt in range(_MAX_RETRIES):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    async with client.stream(
                        "POST",
                        url,
                        json={"content": content},
                        headers=stream_headers,
                    ) as resp:
                        if resp.status_code in (404, 405):
                            # Combined endpoint not available — fall back
                            logger.info(
                                "Combined stream endpoint not available (status %d), "
                                "falling back to two-step send + stream.",
                                resp.status_code,
                            )
                            await self.send_message(session_id, content)
                            async for line in self.stream_events(session_id):
                                yield line
                            return
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            yield line
                        return
            except _RETRYABLE_EXCEPTIONS as exc:
                if attempt < _MAX_RETRIES - 1:
                    wait = _RETRY_BACKOFF[min(attempt, len(_RETRY_BACKOFF) - 1)]
                    logger.warning(
                        "Combined stream failed (attempt %d/%d): %s, retrying in %ds...",
                        attempt + 1, _MAX_RETRIES, exc, wait,
                    )
                    await asyncio.sleep(wait)
                else:
                    raise

    # ----------------------------------------------------------- high-level
    async def run_prompt(
        self,
        prompt: str,
        session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """One-shot helper: create (or reuse) a session, send the prompt,
        and return the session + the latest assistant message (if any)."""
        if not session_id:
            session = await self.create_session(title=prompt[:60])
            session_id = session["session_id"]
        else:
            session = await self.get_session(session_id)

        await self.send_message(session_id, prompt)
        messages = await self.list_messages(session_id, limit=50)

        # Find the latest assistant message.
        answer = ""
        for msg in reversed(messages):
            if msg.get("role") == "assistant" and msg.get("content"):
                answer = msg["content"]
                break

        return {
            "session_id": session_id,
            "session": session,
            "answer": answer,
            "messages": messages,
        }


# Module-level singleton for convenience.
vibe_trading_client = VibeTradingClient()