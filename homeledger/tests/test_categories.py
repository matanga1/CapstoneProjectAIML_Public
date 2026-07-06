from app.models import Category


def test_list_categories(client):
    response = client.get("/categories/")
    assert response.status_code == 200
    assert b"Salary" in response.data


def test_create_category(app, client):
    response = client.post(
        "/categories/new",
        data={"name": "Freelance", "type": "income"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        assert Category.query.filter_by(name="Freelance").first() is not None


def test_cannot_delete_category_with_transactions(app, client):
    with app.app_context():
        category = Category.query.filter_by(name="Groceries").first()
        category_id = category.id
        from app.models import Transaction
        from datetime import date

        from app import db

        db.session.add(
            Transaction(date=date.today(), amount=10, type="expense", category_id=category_id)
        )
        db.session.commit()

    response = client.post(f"/categories/{category_id}/delete", follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert Category.query.get(category_id) is not None
