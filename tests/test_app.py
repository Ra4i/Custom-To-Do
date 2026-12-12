import io
import os
import re
import zipfile
from datetime import timedelta
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import select

from app import create_app, ensure_admin_code
from app.models import Attachment, FileBlob, Project, RegistrationCode, Task, User, db, today


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path, WTF_CSRF_ENABLED=False, RATE_LIMIT=False)


def make_app(tmp_path, **config):
    """SQLite по подразбиране. TEST_DATABASE_URL пуска същите тестове на Postgres."""
    url = os.environ.get("TEST_DATABASE_URL")
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path), "DATABASE_URL": url, **config})
    if url:
        with app.app_context():
            db.drop_all()
            db.create_all()
    return app


def register(app, code):
    client = app.test_client()
    response = client.post("/register", data={"code": code})
    return client, response


def access_code_from(response):
    return re.search(r'id="access-code">([A-Z2-9-]+)<', response.get_data(as_text=True)).group(1)


def make_code(app, client, **form):
    client.post("/codes/new", data={"full_name": "Test Person", **form})
    with app.app_context():
        return db.session.scalar(select(RegistrationCode).order_by(RegistrationCode.id.desc())).code


@pytest.fixture
def people(app):
    with app.app_context():
        admin_code = ensure_admin_code()
    admin, _ = register(app, admin_code)
    ids, clients = {}, {"admin": admin}
    for name, creator, form in [
            ("teacher", "admin", {"role": "teacher"}), ("other_teacher", "admin", {"role": "teacher"}),
            ("student", "teacher", {}), ("other_student", "other_teacher", {})]:
        code = make_code(app, clients[creator], full_name=name, **form)
        clients[name], _ = register(app, code)
        with app.app_context():
            ids[name] = db.session.scalar(select(User.id).where(User.full_name == name))
    return {**clients, "ids": ids}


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
    _, first = register(app, code.lower().replace("-", ""))
    _, second = register(app, code)
    assert first.status_code == 200 and access_code_from(first)
    assert "Невалиден или вече използван код" in second.get_data(as_text=True)


def test_login_needs_the_private_code_not_the_invite(app, people):
    invite = make_code(app, people["teacher"])
    _, response = register(app, invite)
    access_code = access_code_from(response)
    assert re.fullmatch(r"([A-Z2-9]{4}-){2}[A-Z2-9]{4}", access_code)

    client = app.test_client()
    assert client.post("/login", data={"code": invite}).status_code == 200
    assert client.post("/login", data={"code": access_code.lower()}).status_code == 302
    with app.app_context():
        assert db.session.scalar(select(User).where(User.access_hash == access_code)) is None


def test_new_access_code_ends_old_sessions(app, people):
    assert people["student"].get("/").status_code == 200
    with app.app_context():
        db.session.get(User, people["ids"]["student"]).issue_access_code()
        db.session.commit()
    assert people["student"].get("/").status_code == 302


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
    app = make_app(tmp_path)
    assert app.test_client().post("/login", data={}).status_code == 400
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    statuses = [client.post("/login", data={"code": "a"}).status_code for _ in range(11)]
    assert statuses == [200] * 10 + [429]


def test_rate_limit_counts_only_failures(tmp_path):
    app = make_app(tmp_path, WTF_CSRF_ENABLED=False)
    with app.app_context():
        admin_code = ensure_admin_code()
    admin, response = register(app, admin_code)
    access_code = access_code_from(response)
    for _ in range(12):
        _, response = register(app, make_code(app, admin, role="teacher"))
        assert 'id="access-code"' in response.get_data(as_text=True)

    client = app.test_client()
    assert [client.post("/login", data={"code": "a"}).status_code for _ in range(9)] == [200] * 9
    logins = [app.test_client().post("/login", data={"code": access_code}).status_code for _ in range(25)]
    assert logins == [302] * 25


def test_rate_limit_forgets_old_failures(tmp_path, monkeypatch):
    app = make_app(tmp_path, WTF_CSRF_ENABLED=False)
    clock = [1000.0]
    monkeypatch.setattr("app.security.time", SimpleNamespace(monotonic=lambda: clock[0]))
    client = app.test_client()
    client.post("/register", data={"code": "a"})
    for _ in range(10):
        client.post("/login", data={"code": "a"})
    assert client.post("/login", data={"code": "a"}).status_code == 429

    clock[0] += 301
    assert client.post("/login", data={"code": "a"}).status_code == 200
    # Старите опити и празният ключ на регистрацията са изчистени.
    assert app.extensions["rate_limit"].counts == {"auth.login:127.0.0.1": 1}


