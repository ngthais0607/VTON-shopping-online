"""Usernames: made for the customer at sign-up, and never mistaken for an email."""

import re

import pytest

from app import cli
from app.core.security import create_access_token, hash_password
from app.features.users.model import User

USERS = "/api/v1/users"
PASSWORD = "StrongPassword123!"


def _register(client, email, **fields):
    return client.post(
        f"{USERS}/register", json={"email": email, "password": PASSWORD, **fields}
    )


def _login(client, identifier):
    return client.post(
        f"{USERS}/login", json={"identifier": identifier, "password": PASSWORD}
    )


def _user(db_session, username, email) -> User:
    user = User(
        username=username,
        email=email,
        password_hash=hash_password(PASSWORD),
        role="customer",
    )
    db_session.add(user)
    db_session.commit()
    return user


def _bearer(user) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}


@pytest.mark.parametrize(
    ("email", "username"),
    [
        ("mai.tran@example.com", "mai.tran"),
        ("an@example.com", "an"),
        ("mai+shop@example.com", "maishop"),
        ("+++@example.com", "user"),
        ("a" * 200 + "@example.com", "a" * 90),
    ],
)
def test_sign_up_without_a_username_takes_it_from_the_email(client, email, username):
    response = _register(client, email)

    assert response.status_code == 201, response.json()
    assert response.json()["username"] == username


def test_same_name_at_another_mail_provider_can_still_sign_up(client):
    first = _register(client, "mai@example.com")
    second = _register(client, "mai@example.org")

    assert first.json()["username"] == "mai"
    assert second.status_code == 201, second.json()
    assert re.fullmatch(r"mai-[0-9a-f]{6}", second.json()["username"])


def test_same_email_still_cannot_sign_up_twice(client):
    assert _register(client, "mai@example.com").status_code == 201
    second = _register(client, "mai@example.com")

    assert second.status_code == 409
    assert second.json()["code"] == "duplicate_user"


@pytest.mark.parametrize("username", ["mai@example.com", "mai tran", "tên", "mai\n"])
def test_chosen_username_allows_only_plain_characters(client, username):
    assert _register(client, "new@example.com", username=username).status_code == 422


def test_login_with_an_email_never_looks_at_usernames(client, db_session):
    # An account from before the rule may hold a stranger's address as its username. If
    # it matched, it could stand in the way of the login of the person who owns it.
    _user(db_session, "mai@example.com", "other@example.com")

    assert _login(client, "mai@example.com").status_code == 401
    assert _login(client, "other@example.com").status_code == 200


def test_login_with_a_username_still_works(client, db_session):
    _user(db_session, "mai.tran", "mai@example.com")

    assert _login(client, "mai.tran").status_code == 200


def test_profile_rejects_a_new_username_that_breaks_the_rule(client, db_session):
    user = _user(db_session, "mai", "mai@example.com")
    response = client.patch(
        f"{USERS}/me", json={"username": "an@example.com"}, headers=_bearer(user)
    )

    assert response.status_code == 400, response.json()
    assert response.json()["code"] == "invalid_username"
    db_session.refresh(user)
    assert user.username == "mai"


def test_profile_with_an_older_username_can_still_be_saved(client, db_session):
    # The account page always sends the username back, changed or not.
    user = _user(db_session, "mai+shop", "mai@example.com")
    response = client.patch(
        f"{USERS}/me",
        json={"username": "mai+shop", "first_name": "Mai"},
        headers=_bearer(user),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["first_name"] == "Mai"


def test_create_admin_refuses_a_username_that_could_not_sign_in(db_session, capsys):
    code = cli.main(
        ["create-admin", "--email", "boss@example.com", "--username", "boss@shop"],
        session=db_session,
    )

    assert code == 1
    assert "Username" in capsys.readouterr().err
    assert db_session.query(User).filter_by(email="boss@example.com").count() == 0
