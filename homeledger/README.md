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
  config.py
  run.py
  requirements.txt
```
