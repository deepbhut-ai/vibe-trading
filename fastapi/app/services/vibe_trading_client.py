"""HTTP client that proxies requests to the upstream vibe-trading server.

The vibe-trading server (started with `vibe-trading serve`) exposes a
session-based agent API. The real flow is:

    1. POST /sessions                       -> create a session
    2. POST /sessions/{id}/messages         -> send a natural-language prompt
    3. GET  /sessions/{id}/events           -> SSE stream of agent events
    4. GET  /sessions/{id}/messages         -> fetch the final messages
    5. POST /sessions/{id}/cancel           -> cancel an in-flight run

This client wraps those endpoints so the gateway's /ai routes can drive the
upstream agent without knowing those details.
"""

from typing import Any, AsyncIterator, Optional

import httpx

from app.config import settings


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

    # ------------------------------------------------------------------ helpers
    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}"

    # ------------------------------------------------------------------ health
    async def health(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.get(self._url("/health"), headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    # ----------------------------------------------------------- sessions
    async def create_session(self, title: str = "") -> dict[str, Any]:
        """Create a new vibe-trading session. Returns the SessionResponse dict."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                self._url("/sessions"),
                json={"title": title},
                headers=self._headers,
            )
            resp.raise_for_status()
            return resp.json()

    async def list_sessions(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.get(self._url("/sessions"), headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    async def get_session(self, session_id: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.get(
                self._url(f"/sessions/{session_id}"),
                headers=self._headers,
            )
            resp.raise_for_status()
            return resp.json()

    async def delete_session(self, session_id: str) -> None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.delete(
                self._url(f"/sessions/{session_id}"),
                headers=self._headers,
            )
            resp.raise_for_status()

    # ----------------------------------------------------------- messages
    async def send_message(self, session_id: str, content: str) -> dict[str, Any]:
        """Send a natural-language prompt to a session and start the agent loop."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                self._url(f"/sessions/{session_id}/messages"),
                json={"content": content},
                headers=self._headers,
            )
            resp.raise_for_status()
            return resp.json()

    async def list_messages(self, session_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Fetch stored messages for a session (use to read the final answer)."""
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.get(
                self._url(f"/sessions/{session_id}/messages"),
                params={"limit": limit},
                headers=self._headers,
            )
            resp.raise_for_status()
            return resp.json()

    async def cancel_session(self, session_id: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                self._url(f"/sessions/{session_id}/cancel"),
                headers=self._headers,
            )
            resp.raise_for_status()
            return resp.json()

    # ----------------------------------------------------------- events (SSE)
    async def stream_events(
        self,
        session_id: str,
        last_event_id: Optional[str] = None,
    ) -> AsyncIterator[bytes]:
        """Stream SSE events for a session (agent progress + final answer)."""
        params: dict[str, str] = {}
        if last_event_id:
            params["Last-Event-ID"] = last_event_id
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            async with client.stream(
                "GET",
                self._url(f"/sessions/{session_id}/events"),
                params=params,
                headers={**self._headers, "Accept": "text/event-stream"},
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    yield line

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