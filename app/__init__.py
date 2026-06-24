from flask import Flask
from pathlib import Path

from .db import close_db, init_db
from .routes import main


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY="change-this-key-before-production",
        DATABASE="taqseet.db",
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        IDENTITY_UPLOAD_FOLDER="uploads/identity",
    )

    if test_config:
        app.config.update(test_config)

    upload_path = Path(app.config["IDENTITY_UPLOAD_FOLDER"])
    if not upload_path.is_absolute():
        upload_path = Path(app.root_path).parent / upload_path
    upload_path.mkdir(parents=True, exist_ok=True)
    app.config["IDENTITY_UPLOAD_FOLDER"] = str(upload_path)

    app.teardown_appcontext(close_db)
    app.register_blueprint(main)

    with app.app_context():
        init_db()

    return app
