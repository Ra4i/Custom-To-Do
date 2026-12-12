import os
import secrets
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask, render_template
from flask_login import LoginManager
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import event, select
from werkzeug.middleware.proxy_fix import ProxyFix

from .models import Role, RegistrationCode, User, db, new_code

csrf = CSRFProtect()
login_manager = LoginManager()


def create_app(config=None):
    app = Flask(__name__)
    data_dir = Path((config or {}).get("DATA_DIR") or os.environ.get("DATA_DIR") or app.instance_path)
    data_dir.mkdir(parents=True, exist_ok=True)

    app.config.update(
        DATA_DIR=str(data_dir),
        UPLOAD_DIR=str(data_dir / "uploads"),
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(data_dir / 'app.db').resolve()}",
        MAX_CONTENT_LENGTH=20 * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Lax",
        # Задайте HTTPS=1, когато сайтът е зад HTTPS.
        SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )
    app.config.update(config or {})
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or _local_secret(data_dir)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)

    # Зад прокси (хостинг) истинският адрес на посетителя идва в X-Forwarded-For.
    # Без това ограничението за опити брои всички хора заедно.
    if os.environ.get("BEHIND_PROXY") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Първо влезте в профила си."

    with app.app_context():
        event.listen(db.engine, "connect", _enable_foreign_keys)
        db.create_all()

    from . import auth, codes, views
    app.register_blueprint(auth.bp)
    app.register_blueprint(codes.bp)
    app.register_blueprint(views.bp)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.template_filter("bgdate")
    def bgdate(value):
        return value.strftime("%d.%m.%Y г.") if value else ""

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    def error_page(message, status):
        return render_template("error.html", message=message), status

    app.register_error_handler(403, lambda e: error_page("Нямате достъп до тази страница.", 403))
    app.register_error_handler(404, lambda e: error_page("Страницата не е намерена.", 404))
    app.register_error_handler(413, lambda e: error_page("Файлът е твърде голям (най-много 20 MB).", 413))
    app.register_error_handler(429, lambda e: error_page("Твърде много опити. Изчакайте няколко минути.", 429))
    app.register_error_handler(CSRFError, lambda e: error_page("Формата е изтекла. Върнете се назад и опреснете.", 400))

    @app.cli.command("admin-code")
    def admin_code_command():
        """Показва кода за първия администратор."""
        click.echo(ensure_admin_code() or "Вече има администратор.")

    @app.cli.command("reset-password")
    @click.argument("username")
    def reset_password_command(username):
        """Задава временна парола на потребител."""
        user = db.session.scalar(select(User).where(User.username == username.lower()))
        if user is None:
            raise click.ClickException("Няма такъв потребител.")
        password = secrets.token_urlsafe(9)
        user.set_password(password)
        db.session.commit()
        click.echo(f"Временна парола за {user.username}: {password}")

    return app


def ensure_admin_code():
    """Докато няма администратор, връща неизползван код за такъв."""
    if db.session.scalar(select(User).where(User.role == Role.ADMIN)):
        return None
    existing = db.session.scalar(select(RegistrationCode).where(
        RegistrationCode.role == Role.ADMIN, RegistrationCode.used_at.is_(None)))
    if existing:
        return existing.code
    code = RegistrationCode(code=new_code(), role=Role.ADMIN)
    db.session.add(code)
    db.session.commit()
    return code.code


def _local_secret(data_dir):
    path = data_dir / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


def _enable_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys=ON")
