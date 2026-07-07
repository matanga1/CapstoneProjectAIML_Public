import pytest

from app import create_app, db
from config import TestConfig

TEST_EMAIL = "test@example.com"
TEST_PASSWORD = "testpassword123"


@pytest.fixture
def app():
    app = create_app(TestConfig)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_client(client):
    """A test client logged in as the sole member of a freshly created household."""
    client.post(
        "/auth/register",
        data={
            "household_name": "Test Household",
            "email": TEST_EMAIL,
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
        },
    )
    return client
