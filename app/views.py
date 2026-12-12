from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from .files import UploadError, delete_files, local_copy, save_upload
from .models import Attachment, Comment, Project, Role, Task, User, db, today
from .preview import extract_text, page_count, page_image, to_pdf
from .security import can_access_project, can_access_student, can_manage, roles_required

bp = Blueprint("views", __name__)


@bp.app_context_processor
def helpers():
    return {"can_manage": can_manage, "deadline_info": deadline_info, "progress": progress,
            "sorted_tasks": sorted_tasks}


def deadline_info(deadline, done=False):
    """CSS клас и текст според това колко време остава."""
    if done:
        return "done", "готово"
    days = (deadline - today()).days
    if days < 0:
        return "late", "просрочено с 1 ден" if days == -1 else f"просрочено с {-days} дни"
    if days == 0:
        return "soon", "днес"
    if days == 1:
        return "soon", "утре"
    return ("soon" if days <= 7 else "later"), f"остават {days} дни"


def progress(projects):
    tasks = [t for p in projects for t in p.tasks]
    return sum(t.done for t in tasks), len(tasks)


def upcoming(projects):
    """Всички незавършени срокове, най-близкият отгоре."""
    items = []
    for project in projects:
        if project.done:
            continue
        if project.deadline:
            items.append((project.deadline, project.name, project,
                          url_for("views.project", project_id=project.id)))
        items += [(t.deadline, t.title, project, url_for("views.task", task_id=t.id))
                  for t in project.tasks if t.deadline and not t.done]
    return sorted(items, key=lambda item: item[0])


def sorted_tasks(tasks):
    return sorted(tasks, key=lambda t: (t.done, t.deadline or date.max, t.id))


def stats(projects):
    """Числата за цветните карти най-горе."""
    open_deadlines = [item[0] for item in upcoming(projects)]
    now = today()
    return {"late": sum(d < now for d in open_deadlines),
            "week": sum(0 <= (d - now).days <= 7 for d in open_deadlines),
            "done": progress(projects)[0]}


def _sorted(projects):
    return sorted(projects, key=lambda p: (p.done, p.deadline or date.max, p.name))


def _project_or_403(project_id):
    project = db.get_or_404(Project, project_id)
    if not can_access_project(project):
        abort(403)
    return project


def _task_or_403(task_id):
    task = db.get_or_404(Task, task_id)
    _project_or_403(task.project_id)
    return task


def _back_to(project, default):
    """Връща потребителя на страницата, от която е подал формата."""
    back = request.form.get("back")
    if back == "home":
        return redirect(url_for("views.home", _anchor=f"project-{project.id}"))
    kind, _, number = (back or "").partition(":")
    if kind == "student" and number.isdecimal() and current_user.role == Role.TEACHER:
        return redirect(url_for("views.student", student_id=int(number),
                                _anchor=f"project-{project.id}"))
    return redirect(default)


def _read_form(title_field):
    """Общи полета на проект и задача. Връща None, ако има грешка."""
    title = request.form.get(title_field, "").strip()
    description = request.form.get("description", "").strip()
    raw_deadline = request.form.get("deadline", "").strip()
    if not 1 <= len(title) <= 120:
        flash("Напишете заглавие (до 120 знака).", "error")
        return None
    if len(description) > 5000:
        flash("Описанието е твърде дълго (до 5000 знака).", "error")
        return None
    try:
        deadline = date.fromisoformat(raw_deadline) if raw_deadline else None
    except ValueError:
        flash("Невалидна дата.", "error")
        return None
    return {title_field: title, "description": description, "deadline": deadline}


@bp.get("/")
@login_required
def home():
    if current_user.role == Role.ADMIN:
        return redirect(url_for("codes.index"))
    if current_user.role == Role.TEACHER:
        students = sorted(current_user.students, key=lambda s: s.full_name)
        # Отборният проект е у няколко ученици, но се показва веднъж.
        projects = _sorted(dict.fromkeys(p for s in students for p in s.all_projects))
        return render_template("teacher.html", students=students, deadlines=upcoming(projects),
                               projects=projects,
                               stats=stats(projects),
                               active={s.id: [p for p in _sorted(s.all_projects) if not p.done]
                                       for s in students})
    projects = _sorted(current_user.all_projects)
    return render_template("student.html", student=current_user, projects=projects,
                           deadlines=upcoming(projects), stats=stats(projects))


@bp.get("/students/<int:student_id>")
@roles_required(Role.TEACHER)
def student(student_id):
    student = db.get_or_404(User, student_id)
    if not can_access_student(student):
        abort(403)
    projects = _sorted(student.all_projects)
    return render_template("student.html", student=student, projects=projects,
                           deadlines=upcoming(projects), stats=stats(projects))


