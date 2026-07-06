# HomeLedger

A simple household finance tracker built with Flask. Track income and expense
transactions, set monthly budgets per category, and view spending reports.

## Features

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
created automatically at `instance/homeledger.db` on first run, seeded with a
default set of income/expense categories.

## Running tests

```bash
cd homeledger
pytest
```

## Project structure

```
homeledger/
  app/
    __init__.py      # app factory
    models.py        # Category, Transaction, Budget models
    forms.py         # WTForms forms
    seed.py          # default category seeding
    routes/          # blueprints: dashboard, transactions, categories, budgets, reports
    templates/        # Jinja2 templates (Bootstrap 5)
    static/           # CSS
  tests/              # pytest test suite
  config.py
  run.py
  requirements.txt
```
