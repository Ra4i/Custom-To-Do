import os
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask, render_template
from flask_login import LoginManager
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import event, select
from werkzeug.middleware.proxy_fix import ProxyFix

from .models import Role, RegistrationCode, User, db, new_code
from .security import init_rate_limit

csrf = CSRFProtect()
login_manager = LoginManager()


def create_app(config=None):
    app = Flask(__name__)
    config = dict(config or {})
    on_vercel = bool(os.environ.get("VERCEL"))
    on_render = bool(os.environ.get("RENDER"))
    database_url = config.get("DATABASE_URL") or os.environ.get("DATABASE_URL")
    # Дискът там се трие - без тези две настройки данните биха се изгубили.
    if (on_vercel or on_render) and not (database_url and os.environ.get("SECRET_KEY")):
        raise RuntimeError("Задайте DATABASE_URL и SECRET_KEY.")

    # С външна база дискът е само временен кеш за файловете.
    default_dir = Path(tempfile.gettempdir()) / "zadachi" if database_url else Path(app.instance_path)
    data_dir = Path(config.get("DATA_DIR") or os.environ.get("DATA_DIR") or default_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    # Vercel приема заявки до 4.5 MB.
    max_upload_mb = 4 if on_vercel else 20

    app.config.update(
        DATA_DIR=str(data_dir),
        UPLOAD_DIR=str(data_dir / "uploads"),
        SQLALCHEMY_DATABASE_URI=(_driver_url(database_url) if database_url
                                 else f"sqlite:///{(data_dir / 'app.db').resolve()}"),
        # Neon заспива и прекъсва връзките, затова се проверяват преди употреба.
        # prepare_threshold=None: "pooled" адресите не пазят подготвени заявки.
        SQLALCHEMY_ENGINE_OPTIONS=_engine_options(database_url),
        FILES_IN_DB=bool(database_url),
        MAX_UPLOAD_MB=max_upload_mb,
        MAX_CONTENT_LENGTH=max_upload_mb * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Lax",
        # Задайте HTTPS=1, когато сайтът е зад HTTPS.
        SESSION_COOKIE_SECURE=on_vercel or on_render or os.environ.get("HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )
    app.config.update(config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or _local_secret(data_dir)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)

    # Зад прокси (хостинг) истинският адрес на посетителя идва в X-Forwarded-For.
    # Без това ограничението за опити брои всички хора заедно.
    if on_render:
        app.wsgi_app = _cloudflare_client_ip(app.wsgi_app)
    elif on_vercel or os.environ.get("BEHIND_PROXY") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Първо влезте в профила си."
    init_rate_limit(app)

    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            event.listen(db.engine, "connect", _enable_foreign_keys)
        db.create_all()

    from . import auth, codes, views
    app.register_blueprint(auth.bp)
    app.register_blueprint(codes.bp)
    app.register_blueprint(views.bp)

    @login_manager.user_loader
    def load_user(user_id):
        number, _, stamp = user_id.partition(":")
        user = db.session.get(User, int(number))
        return user if user and user.get_id() == user_id else None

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
    app.register_error_handler(413, lambda e: error_page(f"Файлът е твърде голям (най-много {max_upload_mb} MB).", 413))
    app.register_error_handler(429, lambda e: error_page("Твърде много опити. Изчакайте няколко минути.", 429))
    app.register_error_handler(CSRFError, lambda e: error_page("Формата е изтекла. Върнете се назад и опреснете.", 400))

    @app.cli.command("admin-code")
    def admin_code_command():
        """Показва кода за първия администратор."""
        click.echo(ensure_admin_code() or "Вече има администратор.")

    @app.cli.command("reset-access")
    @click.argument("full_name")
    def reset_access_command(full_name):
        """Издава нов код за вход на потребител."""
        users = db.session.scalars(select(User).where(User.full_name == full_name)).all()
        if len(users) != 1:
            raise click.ClickException(f"Намерени потребители с това име: {len(users)}.")
        code = users[0].issue_access_code()
        db.session.commit()
        click.echo(f"Нов код за вход за {full_name}: {code}")

    return app


def ensure_admin_code():
    """Докато няма администратор, връща неизползван код за такъв."""
    if db.session.scalar(select(User).where(User.role == Role.ADMIN)):
        return None
    existing = db.session.scalar(select(RegistrationCode).where(
        RegistrationCode.role == Role.ADMIN, RegistrationCode.used_at.is_(None)))
    if existing:
        return existing.code
    code = RegistrationCode(code=new_code(), role=Role.ADMIN, full_name="Администратор")
    db.session.add(code)
    db.session.commit()
    return code.code


def _cloudflare_client_ip(wsgi_app):
    """Render е зад Cloudflare, който подава адреса на посетителя в отделен хедър."""
    def wrapper(environ, start_response):
        environ["REMOTE_ADDR"] = environ.get("HTTP_CF_CONNECTING_IP") or environ.get("REMOTE_ADDR")
        return wsgi_app(environ, start_response)
    return wrapper


def _engine_options(url):
    if not (url and url.startswith("postgres")):
        return {}
    # prepare_threshold=None: "pooled" адресите не пазят подготвени заявки.
    return {"pool_pre_ping": True, "connect_args": {"prepare_threshold": None}}


def _driver_url(url):
    """postgres://... от доставчика -> адрес за драйвера psycopg."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _local_secret(data_dir):
    path = data_dir / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


def _enable_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys=ON")
