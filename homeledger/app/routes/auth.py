from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.forms import JoinHouseholdForm, LoginForm, RegisterForm
from app.models import Household, User
from app.seed import seed_default_categories

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    form = RegisterForm()
    if form.validate_on_submit():
        household = Household(name=form.household_name.data)
        db.session.add(household)
        db.session.flush()

        user = User(
            email=form.email.data.lower(),
            password_hash=generate_password_hash(form.password.data),
            household_id=household.id,
        )
        db.session.add(user)
        seed_default_categories(household.id)
        db.session.commit()

        login_user(user)
        flash(f"Household created! Share join code {household.join_code} with your household members.", "success")
        return redirect(url_for("dashboard.index"))
    return render_template("auth/register.html", form=form)


@auth_bp.route("/join", methods=["GET", "POST"])
def join():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    form = JoinHouseholdForm()
    if form.validate_on_submit():
        household = Household.query.filter_by(join_code=form.join_code.data.strip()).first()
        if household is None:
            flash("Invalid join code.", "danger")
            return render_template("auth/join.html", form=form)

        user = User(
            email=form.email.data.lower(),
            password_hash=generate_password_hash(form.password.data),
            household_id=household.id,
        )
        db.session.add(user)
        db.session.commit()

        login_user(user)
        flash(f"Joined household '{household.name}'.", "success")
        return redirect(url_for("dashboard.index"))
    return render_template("auth/join.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.lower()).first()
        if user is None or not check_password_hash(user.password_hash, form.password.data):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html", form=form)
        login_user(user)
        return redirect(url_for("dashboard.index"))
    return render_template("auth/login.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("auth.login"))