@bp.post("/students/<int:student_id>/projects")
@login_required
def new_project(student_id):
    student = db.get_or_404(User, student_id)
    if not can_access_student(student):
        abort(403)
    data = _read_form("name")
    if data is None:
        return redirect(url_for("views.home") if student.id == current_user.id
                        else url_for("views.student", student_id=student.id))
    project = Project(student=student, created_by=current_user, **data)
    db.session.add(project)
    db.session.commit()
    return redirect(url_for("views.project", project_id=project.id))


def _chosen_students():
    """Отметнатите ученици. Учителят може да избира само от своите."""
    wanted = set(request.form.getlist("student_ids", type=int))
    chosen = sorted((s for s in current_user.students if s.id in wanted), key=lambda s: s.full_name)
    if len(chosen) != len(wanted):
        abort(403)
    if not chosen:
        flash("Изберете поне един ученик.", "error")
    return chosen


@bp.post("/projects")
@roles_required(Role.TEACHER)
def new_team_project():
    students = _chosen_students()
    data = _read_form("name")
    if not students or data is None:
        return redirect(url_for("views.home"))
    project = Project(student=students[0], created_by=current_user, **data)
    project.set_students(students)
    db.session.add(project)
    db.session.commit()
    return redirect(url_for("views.project", project_id=project.id))


@bp.post("/projects/<int:project_id>/students")
@roles_required(Role.TEACHER)
def set_project_students(project_id):
    project = _project_or_403(project_id)
    students = _chosen_students()
    if students:
        project.set_students(students)
        db.session.commit()
        flash("Учениците в проекта са запазени.", "ok")
    return redirect(url_for("views.project", project_id=project.id))


@bp.get("/projects/<int:project_id>")
@login_required
def project(project_id):
    project = _project_or_403(project_id)
    return render_template("project.html", project=project)


@bp.post("/projects/<int:project_id>/edit")
@login_required
def edit_project(project_id):
    project = _project_or_403(project_id)
    if not can_manage(project):
        abort(403)
    data = _read_form("name")
    if data:
        for field, value in data.items():
            setattr(project, field, value)
        db.session.commit()
    return redirect(url_for("views.project", project_id=project.id))


@bp.post("/projects/<int:project_id>/toggle")
@login_required
def toggle_project(project_id):
    project = _project_or_403(project_id)
    project.done = not project.done
    db.session.commit()
    return redirect(url_for("views.project", project_id=project.id))


@bp.post("/projects/<int:project_id>/delete")
@login_required
def delete_project(project_id):
    project = _project_or_403(project_id)
    others = [*project.tasks, *project.attachments, *project.comments]
    # Ученик не може да изтрие проект, в който учителят вече е добавил нещо.
    if not can_manage(project) or (current_user.role == Role.STUDENT and (
            project.teammates or any(_owner_id(item) != current_user.id for item in others))):
        flash("Проектът е отборен или съдържа неща от други. Само учителят може да го изтрие.", "error")
        return redirect(url_for("views.project", project_id=project.id))
    stored = [a.stored_name for a in project.attachments]
    db.session.delete(project)
    db.session.commit()
    delete_files(stored)
    return redirect(url_for("views.home"))


def _owner_id(item):
    for field in ("created_by_id", "uploader_id", "author_id"):
        if hasattr(item, field):
            return getattr(item, field)


@bp.post("/projects/<int:project_id>/tasks")
@login_required
def new_task(project_id):
    project = _project_or_403(project_id)
    data = _read_form("title")
    if data:
        db.session.add(Task(project=project, created_by=current_user, **data))
        db.session.commit()
    return _back_to(project, url_for("views.project", project_id=project.id))


@bp.post("/tasks")
@roles_required(Role.TEACHER)
def quick_task():
    """Задача от началната страница: към съществуващ или нов проект на ученик."""
    data = _read_form("title")
    if data is None:
        return redirect(url_for("views.home"))
    kind, _, number = request.form.get("target", "").partition(":")
    if kind not in ("project", "student") or not number.isdecimal():
        flash("Изберете ученик и проект.", "error")
        return redirect(url_for("views.home"))

    if kind == "project":
        project = _project_or_403(int(number))
    else:
        student = db.get_or_404(User, int(number))
        if not can_access_student(student):
            abort(403)
        name = request.form.get("project_name", "").strip()
        if not 1 <= len(name) <= 120:
            flash("Напишете име на новия проект (до 120 знака).", "error")
            return redirect(url_for("views.home"))
        project = Project(name=name, student=student, created_by=current_user)

    db.session.add(Task(project=project, created_by=current_user, **data))
    db.session.commit()
    flash(f"Задачата е добавена за {project.student.full_name}.", "ok")
    return redirect(url_for("views.home"))


