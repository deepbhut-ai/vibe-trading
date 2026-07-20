"""Auth route tests."""

from tests.conftest import client  # noqa: F401


def test_register_and_login(client):
    # Register
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "alice@example.com",
            "username": "alice",
            "password": "supersecret",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["email"] == "alice@example.com"
    assert body["username"] == "alice"
    assert "id" in body

    # Login (OAuth2 password form)
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": "alice@example.com", "password": "supersecret"},
    )
    assert resp.status_code == 200
    token = resp.json()
    assert token["token_type"] == "bearer"
    assert token["access_token"]

    # /me with token
    resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token['access_token']}"},
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == "alice@example.com"


def test_login_wrong_password(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "bob@example.com",
            "username": "bob",
            "password": "supersecret",
        },
    )
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": "bob@example.com", "password": "wrong"},
    )
    assert resp.status_code == 401


def test_duplicate_email_rejected(client):
    payload = {
        "email": "dup@example.com",
        "username": "dup1",
        "password": "supersecret",
    }
    client.post("/api/v1/auth/register", json=payload)
    payload["username"] = "dup2"
    resp = client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 409