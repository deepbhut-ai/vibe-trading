"""User route tests."""

from tests.conftest import client  # noqa: F401


def _register_and_login(client, email="user@example.com", username="user"):
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "username": username, "password": "supersecret"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": "supersecret"},
    )
    return resp.json()["access_token"]


def test_read_me(client):
    token = _register_and_login(client)
    resp = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["username"] == "user"


def test_update_me(client):
    token = _register_and_login(client)
    resp = client.patch(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
        json={"full_name": "Test User"},
    )
    assert resp.status_code == 200
    assert resp.json()["full_name"] == "Test User"


def test_delete_me(client):
    token = _register_and_login(client)
    resp = client.delete("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 204
    # Subsequent /me should 401 (user gone)
    resp = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401


def test_list_users_requires_superuser(client):
    token = _register_and_login(client)
    resp = client.get("/api/v1/users", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403