def test_teacher_adds_task_from_home_page(app, people):
    target = f"student:{people['ids']['student']}"
    form = {"target": target, "project_name": "Олимпиада", "title": "Есе"}
    assert people["other_teacher"].post("/tasks", data=form).status_code == 403
    assert people["student"].post("/tasks", data=form).status_code == 403
    people["teacher"].post("/tasks", data=form)
    with app.app_context():
        project_id = db.session.scalar(select(Project.id))
    people["teacher"].post("/tasks", data={"target": f"project:{project_id}", "title": "Презентация"})
    assert people["other_teacher"].post(
        "/tasks", data={"target": f"project:{project_id}", "title": "x"}).status_code == 403
    with app.app_context():
        assert db.session.scalars(select(Task.title).order_by(Task.id)).all() == ["Есе", "Презентация"]
        assert len(db.session.scalars(select(Project)).all()) == 1


def test_only_admin_can_reset_access_codes(app, people):
    url = f"/codes/users/{people['ids']['student']}/reset"
    assert people["teacher"].post(url).status_code == 403
    assert people["student"].post(url).status_code == 403
    new_code = access_code_from(people["admin"].post(url))
    assert people["student"].get("/").status_code == 302  # старата сесия е прекратена
    assert app.test_client().post("/login", data={"code": new_code}).status_code == 302


def test_admin_stays_signed_in_after_resetting_own_code(app, people):
    with app.app_context():
        admin_id = db.session.scalar(select(User.id).where(User.role == "admin"))
    people["admin"].post(f"/codes/users/{admin_id}/reset")
    assert people["admin"].get("/codes/").status_code == 200


def test_teacher_sees_and_adds_tasks_in_a_students_own_project(app, people):
    project_id = new_project(app, people["student"], people["ids"]["student"])
    response = people["teacher"].post(f"/projects/{project_id}/tasks",
                                      data={"title": "Отчет", "back": "home"})
    assert response.location.endswith(f"/#project-{project_id}")
    assert "Отчет" in people["teacher"].get("/").get_data(as_text=True)
    assert "Отчет" in people["student"].get("/").get_data(as_text=True)


