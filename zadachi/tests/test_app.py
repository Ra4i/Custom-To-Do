import io
import re
import zipfile
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import create_app, ensure_admin_code
from app.models import Attachment, Project, RegistrationCode, Task, User, db, today


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATA_DIR": str(tmp_path),
                       "WTF_CSRF_ENABLED": False, "RATE_LIMIT": False})


def register(app, code, username):
    client = app.test_client()
    response = client.post("/register", data={
        "code": code, "username": username, "full_name": username.title(),
        "password": "secret-pass", "password2": "secret-pass"})
    return client, response


def make_code(app, client, **form):
    client.post("/codes/new", data=form)
    with app.app_context():
        return db.session.scalar(select(RegistrationCode).order_by(RegistrationCode.id.desc())).code


@pytest.fixture
def people(app):
    with app.app_context():
        admin_code = ensure_admin_code()
    admin, _ = register(app, admin_code, "admin")
    teacher, _ = register(app, make_code(app, admin, role="teacher"), "teacher")
    other_teacher, _ = register(app, make_code(app, admin, role="teacher"), "teacher2")
    student, _ = register(app, make_code(app, teacher), "student")
    other_student, _ = register(app, make_code(app, other_teacher), "student2")
    with app.app_context():
        ids = {u.username: u.id for u in db.session.scalars(select(User))}
    return {"admin": admin, "teacher": teacher, "other_teacher": other_teacher,
            "student": student, "other_student": other_student, "ids": ids}


def new_project(app, client, student_id, name="AquaSmart", **extra):
    client.post(f"/students/{student_id}/projects", data={"name": name, **extra})
    with app.app_context():
        return db.session.scalar(select(Project.id).where(Project.name == name))


def docx_bytes():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", "<w/>")
    return buffer.getvalue()


def upload(client, project_id, name, content):
    return client.post("/files", data={"project_id": project_id,
                                       "file": (io.BytesIO(content), name)},
                       content_type="multipart/form-data", follow_redirects=True)


def test_code_format_and_single_use(app, people):
    code = make_code(app, people["teacher"])
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code)
    _, first = register(app, code.lower(), "first")
    _, second = register(app, code, "second")
    assert first.status_code == 302
    assert "Невалиден или вече използван код" in second.get_data(as_text=True)


def test_admin_code_disappears_after_admin_registers(app, people):
    with app.app_context():
        assert ensure_admin_code() is None


def test_student_is_linked_to_the_teacher_who_made_the_code(app, people):
    with app.app_context():
        student = db.session.get(User, people["ids"]["student"])
        assert student.teacher_id == people["ids"]["teacher"]


def test_teacher_cannot_choose_the_role(app, people):
    code = make_code(app, people["teacher"], role="teacher")
    with app.app_context():
        assert db.session.scalar(select(RegistrationCode.role).where(
            RegistrationCode.code == code)) == "student"
    assert people["student"].post("/codes/new").status_code == 403


def test_outsiders_cannot_see_or_change_a_project(app, people):
    project_id = new_project(app, people["student"], people["ids"]["student"])
    upload(people["student"], project_id, "doc.pdf", b"%PDF-1.7 test")
    with app.app_context():
        file_id = db.session.scalar(select(Attachment.id))
    for who in ("other_teacher", "other_student", "admin"):
        client = people[who]
        assert client.get(f"/projects/{project_id}").status_code == 403
        assert client.get(f"/files/{file_id}").status_code == 403
        assert client.post(f"/projects/{project_id}/tasks", data={"title": "x"}).status_code == 403
        assert client.post("/comments", data={"project_id": project_id, "text": "x"}).status_code == 403
    assert people["teacher"].get(f"/files/{file_id}").data.startswith(b"%PDF-")


def test_teacher_deadline_reaches_student_and_student_cannot_change_it(app, people):
    project_id = new_project(app, people["teacher"], people["ids"]["student"])
    soon = (today() + timedelta(days=3)).isoformat()
    people["teacher"].post(f"/projects/{project_id}/tasks",
                           data={"title": "Документация", "deadline": soon})
    with app.app_context():
        task_id = db.session.scalar(select(Task.id))

    home = people["student"].get("/").get_data(as_text=True)
    assert "Документация" in home and "остават 3 дни" in home
    assert people["student"].post(f"/tasks/{task_id}/edit", data={"title": "x"}).status_code == 403
    people["student"].post(f"/tasks/{task_id}/delete")
    people["student"].post(f"/projects/{project_id}/delete")
    with app.app_context():
        assert db.session.get(Task, task_id) is not None


@pytest.mark.parametrize("name, content, accepted", [
    ("Документация.pdf", b"%PDF-1.7 test", True),
    ("report.docx", docx_bytes(), True),
    ("virus.exe", b"MZ", False),
    ("fake.pdf", b"<html>", False),
    ("fake.pptx", docx_bytes(), False),
])
def test_upload_validation(app, people, name, content, accepted):
    project_id = new_project(app, people["student"], people["ids"]["student"])
    upload(people["student"], project_id, name, content)
    with app.app_context():
        assert (db.session.scalar(select(Attachment)) is not None) == accepted


def test_deleting_a_project_removes_its_files(app, people, tmp_path):
    project_id = new_project(app, people["student"], people["ids"]["student"])
    upload(people["student"], project_id, "doc.pdf", b"%PDF-1.7 test")
    assert len(list((tmp_path / "uploads").iterdir())) == 1
    people["student"].post(f"/projects/{project_id}/delete")
    assert list((tmp_path / "uploads").iterdir()) == []


def test_csrf_and_rate_limit(tmp_path):
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path)})
    assert app.test_client().post("/login", data={}).status_code == 400
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    statuses = [client.post("/login", data={"username": "a"}).status_code for _ in range(12)]
    assert statuses[-1] == 429
