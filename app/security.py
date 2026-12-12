import threading
import time
from collections import deque
from functools import wraps

from flask import abort, current_app, request
from flask_login import current_user, login_required

from .models import Role

# Налучкване на кодове: след LIMIT грешни опита от един адрес за WINDOW секунди - 429.
LIMIT = 10
WINDOW = 300


class _Failures:
    """Грешните опити по ключ (форма + адрес) в последните WINDOW секунди.

    Пазят се в паметта: на Render сайтът е един процес (waitress с нишки).
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.queue = deque()  # (време, ключ) по реда на опитите
        self.counts = {}  # ключ -> брой опити в опашката

    def count(self, key):
        with self.lock:
            self._expire()
            return self.counts.get(key, 0)

    def add(self, key):
        with self.lock:
            self._expire()
            self.queue.append((time.monotonic(), key))
            self.counts[key] = self.counts.get(key, 0) + 1

    def _expire(self):
        """Маха изтеклите опити и ключовете без опити. Вика се под ключалката."""
        cutoff = time.monotonic() - WINDOW
        while self.queue and self.queue[0][0] <= cutoff:
            _, key = self.queue.popleft()
            self.counts[key] -= 1
            if not self.counts[key]:
                del self.counts[key]


def init_rate_limit(app):
    # Към приложението, а не към модула - така тестовете не си пречат.
    app.extensions["rate_limit"] = _Failures()


def rate_limit(view):
    """POST към формата връща 429 след LIMIT грешни опита от адреса.

    Броят се само опитите, отбелязани с failed_attempt(); успешните не се броят.
    Проверката и записът са отделни стъпки, така че едновременни заявки
    могат да минат границата с най-много броя нишки на сървъра.
    """
    @wraps(view)
    def wrapper(*args, **kwargs):
        if request.method == "POST" and _enabled() and _failures().count(_key()) >= LIMIT:
            abort(429)
        return view(*args, **kwargs)
    return wrapper


def failed_attempt():
    """Грешен или вече използван код."""
    if _enabled():
        _failures().add(_key())


def _enabled():
    return current_app.config.get("RATE_LIMIT", True)


def _failures():
    return current_app.extensions["rate_limit"]


def _key():
    return f"{request.endpoint}:{request.remote_addr}"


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