@bp.get("/tasks/<int:task_id>")
@login_required
def task(task_id):
    return render_template("task.html", task=_task_or_403(task_id))


@bp.post("/tasks/<int:task_id>/edit")
@login_required
def edit_task(task_id):
    task = _task_or_403(task_id)
    if not can_manage(task):
        abort(403)
    data = _read_form("title")
    if data:
        for field, value in data.items():
            setattr(task, field, value)
        db.session.commit()
    return redirect(url_for("views.task", task_id=task.id))


@bp.post("/tasks/<int:task_id>/toggle")
@login_required
def toggle_task(task_id):
    task = _task_or_403(task_id)
    task.done = not task.done
    db.session.commit()
    if request.form.get("back") == "project":
        return redirect(url_for("views.project", project_id=task.project_id))
    return _back_to(task.project, url_for("views.task", task_id=task.id))


@bp.post("/tasks/<int:task_id>/delete")
@login_required
def delete_task(task_id):
    task = _task_or_403(task_id)
    others = [*task.attachments, *task.comments]
    if not can_manage(task) or (current_user.role == Role.STUDENT and any(
            _owner_id(item) != current_user.id for item in others)):
        flash("Задачата съдържа неща от учителя и само той може да я изтрие.", "error")
        return redirect(url_for("views.task", task_id=task.id))
    project_id = task.project_id
    stored = [a.stored_name for a in task.attachments]
    db.session.delete(task)
    db.session.commit()
    delete_files(stored)
    return redirect(url_for("views.project", project_id=project_id))


def _target():
    """Коментар или файл се закача към проект, по желание и към негова задача."""
    task_id = request.form.get("task_id", type=int)
    if task_id:
        task = _task_or_403(task_id)
        return task.project, task, url_for("views.task", task_id=task.id)
    project = _project_or_403(request.form.get("project_id", type=int) or 0)
    return project, None, url_for("views.project", project_id=project.id)


@bp.post("/comments")
@login_required
def new_comment():
    project, task, back = _target()
    text = request.form.get("text", "").strip()
    if not 1 <= len(text) <= 2000:
        flash("Коментарът трябва да е от 1 до 2000 знака.", "error")
    else:
        db.session.add(Comment(text=text, project_id=project.id,
                               task_id=task.id if task else None, author=current_user))
        db.session.commit()
    return redirect(back)


@bp.post("/files")
@login_required
def upload():
    project, task, back = _target()
    try:
        name, stored, size = save_upload(request.files.get("file"))
    except UploadError as error:
        flash(str(error), "error")
        return redirect(back)
    db.session.add(Attachment(original_name=name, stored_name=stored, size=size,
                              project_id=project.id, task_id=task.id if task else None,
                              uploader=current_user))
    db.session.commit()
    flash("Файлът е качен.", "ok")
    return redirect(back)


def _attachment_or_403(file_id):
    attachment = db.get_or_404(Attachment, file_id)
    _project_or_403(attachment.project_id)
    return attachment


@bp.get("/files/<int:file_id>")
@login_required
def download(file_id):
    attachment = _attachment_or_403(file_id)
    path = local_copy(attachment.stored_name)
    if not path.is_file():
        abort(404)
    return send_file(path.resolve(), as_attachment=True, download_name=attachment.original_name)


def _stored_file(file_id):
    attachment = _attachment_or_403(file_id)
    path = local_copy(attachment.stored_name)
    if not path.is_file():
        abort(404)
    return attachment, path


def _as_pdf(path):
    return path if path.suffix == ".pdf" else to_pdf(path)


@bp.get("/files/<int:file_id>/view")
@login_required
def view_file(file_id):
    attachment, path = _stored_file(file_id)
    pdf = _as_pdf(path)
    pages = page_count(pdf) if pdf else 0
    # Без LibreOffice (или при повреден файл) остава само текстът.
    sections = [] if pages or path.suffix == ".pdf" else extract_text(path)
    return render_template("preview.html", attachment=attachment, pages=pages, sections=sections)


@bp.get("/files/<int:file_id>/page/<int:number>.png")
@login_required
def file_page(file_id, number):
    attachment, path = _stored_file(file_id)
    pdf = _as_pdf(path)
    if pdf is None or not 1 <= number <= page_count(pdf):
        abort(404)
    return send_file(page_image(pdf, number).resolve(), mimetype="image/png")


@bp.post("/files/<int:file_id>/delete")
@login_required
def delete_file(file_id):
    attachment = _attachment_or_403(file_id)
    if attachment.uploader_id != current_user.id:
        abort(403)
    back = (url_for("views.task", task_id=attachment.task_id) if attachment.task_id
            else url_for("views.project", project_id=attachment.project_id))
    stored = attachment.stored_name
    db.session.delete(attachment)
    db.session.commit()
    delete_files([stored])
    return redirect(back)
