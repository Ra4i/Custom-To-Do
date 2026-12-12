import time
from collections import defaultdict
from functools import wraps

from flask import abort, current_app, request
from flask_login import current_user, login_required

from .models import Role

_attempts = defaultdict(list)


def rate_limit(limit=10, window=300):
    """Ограничава POST заявките от един адрес (налучкване на пароли и кодове).

    Брои в паметта на процеса, което стига за един сървър.
    """
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if request.method == "POST" and current_app.config.get("RATE_LIMIT", True):
                key = (view.__name__, request.remote_addr)
                now = time.monotonic()
                _attempts[key] = [t for t in _attempts[key] if now - t < window]
                if len(_attempts[key]) >= limit:
                    abort(429)
                _attempts[key].append(now)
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


def can_manage(item):
    """Редакция и изтриване: учителят - всичко на учениците си, ученикът - своето."""
    return current_user.role == Role.TEACHER or item.created_by_id == current_user.id
