from flask_wtf import FlaskForm
from wtforms import DateField, DecimalField, PasswordField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, NumberRange, Optional, ValidationError

from app.models import User


class RegisterForm(FlaskForm):
    household_name = StringField("Household Name", validators=[DataRequired(), Length(max=120)])
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        "Confirm Password", validators=[DataRequired(), EqualTo("password", message="Passwords must match.")]
    )
    submit = SubmitField("Create Household")

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.lower()).first() is not None:
            raise ValidationError("An account with that email already exists.")


class JoinHouseholdForm(FlaskForm):
    join_code = StringField("Household Join Code", validators=[DataRequired(), Length(max=8)])
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=255)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        "Confirm Password", validators=[DataRequired(), EqualTo("password", message="Passwords must match.")]
    )
    submit = SubmitField("Join Household")

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.lower()).first() is not None:
            raise ValidationError("An account with that email already exists.")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log In")


class TransactionForm(FlaskForm):
    date = DateField("Date", validators=[DataRequired()])
    type = SelectField(
        "Type", choices=[("expense", "Expense"), ("income", "Income")], validators=[DataRequired()]
    )
    category_id = SelectField("Category", coerce=int, validators=[DataRequired()])
    amount = DecimalField("Amount", places=2, validators=[DataRequired(), NumberRange(min=0.01)])
    description = StringField("Description", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Save")


class CategoryForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(max=80)])
    type = SelectField(
        "Type", choices=[("expense", "Expense"), ("income", "Income")], validators=[DataRequired()]
    )
    submit = SubmitField("Save")


class BudgetForm(FlaskForm):
    category_id = SelectField("Category", coerce=int, validators=[DataRequired()])
    month = StringField("Month (YYYY-MM)", validators=[DataRequired(), Length(min=7, max=7)])
    amount = DecimalField("Budget Amount", places=2, validators=[DataRequired(), NumberRange(min=0.01)])
    submit = SubmitField("Save")
