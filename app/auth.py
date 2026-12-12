from flask import Blueprint, flash, make_response, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import select, update

from .models import RegistrationCode, User, db, hash_code, normalize_code, utcnow
from .security import failed_attempt, rate_limit

bp = Blueprint("auth", __name__)


def _sign_in(user):
    session.clear()
    session.permanent = True
    login_user(user)


@bp.route("/register", methods=["GET", "POST"])
@rate_limit
def register():
    if current_user.is_authenticated:
        return redirect(url_for("views.home"))
    if request.method == "POST":
        code = db.session.scalar(select(RegistrationCode).where(
            RegistrationCode.code == normalize_code(request.form.get("code", "")),
            RegistrationCode.used_at.is_(None)))
        if code:
            user = User(full_name=code.full_name, role=code.role, teacher_id=code.teacher_id)
            access_code = user.issue_access_code()
            db.session.add(user)
            db.session.flush()
            # Условието used_at IS NULL пази от двама с един и същ код.
            claimed = db.session.execute(update(RegistrationCode).where(
                RegistrationCode.id == code.id, RegistrationCode.used_at.is_(None)
            ).values(used_at=utcnow(), used_by_id=user.id))
            if claimed.rowcount == 1:
                db.session.commit()
                _sign_in(user)
                response = make_response(render_template("welcome.html", access_code=access_code))
                response.headers["Cache-Control"] = "no-store"
                return response
            db.session.rollback()
        failed_attempt()
        flash("Невалиден или вече използван код.", "error")
    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
@rate_limit
def login():
    if current_user.is_authenticated:
        return redirect(url_for("views.home"))
    if request.method == "POST":
        access_code = normalize_code(request.form.get("code", ""))
        user = db.session.scalar(select(User).where(User.access_hash == hash_code(access_code)))
        if user:
            _sign_in(user)
            return redirect(url_for("views.home"))
        failed_attempt()
        flash("Грешен код за достъп.", "error")
    return render_template("login.html")


@bp.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))
