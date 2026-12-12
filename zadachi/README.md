# Моите задачи

A website (interface in Bulgarian) for tracking competition deadlines between a teacher and students.
Flask, SQLite, Flask-Login, CSRF protection. Works on phones and computers.

## Roles

| Role | Can |
|---|---|
| Admin | Create registration codes for teachers and students. Cannot see student work. |
| Teacher | Create codes for their own students; add projects, tasks, deadlines and comments; see progress. |
| Student | Add own projects and tasks, mark them done, upload documentation, comment. |

Codes look like `XXXX-XXXX`, work once, and a student code ties the student to one teacher.
A student cannot edit a teacher's deadline or delete anything the teacher added to.

## Run on your computer (Windows)

Needs Python 3.10 or newer.

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

On Linux/macOS use `python3 -m venv .venv` and `source .venv/bin/activate`.

1. The console prints the **admin code**. Open http://localhost:5000 and register with it.
2. As admin, create a teacher code and send it to your teacher.
3. The teacher creates a student code for each student.

**From a phone on the same Wi-Fi:** open `http://<computer IP>:5000` (find the IP with `ipconfig`).
This is plain HTTP, so use it only on your home network.

## Put it online (PythonAnywhere)

These steps have not been tried on a real account.
The free plan gives 512 MB of disk, and the web app expires after 1 month unless you renew it.

1. Create an account, upload the zip in **Files**, then in a Bash console: `unzip zadachi.zip`
2. `mkvirtualenv zadachi --python=python3.13` then `pip install -r zadachi/requirements.txt`
3. **Web** tab: add a new app, choose **Manual configuration** with the same Python version,
   and set **Virtualenv** to `zadachi`. Turn on **Force HTTPS**.
4. Replace the contents of the WSGI file with (change `USERNAME`):

   ```python
   import os, sys
   sys.path.insert(0, "/home/USERNAME/zadachi")
   os.environ["HTTPS"] = "1"
   os.environ["BEHIND_PROXY"] = "1"
   from app import create_app
   application = create_app()
   ```
5. Press **Reload**. Get the admin code: `cd ~/zadachi && flask --app app admin-code`

Register the admin right away.

## Everyday maintenance

- **Forgotten password:** `flask --app app reset-password <username>`
- **Backup:** copy the `instance/` folder (database, uploaded files and secret key).
- **Changed the models?** There are no migrations yet. `create_all()` only creates missing tables.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest
```

## Not included yet

Email or push reminders, assigning one competition to several students at once,
moving a student to another teacher, database migrations.
