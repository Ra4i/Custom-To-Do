import hashlib
import secrets
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# Без 0/O и 1/I, за да не се бъркат при преписване.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_code(groups=2):
    """XXXX-XXXX за регистрация, XXXX-XXXX-XXXX за вход."""
    return "-".join("".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
                    for _ in range(groups))


def normalize_code(text):
    """Приема кода с или без тирета и с малки букви."""
    raw = "".join(ch for ch in text.upper() if ch.isalnum())
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def hash_code(code):
    # Кодът е случаен (60 бита), затова бърз хеш стига - за разлика от пароли.
    return hashlib.sha256(code.encode()).hexdigest()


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
    full_name = db.Column(db.String(80), nullable=False)
    access_hash = db.Column(db.String(64), unique=True, nullable=False)
    role = db.Column(db.String(10), nullable=False)
    teacher_id = db.Column(db.ForeignKey("user.id"))

    teacher = db.relationship("User", remote_side=[id], backref="students")
    projects = db.relationship("Project", foreign_keys="Project.student_id", back_populates="student")

    def issue_access_code(self):
        """Нов код за вход. Пази се само хешът, така че се вижда веднъж."""
        code = new_code(groups=3)
        self.access_hash = hash_code(code)
        return code

    def get_id(self):
        # Смяната на кода прекратява старите сесии.
        return f"{self.id}:{self.access_hash[:16]}"

    @property
    def all_projects(self):
        """Собствените и отборните проекти на ученик."""
        return [*self.projects, *self.team_projects]

    @property
    def role_name(self):
        return Role.NAMES[self.role]


class RegistrationCode(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(9), unique=True, nullable=False)
    role = db.Column(db.String(10), nullable=False)
    full_name = db.Column(db.String(80), nullable=False)  # за кого е кодът
    teacher_id = db.Column(db.ForeignKey("user.id"))  # само за ученически кодове
    created_by_id = db.Column(db.ForeignKey("user.id"))
    used_by_id = db.Column(db.ForeignKey("user.id"))
    used_at = db.Column(db.DateTime)

    teacher = db.relationship("User", foreign_keys=[teacher_id])
    used_by = db.relationship("User", foreign_keys=[used_by_id])


# Останалите ученици в отборен проект (първият е в Project.student_id).
project_teammate = db.Table(
    "project_teammate",
    db.Column("project_id", db.ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
    db.Column("user_id", db.ForeignKey("user.id"), primary_key=True),
)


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
    teammates = db.relationship("User", secondary=project_teammate, backref="team_projects")
    tasks = db.relationship("Task", back_populates="project", cascade="all, delete-orphan")
    comments = db.relationship("Comment", cascade="all, delete-orphan", order_by="Comment.id")
    attachments = db.relationship("Attachment", cascade="all, delete-orphan", order_by="Attachment.id")

    @property
    def students(self):
        return [self.student, *self.teammates]

    @property
    def student_names(self):
        return ", ".join(s.full_name for s in self.students)

    @property
    def only_student(self):
        return None if self.teammates else self.student

    def set_students(self, students):
        if self.student not in students:
            self.student = students[0]
        self.teammates = [s for s in students if s is not self.student]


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
    task = db.relationship("Task", viewonly=True)
    uploader = db.relationship("User")


class FileBlob(db.Model):
    """Съдържанието на файл, когато сървърът няма постоянен диск (Vercel)."""
    name = db.Column(db.String(40), primary_key=True)
    data = db.deferred(db.Column(db.LargeBinary, nullable=False))


class RateHit(db.Model):
    """Опит за вход или регистрация. В базата, за да важи за всички процеси."""
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(120), nullable=False, index=True)
    at = db.Column(db.Float, nullable=False)
