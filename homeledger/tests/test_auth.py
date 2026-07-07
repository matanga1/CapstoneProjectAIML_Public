from app.models import Household, Transaction, User
from tests.conftest import TEST_EMAIL, TEST_PASSWORD


def test_register_creates_household_and_logs_in(app, client):
    response = client.post(
        "/auth/register",
        data={
            "household_name": "The Smiths",
            "email": TEST_EMAIL,
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Dashboard" in response.data
    with app.app_context():
        user = User.query.filter_by(email=TEST_EMAIL).first()
        assert user is not None
        assert user.household.name == "The Smiths"


def test_register_duplicate_email_rejected(client):
    data = {
        "household_name": "House One",
        "email": TEST_EMAIL,
        "password": TEST_PASSWORD,
        "confirm_password": TEST_PASSWORD,
    }
    client.post("/auth/register", data=data)
    client.post("/auth/logout")
    response = client.post("/auth/register", data={**data, "household_name": "House Two"})
    assert b"already exists" in response.data


def test_login_logout(app, client):
    client.post(
        "/auth/register",
        data={
            "household_name": "The Smiths",
            "email": TEST_EMAIL,
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
        },
    )
    client.post("/auth/logout")

    response = client.get("/", follow_redirects=True)
    assert b"Log In" in response.data

    response = client.post(
        "/auth/login",
        data={"email": TEST_EMAIL, "password": TEST_PASSWORD},
        follow_redirects=True,
    )
    assert b"Dashboard" in response.data


def test_login_wrong_password_rejected(client):
    client.post(
        "/auth/register",
        data={
            "household_name": "The Smiths",
            "email": TEST_EMAIL,
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
        },
    )
    client.post("/auth/logout")
    response = client.post(
        "/auth/login",
        data={"email": TEST_EMAIL, "password": "wrong-password"},
    )
    assert b"Invalid email or password" in response.data


def test_join_household_with_valid_code(app, auth_client):
    with app.app_context():
        household = Household.query.filter_by(name="Test Household").first()
        join_code = household.join_code

    # A separate client (distinct session/cookies) for the second household member,
    # since auth_client's underlying client is already logged in as the first user.
    second_client = app.test_client()
    response = second_client.post(
        "/auth/join",
        data={
            "join_code": join_code,
            "email": "second@example.com",
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        second_user = User.query.filter_by(email="second@example.com").first()
        assert second_user is not None
        assert second_user.household.name == "Test Household"


def test_join_household_invalid_code_rejected(client):
    response = client.post(
        "/auth/join",
        data={
            "join_code": "bogus123",
            "email": "second@example.com",
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
        },
    )
    assert b"Invalid join code" in response.data


def test_households_cannot_see_each_others_transactions(app, auth_client):
    with app.app_context():
        from app.models import Category

        household_a_category = Category.query.filter_by(name="Groceries").first()
        household_a_category_id = household_a_category.id
        household_a_id = household_a_category.household_id

    auth_client.post(
        "/transactions/new",
        data={
            "date": "2026-07-01",
            "type": "expense",
            "category_id": household_a_category_id,
            "amount": "50.00",
            "description": "Household A groceries",
        },
    )

    # A separate client for the second household, since auth_client's underlying
    # client is already logged in as the first household's user.
    second_client = app.test_client()
    second_client.post(
        "/auth/register",
        data={
            "household_name": "Household B",
            "email": "houseb@example.com",
            "password": TEST_PASSWORD,
            "confirm_password": TEST_PASSWORD,
        },
    )
    response = second_client.get("/transactions/")
    assert response.status_code == 200
    assert b"Household A groceries" not in response.data

    with app.app_context():
        assert Transaction.query.filter_by(household_id=household_a_id).count() == 1
