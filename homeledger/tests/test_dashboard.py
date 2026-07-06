def test_dashboard_loads(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Dashboard" in response.data


def test_dashboard_seeds_default_categories(app):
    from app.models import Category

    with app.app_context():
        assert Category.query.count() > 0
