from datetime import date

from flask import Blueprint, render_template
from flask_login import current_user, login_required
from sqlalchemy import func

from app import db
from app.models import Budget, Transaction

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
@login_required
def index():
    household_id = current_user.household_id
    current_month = date.today().strftime("%Y-%m")

    total_income = (
        db.session.query(func.coalesce(func.sum(Transaction.amount), 0))
        .filter(Transaction.household_id == household_id, Transaction.type == "income")
        .scalar()
    )
    total_expense = (
        db.session.query(func.coalesce(func.sum(Transaction.amount), 0))
        .filter(Transaction.household_id == household_id, Transaction.type == "expense")
        .scalar()
    )
    balance = total_income - total_expense

    recent_transactions = (
        Transaction.query.filter_by(household_id=household_id)
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .limit(10)
        .all()
    )

    budgets = Budget.query.filter_by(household_id=household_id, month=current_month).all()
    budget_progress = []
    for budget in budgets:
        spent = (
            db.session.query(func.coalesce(func.sum(Transaction.amount), 0))
            .filter(
                Transaction.household_id == household_id,
                Transaction.category_id == budget.category_id,
                Transaction.type == "expense",
                func.strftime("%Y-%m", Transaction.date) == current_month,
            )
            .scalar()
        )
        budget_progress.append(
            {
                "category": budget.category,
                "budgeted": budget.amount,
                "spent": spent,
                "remaining": budget.amount - spent,
                "percent": min(float(spent) / float(budget.amount) * 100, 100) if budget.amount else 0,
            }
        )

    return render_template(
        "dashboard.html",
        total_income=total_income,
        total_expense=total_expense,
        balance=balance,
        recent_transactions=recent_transactions,
        budget_progress=budget_progress,
        current_month=current_month,
    )
