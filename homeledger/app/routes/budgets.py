from datetime import date

from flask import Blueprint, flash, redirect, render_template, url_for
from sqlalchemy.exc import IntegrityError

from app import db
from app.forms import BudgetForm
from app.models import Budget, Category

budgets_bp = Blueprint("budgets", __name__, url_prefix="/budgets")


def _populate_expense_category_choices(form):
    categories = Category.query.filter_by(type="expense").order_by(Category.name).all()
    form.category_id.choices = [(c.id, c.name) for c in categories]


@budgets_bp.route("/")
def list_budgets():
    budgets = Budget.query.order_by(Budget.month.desc()).all()
    return render_template("budgets/list.html", budgets=budgets)


@budgets_bp.route("/new", methods=["GET", "POST"])
def new_budget():
    form = BudgetForm()
    _populate_expense_category_choices(form)
    if not form.month.data:
        form.month.data = date.today().strftime("%Y-%m")
    if form.validate_on_submit():
        budget = Budget(
            category_id=form.category_id.data,
            month=form.month.data,
            amount=form.amount.data,
        )
        db.session.add(budget)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("A budget for that category and month already exists.", "danger")
            return render_template("budgets/form.html", form=form, title="New Budget")
        flash("Budget added.", "success")
        return redirect(url_for("budgets.list_budgets"))
    return render_template("budgets/form.html", form=form, title="New Budget")


@budgets_bp.route("/<int:budget_id>/edit", methods=["GET", "POST"])
def edit_budget(budget_id):
    budget = Budget.query.get_or_404(budget_id)
    form = BudgetForm(obj=budget)
    _populate_expense_category_choices(form)
    if form.validate_on_submit():
        budget.category_id = form.category_id.data
        budget.month = form.month.data
        budget.amount = form.amount.data
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("A budget for that category and month already exists.", "danger")
            return render_template("budgets/form.html", form=form, title="Edit Budget")
        flash("Budget updated.", "success")
        return redirect(url_for("budgets.list_budgets"))
    return render_template("budgets/form.html", form=form, title="Edit Budget")


@budgets_bp.route("/<int:budget_id>/delete", methods=["POST"])
def delete_budget(budget_id):
    budget = Budget.query.get_or_404(budget_id)
    db.session.delete(budget)
    db.session.commit()
    flash("Budget deleted.", "info")
    return redirect(url_for("budgets.list_budgets"))
