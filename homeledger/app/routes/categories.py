from flask import Blueprint, flash, redirect, render_template, url_for

from app import db
from app.forms import CategoryForm
from app.models import Category

categories_bp = Blueprint("categories", __name__, url_prefix="/categories")


@categories_bp.route("/")
def list_categories():
    categories = Category.query.order_by(Category.type, Category.name).all()
    return render_template("categories/list.html", categories=categories)


@categories_bp.route("/new", methods=["GET", "POST"])
def new_category():
    form = CategoryForm()
    if form.validate_on_submit():
        category = Category(name=form.name.data, type=form.type.data)
        db.session.add(category)
        db.session.commit()
        flash("Category added.", "success")
        return redirect(url_for("categories.list_categories"))
    return render_template("categories/form.html", form=form, title="New Category")


@categories_bp.route("/<int:category_id>/edit", methods=["GET", "POST"])
def edit_category(category_id):
    category = Category.query.get_or_404(category_id)
    form = CategoryForm(obj=category)
    if form.validate_on_submit():
        category.name = form.name.data
        category.type = form.type.data
        db.session.commit()
        flash("Category updated.", "success")
        return redirect(url_for("categories.list_categories"))
    return render_template("categories/form.html", form=form, title="Edit Category")


@categories_bp.route("/<int:category_id>/delete", methods=["POST"])
def delete_category(category_id):
    category = Category.query.get_or_404(category_id)
    if category.transactions or category.budgets:
        flash("Cannot delete a category that has transactions or budgets.", "danger")
        return redirect(url_for("categories.list_categories"))
    db.session.delete(category)
    db.session.commit()
    flash("Category deleted.", "info")
    return redirect(url_for("categories.list_categories"))
