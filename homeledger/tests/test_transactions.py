from app.models import Category, Transaction


def _get_category_id(app, name):
    with app.app_context():
        return Category.query.filter_by(name=name).first().id


def test_create_transaction(app, auth_client):
    category_id = _get_category_id(app, "Groceries")
    response = auth_client.post(
        "/transactions/new",
        data={
            "date": "2026-07-01",
            "type": "expense",
            "category_id": category_id,
            "amount": "42.50",
            "description": "Weekly shopping",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        transaction = Transaction.query.filter_by(description="Weekly shopping").first()
        assert transaction is not None
        assert float(transaction.amount) == 42.50


def test_edit_transaction(app, auth_client):
    category_id = _get_category_id(app, "Groceries")
    auth_client.post(
        "/transactions/new",
        data={
            "date": "2026-07-01",
            "type": "expense",
            "category_id": category_id,
            "amount": "10.00",
            "description": "Original",
        },
    )
    with app.app_context():
        transaction = Transaction.query.filter_by(description="Original").first()
        transaction_id = transaction.id

    response = auth_client.post(
        f"/transactions/{transaction_id}/edit",
        data={
            "date": "2026-07-02",
            "type": "expense",
            "category_id": category_id,
            "amount": "20.00",
            "description": "Updated",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        updated = Transaction.query.get(transaction_id)
        assert updated.description == "Updated"
        assert float(updated.amount) == 20.00


def test_delete_transaction(app, auth_client):
    category_id = _get_category_id(app, "Groceries")
    auth_client.post(
        "/transactions/new",
        data={
            "date": "2026-07-01",
            "type": "expense",
            "category_id": category_id,
            "amount": "5.00",
            "description": "To delete",
        },
    )
    with app.app_context():
        transaction_id = Transaction.query.filter_by(description="To delete").first().id

    response = auth_client.post(f"/transactions/{transaction_id}/delete", follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert Transaction.query.get(transaction_id) is None
