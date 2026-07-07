from app.models import Budget, Category


def _get_category_id(app, name):
    with app.app_context():
        return Category.query.filter_by(name=name).first().id


def test_create_budget(app, auth_client):
    category_id = _get_category_id(app, "Groceries")
    response = auth_client.post(
        "/budgets/new",
        data={"category_id": category_id, "month": "2026-07", "amount": "300.00"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        budget = Budget.query.filter_by(category_id=category_id, month="2026-07").first()
        assert budget is not None
        assert float(budget.amount) == 300.00


def test_duplicate_budget_rejected(app, auth_client):
    category_id = _get_category_id(app, "Groceries")
    auth_client.post(
        "/budgets/new",
        data={"category_id": category_id, "month": "2026-07", "amount": "300.00"},
    )
    auth_client.post(
        "/budgets/new",
        data={"category_id": category_id, "month": "2026-07", "amount": "400.00"},
    )
    with app.app_context():
        count = Budget.query.filter_by(category_id=category_id, month="2026-07").count()
        assert count == 1


def test_dashboard_shows_budget_progress(app, auth_client):
    category_id = _get_category_id(app, "Groceries")
    from datetime import date

    current_month = date.today().strftime("%Y-%m")
    auth_client.post(
        "/budgets/new",
        data={"category_id": category_id, "month": current_month, "amount": "100.00"},
    )
    auth_client.post(
        "/transactions/new",
        data={
            "date": date.today().isoformat(),
            "type": "expense",
            "category_id": category_id,
            "amount": "25.00",
            "description": "Test spend",
        },
    )
    response = auth_client.get("/")
    assert response.status_code == 200
    assert b"Groceries" in response.data
