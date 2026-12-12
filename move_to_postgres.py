"""Копира данните от instance/ в Postgres. Пуска се веднъж, от вашия компютър.

    $env:DATABASE_URL = "postgresql://..."
    python move_to_postgres.py
"""
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, inspect, select, text

from app import create_app
from app.models import FileBlob, db

SOURCE = Path(__file__).parent / "instance"
TABLES = ["user", "registration_code", "project", "project_teammate", "task", "comment", "attachment"]


def main():
    if not os.environ.get("DATABASE_URL"):
        sys.exit("Задайте DATABASE_URL.")
    if not (SOURCE / "app.db").is_file():
        sys.exit("Няма instance/app.db в тази папка.")
    source = create_engine(f"sqlite:///{(SOURCE / 'app.db').resolve()}")
    app = create_app()  # създава таблиците в Postgres

    with app.app_context(), source.connect() as old, db.engine.begin() as new:
        tables = db.metadata.tables
        if new.scalar(select(func.count()).select_from(tables["user"])):
            sys.exit("В Postgres вече има потребители. Нищо не е копирано.")
        new.execute(tables["registration_code"].delete())  # кодът, създаден от празен сайт

        existing = set(inspect(old).get_table_names())
        teacher_of = {}
        for name in TABLES:
            if name not in existing:
                continue
            table = tables[name]
            rows = [dict(row) for row in old.execute(select(table)).mappings()]
            if name == "user":  # учителят може да е след ученика
                for row in rows:
                    teacher_of[row["id"]], row["teacher_id"] = row["teacher_id"], None
            if rows:
                new.execute(table.insert(), rows)
            print(f"{name}: {len(rows)}")

        users = tables["user"]
        for user_id, teacher_id in teacher_of.items():
            if teacher_id:
                new.execute(users.update().where(users.c.id == user_id).values(teacher_id=teacher_id))

        attachments = tables["attachment"]
        for stored, original in old.execute(select(attachments.c.stored_name, attachments.c.original_name)):
            path = SOURCE / "uploads" / stored
            if not path.is_file():
                print(f"Липсва файл: {original}")
                continue
            data = path.read_bytes()
            if len(data) > 4 * 1024 * 1024:
                print(f"Над 4 MB, няма да може да се свали от Vercel: {original}")
            new.execute(FileBlob.__table__.insert().values(name=stored, data=data))

        # Следващите записи трябва да продължат след копираните номера.
        for name in TABLES:
            if "id" in tables[name].c:
                new.execute(text(
                    f"SELECT setval(pg_get_serial_sequence('\"{name}\"', 'id'), "
                    f"COALESCE((SELECT MAX(id) FROM \"{name}\"), 0) + 1, false)"))
    print("Готово.")


if __name__ == "__main__":
    main()
