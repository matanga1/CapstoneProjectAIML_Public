from flask import Blueprint, render_template
from flask_login import current_user, login_required
from sqlalchemy import func

from app import db
from app.models import Category, Transaction

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")


@reports_bp.route("/")
@login_required
def index():
    household_id = current_user.household_id

    spending_by_category = (
        db.session.query(Category.name, func.coalesce(func.sum(Transaction.amount), 0))
        .join(Transaction, Transaction.category_id == Category.id)
        .filter(Transaction.household_id == household_id, Transaction.type == "expense")
        .group_by(Category.name)
        .order_by(func.sum(Transaction.amount).desc())
        .all()
    )

    monthly_totals = (
        db.session.query(
            func.strftime("%Y-%m", Transaction.date).label("month"),
            Transaction.type,
            func.coalesce(func.sum(Transaction.amount), 0),
        )
        .filter(Transaction.household_id == household_id)
        .group_by("month", Transaction.type)
        .order_by("month")
        .all()
    )

    months = sorted({row[0] for row in monthly_totals})
    income_by_month = {m: 0 for m in months}
    expense_by_month = {m: 0 for m in months}
    for month, tx_type, total in monthly_totals:
        if tx_type == "income":
            income_by_month[month] = float(total)
        else:
            expense_by_month[month] = float(total)

    return render_template(
        "reports/index.html",
        category_labels=[row[0] for row in spending_by_category],
        category_values=[float(row[1]) for row in spending_by_category],
        months=months,
        income_series=[income_by_month[m] for m in months],
        expense_series=[expense_by_month[m] for m in months],
    )
