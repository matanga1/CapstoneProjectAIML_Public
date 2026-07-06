from app import db
from app.models import Category

DEFAULT_CATEGORIES = [
    ("Salary", "income"),
    ("Other Income", "income"),
    ("Groceries", "expense"),
    ("Rent/Mortgage", "expense"),
    ("Utilities", "expense"),
    ("Transportation", "expense"),
    ("Entertainment", "expense"),
    ("Healthcare", "expense"),
    ("Other Expense", "expense"),
]


def seed_default_categories():
    if Category.query.first() is not None:
        return
    for name, category_type in DEFAULT_CATEGORIES:
        db.session.add(Category(name=name, type=category_type))
    db.session.commit()
