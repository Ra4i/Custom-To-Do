import time
from functools import wraps

from flask import abort, current_app, request
from flask_login import current_user, login_required
from sqlalchemy import delete, func, select

from .models import RateHit, Role, db


def rate_limit(limit=10, window=300):
    """Ограничава POST заявките от един адрес (налучкване на кодове)."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if request.method == "POST" and current_app.config.get("RATE_LIMIT", True):
                key = f"{view.__name__}:{request.remote_addr}"[:120]
                now = time.time()
                db.session.execute(delete(RateHit).where(RateHit.at < now - window))
                hits = db.session.scalar(select(func.count()).select_from(RateHit).where(RateHit.key == key))
                if hits < limit:
                    db.session.add(RateHit(key=key, at=now))
                db.session.commit()
                if hits >= limit:
                    abort(429)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user.role not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def can_access_student(student):
    """Единственото място, което решава кой вижда данните на един ученик."""
    if student.role != Role.STUDENT:
        return False
    return current_user.id == student.id or (
        current_user.role == Role.TEACHER and student.teacher_id == current_user.id)


def can_access_project(project):
    return current_user in project.students or can_access_student(project.student)


def can_manage(item):
    """Редакция и изтриване: учителят - всичко на учениците си, ученикът - своето."""
    return current_user.role == Role.TEACHER or item.created_by_id == current_user.id
