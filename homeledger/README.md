# HomeLedger

A simple household finance tracker built with Flask. Track income and expense
transactions, set monthly budgets per category, and view spending reports.

## Features

- Household accounts: create a household or join an existing one with a share
  code, so multiple household members see and edit the same ledger
- Add, edit, and delete income/expense transactions
- Organize transactions with custom categories
- Set monthly budgets per expense category and track progress on the dashboard
- Reports page with spending-by-category and income-vs-expense charts

## Setup

```bash
cd homeledger
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python run.py
```

The app will be available at `http://127.0.0.1:5000`. A SQLite database is
created automatically at `instance/homeledger.db` on first run. Visit
`/auth/register` to create a household (this seeds a default set of
income/expense categories for it), or `/auth/join` to join an existing
household using its share code, shown after registration and in the app
navbar.

## Running tests

```bash
cd homeledger
pytest
```

## Production deployment

The app ships with a `wsgi.py` entrypoint, a `Dockerfile`, and a
`docker-compose.yml` for running behind gunicorn instead of the Flask dev
server.

`ProductionConfig` (selected automatically when `FLASK_ENV=production`, the
default in the Docker image) requires two environment variables and fails
fast at startup if they're missing:

- `SECRET_KEY` — a random secret used to sign sessions/CSRF tokens
- `DATABASE_URL` — a SQLAlchemy database URL (e.g. `sqlite:////data/homeledger.db`
  for a persisted SQLite file, or a Postgres URL)

It also sets `SESSION_COOKIE_SECURE=True`, so the app must sit behind HTTPS
(a reverse proxy or platform load balancer doing TLS termination) — session
cookies won't round-trip over plain HTTP in production mode.

### With Docker Compose

```bash
cd homeledger
SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))") docker compose up --build
```

This builds the image, runs it with gunicorn on port 8000, and persists the
SQLite database in a named volume (`homeledger_data`) mounted at `/data`.

### With plain Docker

```bash
cd homeledger
docker build -t homeledger .
docker run -p 8000:8000 \
  -e SECRET_KEY=<your-secret> \
  -e DATABASE_URL=sqlite:////data/homeledger.db \
  -v homeledger_data:/data \
  homeledger
```

### Without Docker

```bash
cd homeledger
source venv/bin/activate
FLASK_ENV=production SECRET_KEY=<your-secret> DATABASE_URL=<your-db-url> \
  gunicorn -w 4 -b 0.0.0.0:8000 wsgi:app
```

## Project structure

```
homeledger/
  app/
    __init__.py      # app factory, Flask-Login setup
    models.py        # Household, User, Category, Transaction, Budget models
    forms.py         # WTForms forms
    seed.py          # default category seeding (per household)
    routes/          # blueprints: auth, dashboard, transactions, categories, budgets, reports
    templates/        # Jinja2 templates (Bootstrap 5)
    static/           # CSS
  tests/              # pytest test suite
  config.py           # Config, TestConfig, ProductionConfig
  run.py              # dev entrypoint (Flask dev server)
  wsgi.py             # production entrypoint (gunicorn)
  Dockerfile
  docker-compose.yml
  requirements.txt
```
