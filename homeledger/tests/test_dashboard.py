def test_dashboard_requires_login(client):
    response = client.get("/", follow_redirects=True)
    assert response.status_code == 200
    assert b"Log In" in response.data


def test_dashboard_loads_when_authenticated(auth_client):
    response = auth_client.get("/")
    assert response.status_code == 200
    assert b"Dashboard" in response.data


def test_registration_seeds_default_categories(app, auth_client):
    from app.models import Category

    with app.app_context():
        assert Category.query.count() > 0
