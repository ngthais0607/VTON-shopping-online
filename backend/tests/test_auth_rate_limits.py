import time
from uuid import uuid4

import jwt
import pytest

from app.core.rate_limiter import limiter
from app.core.security import hash_password
from app.features.users.model import User
from app.features.users.router import router


@pytest.mark.parametrize(
    "path", ["/api/v1/users/login", "/api/v1/users/register", "/api/v1/users/refresh"]
)
def test_auth_routes_have_explicit_rate_limits(path):
    route = next(
        route
        for route in router.routes
        if route.path == path and "POST" in route.methods
    )
    key = f"{route.endpoint.__module__}.{route.endpoint.__name__}"
    assert limiter._route_limits.get(key), f"{path} has no explicit rate limit"


def test_refresh_rate_limit_is_thirty_per_minute(client):
    limiter.reset()
    try:
        for _ in range(30):
            assert client.post("/api/v1/users/refresh").status_code == 401
        assert client.post("/api/v1/users/refresh").status_code == 429
    finally:
        limiter.reset()


def _sign_in(client, db_session, username):
    db_session.add(
        User(
            username=username,
            email=f"{username}@example.test",
            password_hash=hash_password("Valid123!"),
        )
    )
    db_session.commit()
    login = client.post(
        "/api/v1/users/login", json={"identifier": username, "password": "Valid123!"}
    )
    return login.cookies["refresh_token"]


def _refresh(client, token=None):
    client.cookies.clear()
    headers = {"Cookie": f"refresh_token={token}"} if token else {}
    return client.post("/api/v1/users/refresh", headers=headers)


def test_refresh_budget_belongs_to_the_session_behind_a_shared_address(
    client, db_session
):
    # Every page load refreshes the session, and an office router or a Docker host
    # shows all its visitors to the API as one address.
    limiter.reset()
    try:
        token = _sign_in(client, db_session, "first")
        neighbour = _sign_in(client, db_session, "neighbour")
        anonymous = [_refresh(client).status_code for _ in range(31)]
        assert anonymous == [401] * 30 + [429]

        for _ in range(30):
            response = _refresh(client, token)
            assert response.status_code == 200
            token = response.cookies["refresh_token"]
        assert _refresh(client, token).status_code == 429
        assert _refresh(client, neighbour).status_code == 200
    finally:
        limiter.reset()


def test_forged_refresh_tokens_share_the_budget_of_the_address(client):
    limiter.reset()
    try:
        codes = []
        for _ in range(31):
            claims = {
                "sub": "1",
                "type": "refresh",
                "version": 0,
                "sid": uuid4().hex,
                "exp": int(time.time()) + 600,
            }
            forged = jwt.encode(claims, "not the key of this shop " * 2, "HS256")
            codes.append(_refresh(client, forged).status_code)
        assert codes == [401] * 30 + [429]
    finally:
        limiter.reset()


def test_login_identifier_budget_is_independent_behind_nat(client):
    limiter.reset()
    try:
        for _ in range(5):
            assert (
                client.post(
                    "/api/v1/users/login",
                    json={"identifier": "one@example.test", "password": "wrong"},
                ).status_code
                == 401
            )
        assert (
            client.post(
                "/api/v1/users/login",
                json={"identifier": " ONE@example.test ", "password": "wrong"},
            ).status_code
            == 429
        )
        assert (
            client.post(
                "/api/v1/users/login",
                json={"identifier": "two@example.test", "password": "wrong"},
            ).status_code
            == 401
        )
    finally:
        limiter.reset()


def test_login_still_limits_identifier_spraying_by_ip(client, monkeypatch):
    from app.core.errors import AuthenticationError
    from app.features.users import service

    def reject(*args, **kwargs):
        raise AuthenticationError("Invalid credentials", code="invalid_credentials")

    monkeypatch.setattr(service, "login_user", reject)
    limiter.reset()
    try:
        for index in range(60):
            response = client.post(
                "/api/v1/users/login",
                json={"identifier": f"spray{index}@example.test", "password": "wrong"},
            )
            assert response.status_code == 401
        assert (
            client.post(
                "/api/v1/users/login",
                json={"identifier": "next@example.test", "password": "wrong"},
            ).status_code
            == 429
        )
    finally:
        limiter.reset()