@pytest.mark.parametrize("name, part, xml", [
    ("doc.docx", "word/document.xml",
     '<d xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
     "<w:p><w:r><w:t>Увод</w:t></w:r></w:p></d>"),
    ("deck.pptx", "ppt/presentation.xml", "<p/>"),
])
def test_files_can_be_read_online(app, people, monkeypatch, name, part, xml):
    monkeypatch.setattr("app.preview.find_libreoffice", lambda: None)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(part, xml)
        if name.endswith(".pptx"):
            archive.writestr("ppt/slides/slide1.xml",
                             '<s xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                             "<a:p><a:r><a:t>Увод</a:t></a:r></a:p></s>")
    project_id = new_project(app, people["student"], people["ids"]["student"])
    upload(people["student"], project_id, name, buffer.getvalue())
    with app.app_context():
        file_id = db.session.scalar(select(Attachment.id))
    assert "Увод" in people["teacher"].get(f"/files/{file_id}/view").get_data(as_text=True)
    assert people["other_teacher"].get(f"/files/{file_id}/view").status_code == 403


def test_pdf_pages_are_shown_inside_the_site(app, people, tmp_path):
    buffer = io.BytesIO()
    first, second = Image.new("RGB", (200, 280), "white"), Image.new("RGB", (200, 280), "white")
    first.save(buffer, "PDF", save_all=True, append_images=[second])
    project_id = new_project(app, people["student"], people["ids"]["student"])
    upload(people["student"], project_id, "a.pdf", buffer.getvalue())
    with app.app_context():
        file_id = db.session.scalar(select(Attachment.id))
    url = f"/files/{file_id}/page/2.png"

    page = people["teacher"].get(f"/files/{file_id}/view").get_data(as_text=True)
    assert url in page and "Назад" in page
    assert people["teacher"].get(url).data.startswith(b"\x89PNG")
    assert people["teacher"].get(f"/files/{file_id}/page/3.png").status_code == 404
    assert people["other_teacher"].get(url).status_code == 403

    people["student"].post(f"/projects/{project_id}/delete")
    assert list((tmp_path / "uploads").iterdir()) == []

def crawl(client):
    """Отваря всяка връзка, започвайки от началната страница."""
    queue, pages = ["/"], {}
    while queue:
        url = queue.pop()
        if url in pages:
            continue
        response = client.get(url, follow_redirects=True)
        assert response.status_code == 200, url
        pages[url] = response.get_data(as_text=True) if response.mimetype == "text/html" else ""
        queue += [link.split("#")[0] for link in re.findall(r'href="(/[^"]*)"', pages[url])
                  if not link.startswith("/static/")]
    return pages


def test_every_page_is_reachable_and_leads_back(app, people, monkeypatch):
    monkeypatch.setattr("app.preview.find_libreoffice", lambda: None)
    student_id = people["ids"]["student"]
    project_id = new_project(app, people["student"], student_id)
    people["student"].post(f"/projects/{project_id}/tasks", data={"title": "Задача"})
    with app.app_context():
        task_id = db.session.scalar(select(Task.id))
    people["student"].post("/files", data={"task_id": task_id,
                           "file": (io.BytesIO(docx_bytes()), "a.docx")},
                           content_type="multipart/form-data")
    with app.app_context():
        file_id = db.session.scalar(select(Attachment.id))

    inner = {f"/projects/{project_id}", f"/tasks/{task_id}", f"/files/{file_id}/view"}
    expected = {"student": inner, "teacher": inner | {f"/students/{student_id}", "/codes/"},
                "admin": {"/codes/"}}
    for who, urls in expected.items():
        pages = crawl(people[who])
        assert urls <= pages.keys(), (who, urls - pages.keys())
        for url, html in pages.items():
            if html:
                assert 'href="/"' in html, (who, url)


def test_team_project(app, people):
    ids = people["ids"]
    code = make_code(app, people["teacher"], full_name="mate")
    mate, _ = register(app, code)
    with app.app_context():
        mate_id = db.session.scalar(select(User.id).where(User.full_name == "mate"))

    # Учител не може да добави чужд ученик, нито ученик да разпределя.
    foreign = {"name": "Отбор", "student_ids": [ids["student"], ids["other_student"]]}
    assert people["teacher"].post("/projects", data=foreign).status_code == 403
    assert people["student"].post("/projects", data=foreign).status_code == 403

    people["teacher"].post("/projects", data={"name": "Отбор", "student_ids": [ids["student"], mate_id]})
    with app.app_context():
        project_id = db.session.scalar(select(Project.id))
    url = f"/projects/{project_id}"
    for member in (people["student"], mate):
        assert member.get(url).status_code == 200
        assert "Отбор" in member.get("/").get_data(as_text=True)
    assert people["other_student"].get(url).status_code == 403
    assert people["teacher"].get("/").get_data(as_text=True).count(f'id="project-{project_id}"') == 1

    # Махнатият ученик губи достъп, дори да е бил първи в проекта.
    people["teacher"].post(f"{url}/students", data={"student_ids": [mate_id]})
    assert people["student"].get(url).status_code == 403
    assert mate.get(url).status_code == 200

    people["teacher"].post(f"{url}/delete")
    with app.app_context():
        assert db.session.scalar(select(Project)) is None


def test_files_survive_an_empty_disk(app, people, tmp_path):
    """На Vercel дискът се трие, файлът трябва да идва от базата."""
    app.config["FILES_IN_DB"] = True
    project_id = new_project(app, people["student"], people["ids"]["student"])
    upload(people["student"], project_id, "a.pdf", b"%PDF-1.7 test")
    for copy in (tmp_path / "uploads").iterdir():
        copy.unlink()
    with app.app_context():
        file_id = db.session.scalar(select(Attachment.id))
    assert people["teacher"].get(f"/files/{file_id}").data == b"%PDF-1.7 test"
    people["student"].post(f"/projects/{project_id}/delete")
    with app.app_context():
        assert db.session.scalar(select(FileBlob.name)) is None


def test_render_uses_visitor_address(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("SECRET_KEY", "x" * 32)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "r.db"))
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path), "WTF_CSRF_ENABLED": False})
    assert app.config["SESSION_COOKIE_SECURE"] and app.config["MAX_UPLOAD_MB"] == 20

    def wrong_login(address):
        return app.test_client().post("/login", data={"code": "AAAA-AAAA-AAAA"},
                                      headers={"CF-Connecting-IP": address}).status_code

    assert [wrong_login("203.0.113.1") for _ in range(11)] == [200] * 10 + [429]
    assert wrong_login("203.0.113.2") == 200
    assert wrong_login("203.0.113.1") == 429
