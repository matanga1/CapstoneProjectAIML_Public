import os

from app import create_app
from config import Config, ProductionConfig

config_class = ProductionConfig if os.environ.get("FLASK_ENV", "production") == "production" else Config
app = create_app(config_class)
