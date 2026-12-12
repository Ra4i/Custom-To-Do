from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, url_for
from flask_login import current_user, login_user
from sqlalchemy import select

from .models import RegistrationCode, Role, User, db, new_code
from .security import roles_required

bp = Blueprint("codes", __name__, url_prefix="/codes")


def _teachers():
    return db.session.scalars(
        select(User).where(User.role == Role.TEACHER).order_by(User.full_name)).all()


@bp.get("/")
@roles_required(Role.ADMIN, Role.TEACHER)
def index():
    query = select(RegistrationCode).order_by(RegistrationCode.id.desc())
    if current_user.role == Role.TEACHER:
        query = query.where(RegistrationCode.teacher_id == current_user.id)
    users = []
    if current_user.role == Role.ADMIN:
        users = db.session.scalars(select(User).order_by(User.full_name)).all()
    return render_template("codes.html", codes=db.session.scalars(query).all(), users=users,
                           teachers=_teachers(), role_names=Role.NAMES)


@bp.post("/new")
@roles_required(Role.ADMIN, Role.TEACHER)
def create():
    if current_user.role == Role.TEACHER:
        role, teacher_id = Role.STUDENT, current_user.id
    else:
        role, teacher_id = request.form.get("role"), None
        if role not in (Role.TEACHER, Role.STUDENT):
            abort(400)
        if role == Role.STUDENT:
            teacher = db.session.get(User, request.form.get("teacher_id", type=int) or 0)
            if teacher is None or teacher.role != Role.TEACHER:
                flash("Изберете учител за ученика.", "error")
                return redirect(url_for("codes.index"))
            teacher_id = teacher.id

    full_name = request.form.get("full_name", "").strip()
    if not 2 <= len(full_name) <= 80:
        flash("Напишете за кого е кодът (име от 2 до 80 знака).", "error")
        return redirect(url_for("codes.index"))

    code = RegistrationCode(code=new_code(), role=role, teacher_id=teacher_id, full_name=full_name,
                            created_by_id=current_user.id)
    db.session.add(code)
    db.session.commit()
    flash(f"Код за {full_name}: {code.code}", "ok")
    return redirect(url_for("codes.index"))


@bp.post("/<int:code_id>/delete")
@roles_required(Role.ADMIN, Role.TEACHER)
def delete(code_id):
    code = db.get_or_404(RegistrationCode, code_id)
    if current_user.role == Role.TEACHER and code.teacher_id != current_user.id:
        abort(403)
    if code.used_at is not None:
        abort(400)
    db.session.delete(code)
    db.session.commit()
    return redirect(url_for("codes.index"))


@bp.post("/users/<int:user_id>/reset")
@roles_required(Role.ADMIN)
def reset_access(user_id):
    user = db.get_or_404(User, user_id)
    own = user.id == current_user.id
    access_code = user.issue_access_code()
    db.session.commit()
    if own:
        login_user(user)  # старият код вече не важи, включително за тази сесия
    # Кодът се връща директно в страницата, за да не остане в бисквитка.
    response = make_response(render_template("reset.html", user=user, access_code=access_code))
    response.headers["Cache-Control"] = "no-store"
    return response
