from flask_wtf import FlaskForm
from wtforms import DateField, DecimalField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, NumberRange, Optional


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
