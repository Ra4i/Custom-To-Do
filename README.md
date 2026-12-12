# Моите задачи

A website (interface in Bulgarian) for tracking competition deadlines between a teacher and students.
Flask, SQLite, Flask-Login, CSRF protection. Works on phones and computers.

## Roles

| Role | Can |
|---|---|
| Admin | Create registration codes for teachers and students. Cannot see student work. |
| Teacher | Create codes for their own students; add projects, tasks, deadlines and comments; see progress. |
| Student | Add own projects and tasks, mark them done, upload documentation, comment. |

There are no usernames or passwords, only two kinds of code:

- **Registration code** `XXXX-XXXX`: made by the admin or teacher for a named person, works once.
  A student code ties the student to one teacher.
- **Access code** `XXXX-XXXX-XXXX`: generated at registration, shown once to its owner and used to log in.
  Only its hash is stored.
A student cannot edit a teacher's deadline or delete anything the teacher added to.

## Reading files online

Files are shown page by page inside the site. DOCX and PPTX are first converted to PDF if
[LibreOffice](https://www.libreoffice.org/) is installed on the machine running the app;
otherwise only their text is shown.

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

- **Lost access code:** the admin opens **Кодове → Потребители → Нов код за достъп**.
  If the admin loses their own and is logged out: `flask --app app reset-access "Администратор"`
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

## Render + Neon (recommended: 20 MB uploads, Word/PowerPoint like the original)

Render runs the `Dockerfile` (with LibreOffice); the database and files live in Neon.

1. Create a free Neon project (Frankfurt) and copy the connection string.
2. Once, from your computer: set `$env:DATABASE_URL`, run `python move_to_postgres.py`,
   then `flask --app app reset-access "Full Name"` for each user.
3. Push the project to a **private** GitHub repository (`instance/` is git-ignored).
4. On render.com: New > Blueprint, pick the repository, paste `DATABASE_URL`.

Every `git push` deploys the new version. The free service sleeps after 15 idle minutes.

## Vercel + Neon

Vercel has no permanent disk, so the database and uploaded files live in Neon Postgres.
There, uploads are limited to 4 MB and Word/PowerPoint files show as text only.

One-time setup (PowerShell, in the project folder; needs Node.js):

1. Create a free project at neon.com, region **Frankfurt**, and copy its connection string.
2. Copy your data:

       pip install -r requirements.txt
       $env:DATABASE_URL = "postgresql://..."
       python move_to_postgres.py

3. Create new access codes for everyone who had one: `flask --app app reset-access "Full Name"`
4. Deploy:

       npx vercel login
       npx vercel link
       npx vercel env add DATABASE_URL production
       npx vercel env add SECRET_KEY production    # python -c "import secrets; print(secrets.token_hex(32))"
       npx vercel --prod

To update the site later, run `npx vercel --prod` again.

While `DATABASE_URL` is set, `run.py` and the `flask` commands use the **online** data.
Close the PowerShell window (or `Remove-Item Env:DATABASE_URL`) to go back to local.
Starting with no data instead of copying: `flask --app app admin-code`.

Run the tests on Postgres: set `TEST_DATABASE_URL` to an **empty test database** (it gets wiped).
