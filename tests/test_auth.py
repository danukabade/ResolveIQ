from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import require_roles
from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import create_access_token, decode_access_token, hash_password
from app.main import app
from app.models.role import UserRole
from app.models.user import User

# Create an isolated SQLite test database
test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(
    bind=test_engine,
    autoflush=False,
    autocommit=False,
)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)

admin_access = Depends(require_roles(UserRole.ADMIN))


@app.get("/test/admin-only")
def admin_only(
    current_user: Annotated[User, admin_access],
):
    return {
        "message": "Admin access granted",
        "role": current_user.role.value,
    }


@pytest.fixture(autouse=True)
def reset_test_database():
    original_overrides = app.dependency_overrides.copy()

    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    app.dependency_overrides[get_db] = override_get_db

    yield

    Base.metadata.drop_all(bind=test_engine)

    app.dependency_overrides.clear()
    app.dependency_overrides.update(original_overrides)


def test_register_user():
    response = client.post(
        "/api/v1/register",
        json={
            "full_name": "Test User",
            "email": "newuser@example.com",
            "password": "TestPass123!",
        },
    )

    assert response.status_code == 201
    assert response.json()["full_name"] == "Test User"
    assert response.json()["email"] == "newuser@example.com"
    assert "password" not in response.json()
    assert "hashed_password" not in response.json()


def test_duplicate_email():
    user_data = {
        "full_name": "Test User",
        "email": "duplicate@example.com",
        "password": "TestPass123!",
    }

    first_response = client.post(
        "/api/v1/register",
        json=user_data,
    )

    second_response = client.post(
        "/api/v1/register",
        json={
            **user_data,
            "full_name": "Another User",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "Email already registered"


def test_invalid_email():
    response = client.post(
        "/api/v1/register",
        json={
            "full_name": "Test User",
            "email": "invalid-email",
            "password": "TestPass123!",
        },
    )

    assert response.status_code == 422


def test_short_password():
    response = client.post(
        "/api/v1/register",
        json={
            "full_name": "Test User",
            "email": "shortpass@example.com",
            "password": "123",
        },
    )

    assert response.status_code == 422


def test_create_access_token():
    token = create_access_token({"sub": "1"})

    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )

    assert payload["sub"] == "1"
    assert "exp" in payload

    expiration = datetime.fromtimestamp(
        payload["exp"],
        tz=UTC,
    )

    assert expiration > datetime.now(UTC)


def register_test_user(
    email="employee@example.com",
    password="EmployeePass123!",
):
    return client.post(
        "/api/v1/register",
        json={
            "full_name": "Test Employee",
            "email": email,
            "password": password,
        },
    )


def create_user_with_role(
    email: str,
    role: UserRole,
) -> User:
    db = TestingSessionLocal()

    try:
        user = User(
            full_name="RBAC Test User",
            email=email,
            hashed_password=hash_password("TestPass123!"),
            role=role,
            is_active=True,
        )

        db.add(user)
        db.commit()
        db.refresh(user)

        return user
    finally:
        db.close()


def test_login_success():
    register_response = register_test_user()

    assert register_response.status_code == 201

    response = client.post(
        "/api/v1/login",
        json={
            "email": "employee@example.com",
            "password": "EmployeePass123!",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["token_type"] == "bearer"
    assert "access_token" in data

    payload = jwt.decode(
        data["access_token"],
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )

    assert payload["sub"] == str(register_response.json()["id"])


def test_login_invalid_password():
    register_test_user()

    response = client.post(
        "/api/v1/login",
        json={
            "email": "employee@example.com",
            "password": "WrongPassword123!",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_login_unknown_email():
    response = client.post(
        "/api/v1/login",
        json={
            "email": "unknown@example.com",
            "password": "EmployeePass123!",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_decode_valid_access_token():
    token = create_access_token({"sub": "1"})

    payload = decode_access_token(token)

    assert payload is not None
    assert payload["sub"] == "1"


def test_decode_invalid_access_token():
    payload = decode_access_token("invalid.token.value")

    assert payload is None


def test_decode_expired_access_token():
    expired_token = jwt.encode(
        {
            "sub": "1",
            "exp": datetime.now(UTC) - timedelta(minutes=1),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    payload = decode_access_token(expired_token)

    assert payload is None


def test_get_my_profile():
    register_response = register_test_user()

    login_response = client.post(
        "/api/v1/login",
        json={
            "email": "employee@example.com",
            "password": "EmployeePass123!",
        },
    )

    token = login_response.json()["access_token"]

    response = client.get(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["email"] == "employee@example.com"
    assert response.json()["id"] == register_response.json()["id"]


def test_employee_cannot_access_admin_endpoint():
    user = create_user_with_role(
        "employee_rbac@example.com",
        UserRole.EMPLOYEE,
    )

    token = create_access_token({"sub": str(user.id)})

    response = client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to access this resource"
    )


def test_support_agent_cannot_access_admin_endpoint():
    user = create_user_with_role(
        "support_rbac@example.com",
        UserRole.SUPPORT_AGENT,
    )

    token = create_access_token({"sub": str(user.id)})

    response = client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to access this resource"
    )


def test_admin_can_access_admin_endpoint():
    user = create_user_with_role(
        "admin_rbac@example.com",
        UserRole.ADMIN,
    )

    token = create_access_token({"sub": str(user.id)})

    response = client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Admin access granted"
    assert response.json()["role"] == "admin"


def test_unauthenticated_user_cannot_access_admin_endpoint():
    response = client.get("/test/admin-only")

    assert response.status_code == 401
