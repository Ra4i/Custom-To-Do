import re

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .models import RegistrationCode, User, db, utcnow
from .security import rate_limit

bp = Blueprint("auth", __name__)


def _sign_in(user):
    session.clear()
    session.permanent = True
    login_user(user)


@bp.route("/register", methods=["GET", "POST"])
@rate_limit()
def register():
    if current_user.is_authenticated:
        return redirect(url_for("views.home"))
    if request.method == "POST":
        code_text = request.form.get("code", "").strip().upper()
        username = request.form.get("username", "").strip().lower()
        full_name = request.form.get("full_name", "").strip()
        password = request.form.get("password", "")
        code = db.session.scalar(select(RegistrationCode).where(
            RegistrationCode.code == code_text, RegistrationCode.used_at.is_(None)))

        error = None
        if code is None:
            error = "Невалиден или вече използван код."
        elif not re.fullmatch(r"[a-z0-9._-]{3,30}", username):
            error = "Потребителското име е от 3 до 30 знака: латински букви, цифри, точка, тире."
        elif not 2 <= len(full_name) <= 80:
            error = "Напишете име с дължина от 2 до 80 знака."
        elif not 8 <= len(password) <= 128:
            error = "Паролата трябва да е поне 8 знака."
        elif password != request.form.get("password2"):
            error = "Паролите не съвпадат."

        if error is None:
            user = User(username=username, full_name=full_name, role=code.role,
                        teacher_id=code.teacher_id)
            user.set_password(password)
            try:
                db.session.add(user)
                db.session.flush()
                # Условието used_at IS NULL пази от двама с един и същ код.
                claimed = db.session.execute(update(RegistrationCode).where(
                    RegistrationCode.id == code.id, RegistrationCode.used_at.is_(None)
                ).values(used_at=utcnow(), used_by_id=user.id))
                if claimed.rowcount != 1:
                    db.session.rollback()
                    error = "Невалиден или вече използван код."
                else:
                    db.session.commit()
                    _sign_in(user)
                    return redirect(url_for("views.home"))
            except IntegrityError:
                db.session.rollback()
                error = "Това потребителско име е заето."
        flash(error, "error")
    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
@rate_limit()
def login():
    if current_user.is_authenticated:
        return redirect(url_for("views.home"))
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        user = db.session.scalar(select(User).where(User.username == username))
        if user and user.check_password(request.form.get("password", "")):
            _sign_in(user)
            return redirect(url_for("views.home"))
        flash("Грешно потребителско име или парола.", "error")
    return render_template("login.html")


@bp.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))
