import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db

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