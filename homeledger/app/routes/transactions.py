from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, url_for

from app import db
from app.forms import TransactionForm
from app.models import Category, Transaction

transactions_bp = Blueprint("transactions", __name__, url_prefix="/transactions")


def _populate_category_choices(form):
    categories = Category.query.order_by(Category.type, Category.name).all()
    form.category_id.choices = [(c.id, f"{c.name} ({c.type})") for c in categories]


@transactions_bp.route("/")
def list_transactions():
    transactions = Transaction.query.order_by(Transaction.date.desc(), Transaction.id.desc()).all()
    return render_template("transactions/list.html", transactions=transactions)


@transactions_bp.route("/new", methods=["GET", "POST"])
def new_transaction():
    form = TransactionForm()
    _populate_category_choices(form)
    if form.validate_on_submit():
        transaction = Transaction(
            date=form.date.data,
            type=form.type.data,
            category_id=form.category_id.data,
            amount=form.amount.data,
            description=form.description.data,
        )
        db.session.add(transaction)
        db.session.commit()
        flash("Transaction added.", "success")
        return redirect(url_for("transactions.list_transactions"))
    if not form.date.data:
        form.date.data = date.today()
    return render_template("transactions/form.html", form=form, title="New Transaction")


@transactions_bp.route("/<int:transaction_id>/edit", methods=["GET", "POST"])
def edit_transaction(transaction_id):
    transaction = Transaction.query.get_or_404(transaction_id)
    form = TransactionForm(obj=transaction)
    _populate_category_choices(form)
    if form.validate_on_submit():
        transaction.date = form.date.data
        transaction.type = form.type.data
        transaction.category_id = form.category_id.data
        transaction.amount = form.amount.data
        transaction.description = form.description.data
        db.session.commit()
        flash("Transaction updated.", "success")
        return redirect(url_for("transactions.list_transactions"))
    return render_template("transactions/form.html", form=form, title="Edit Transaction")


@transactions_bp.route("/<int:transaction_id>/delete", methods=["POST"])
def delete_transaction(transaction_id):
    transaction = Transaction.query.get_or_404(transaction_id)
    db.session.delete(transaction)
    db.session.commit()
    flash("Transaction deleted.", "info")
    return redirect(url_for("transactions.list_transactions"))
