"""AI route tests (upstream mocked)."""

from unittest.mock import AsyncMock, patch

from tests.conftest import client  # noqa: F401


def _register_and_login(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "ai@example.com", "username": "ai_user", "password": "supersecret"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": "ai@example.com", "password": "supersecret"},
    )
    return resp.json()["access_token"]


def test_ai_run_proxies_upstream(client):
    token = _register_and_login(client)
    fake = AsyncMock(
        return_value={
            "session_id": "sess-123",
            "session": {"session_id": "sess-123", "title": "predict btc"},
            "answer": "BTC is range-bound.",
            "messages": [],
        }
    )
    with patch("app.routers.ai.vibe_trading_client.run_prompt", fake):
        resp = client.post(
            "/api/v1/ai/run",
            headers={"Authorization": f"Bearer {token}"},
            json={"prompt": "predict btc"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] == "sess-123"
    assert "BTC" in body["answer"]
    fake.assert_awaited_once()


def test_ai_run_requires_auth(client):
    resp = client.post("/api/v1/ai/run", json={"prompt": "predict btc"})
    assert resp.status_code == 401


def test_ai_health_requires_auth(client):
    resp = client.get("/api/v1/ai/health")
    assert resp.status_code == 401