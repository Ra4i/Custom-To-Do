import secrets
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

# Без 0/O и 1/I, за да не се бъркат при преписване.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_code():
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def utcnow():
    return datetime.now(timezone.utc)


def today():
    return datetime.now(ZoneInfo("Europe/Sofia")).date()


class Role:
    ADMIN = "admin"
    TEACHER = "teacher"
    STUDENT = "student"
    NAMES = {ADMIN: "Администратор", TEACHER: "Учител", STUDENT: "Ученик"}


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False)
    full_name = db.Column(db.String(80), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False)
    teacher_id = db.Column(db.ForeignKey("user.id"))

    teacher = db.relationship("User", remote_side=[id], backref="students")
    projects = db.relationship("Project", foreign_keys="Project.student_id", back_populates="student")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def role_name(self):
        return Role.NAMES[self.role]


class RegistrationCode(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(9), unique=True, nullable=False)
    role = db.Column(db.String(10), nullable=False)
    teacher_id = db.Column(db.ForeignKey("user.id"))  # само за ученически кодове
    created_by_id = db.Column(db.ForeignKey("user.id"))
    used_by_id = db.Column(db.ForeignKey("user.id"))
    used_at = db.Column(db.DateTime)

    teacher = db.relationship("User", foreign_keys=[teacher_id])
    used_by = db.relationship("User", foreign_keys=[used_by_id])


class Project(db.Model):
    """Състезание или друг проект на един ученик."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    deadline = db.Column(db.Date)
    done = db.Column(db.Boolean, nullable=False, default=False)
    student_id = db.Column(db.ForeignKey("user.id"), nullable=False, index=True)
    created_by_id = db.Column(db.ForeignKey("user.id"), nullable=False)

    student = db.relationship("User", foreign_keys=[student_id], back_populates="projects")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    tasks = db.relationship("Task", back_populates="project", cascade="all, delete-orphan")
    comments = db.relationship("Comment", cascade="all, delete-orphan", order_by="Comment.id")
    attachments = db.relationship("Attachment", cascade="all, delete-orphan", order_by="Attachment.id")


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    deadline = db.Column(db.Date)
    done = db.Column(db.Boolean, nullable=False, default=False)
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    created_by_id = db.Column(db.ForeignKey("user.id"), nullable=False)

    project = db.relationship("Project", back_populates="tasks")
    created_by = db.relationship("User")
    comments = db.relationship("Comment", cascade="all, delete-orphan", order_by="Comment.id",
                               overlaps="comments")
    attachments = db.relationship("Attachment", cascade="all, delete-orphan", order_by="Attachment.id",
                                  overlaps="attachments")


class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    task_id = db.Column(db.ForeignKey("task.id"), index=True)  # празно = към проекта
    author_id = db.Column(db.ForeignKey("user.id"), nullable=False)

    author = db.relationship("User")


class Attachment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    original_name = db.Column(db.String(200), nullable=False)
    stored_name = db.Column(db.String(40), unique=True, nullable=False)
    size = db.Column(db.Integer, nullable=False)
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    task_id = db.Column(db.ForeignKey("task.id"), index=True)  # празно = към проекта
    uploader_id = db.Column(db.ForeignKey("user.id"), nullable=False)

    project = db.relationship("Project", viewonly=True)
    uploader = db.relationship("User")
