# Tasks

A web app for teachers and students to track competition projects, tasks, deadlines, and progress. The interface is in Bulgarian and works on phones and computers.

## Features

- **Admin:** create one-time registration codes for teachers and students. Admins cannot see student work.
- **Teacher:** create registration codes for their own students, add projects and tasks, set deadlines, leave comments, and follow progress.
- **Student:** add projects and tasks, mark tasks complete, upload documentation, and comment.
- Students cannot edit teacher-set deadlines or delete content added by a teacher.
- Users sign in with access codes; only a hash of each access code is stored.
- Files are displayed page by page in the app. DOCX and PPTX files are converted to PDF when LibreOffice is installed; otherwise, their text is displayed.

There are no usernames or passwords:

- A **registration code** (`XXXX-XXXX`) is created for a named person and can be used once. A student registration code connects the student to a teacher.
- An **access code** (`XXXX-XXXX-XXXX`) is generated during registration, shown once, and used for future sign-ins.

## Run locally

Requires Python 3.10 or newer.

### Windows

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

### Linux or macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

The console prints the admin registration code. Open <http://localhost:5000> and register as the admin. Then create a teacher code, and have the teacher create codes for their students.

To use the app from a phone on the same Wi-Fi, open `http://<computer IP>:5000` (find the IP with `ipconfig` on Windows). This connection uses plain HTTP; use it only on a trusted home network.

## Deploying online

### Render + Neon (recommended)

Render runs the app in Docker with LibreOffice. Neon stores the database and uploaded files.

1. Create a Neon project (Frankfurt) and copy its connection string.
2. From your computer, set `DATABASE_URL` and run the data migration:

   ```powershell
   $env:DATABASE_URL = "your Neon connection string"
   python move_to_postgres.py
   ```

3. Create a **public GitHub repository named `Tasks`** and push the project code. The local `instance/` folder is git-ignored; it contains the SQLite database and uploaded files.
4. On Render, choose **New > Blueprint** and select the repository. Set `DATABASE_URL` in the Render environment.
5. After deployment, create new access codes for users as needed:

   ```text
   flask --app app reset-access "Full Name"
   ```

The free Render service sleeps after 15 minutes of inactivity. The free Neon plan has storage limits; check the providers' current plans before deploying.

### Vercel + Neon

Vercel has no permanent disk, so the database and uploaded files must live in Neon Postgres. Uploads are limited to 4 MB, and Word/PowerPoint files are displayed as text instead of being converted to PDF.

1. Create a Neon project in Frankfurt and copy its connection string.
2. To copy existing data, run these commands from the project folder:

   ```powershell
   pip install -r requirements.txt
   $env:DATABASE_URL = "your Neon connection string"
   python move_to_postgres.py
   ```

3. Create new access codes for users who already had one:

   ```text
   flask --app app reset-access "Full Name"
   ```

4. Deploy with the Vercel CLI (requires Node.js):

   ```text
   npx vercel login
   npx vercel link
   npx vercel env add DATABASE_URL production
   npx vercel env add SECRET_KEY production
   npx vercel --prod
   ```

   Set `SECRET_KEY` to a securely generated random value, for example from `python -c "import secrets; print(secrets.token_hex(32))"`.

To deploy updates, run `npx vercel --prod` again. While `DATABASE_URL` is set in PowerShell, the app and Flask commands use the online database. Close that PowerShell window or run `Remove-Item Env:DATABASE_URL` to return to the local database.

For a new, empty database instead of a migration, create the initial admin code with:

```text
flask --app app admin-code
```

For Postgres tests, set `TEST_DATABASE_URL` to an **empty test database**. The test suite clears it.

### PythonAnywhere

These steps have not been tested on a real PythonAnywhere account. Its free plan has limited disk space, and the web app expires after one month unless renewed.

1. Upload the project zip in **Files**, then extract it in a Bash console:

   ```bash
   unzip Tasks.zip
   ```

2. Create a virtual environment and install dependencies:

   ```bash
   mkvirtualenv tasks --python=python3.13
   pip install -r Tasks/requirements.txt
   ```

3. In the **Web** tab, add a manual-configuration app with the same Python version, set its virtualenv to `tasks`, and enable **Force HTTPS**.
4. Replace the WSGI file contents with the following, changing `USERNAME` to your PythonAnywhere username:

   ```python
   import os, sys
   sys.path.insert(0, "/home/USERNAME/Tasks")
   os.environ["HTTPS"] = "1"
   os.environ["BEHIND_PROXY"] = "1"
   from app import create_app
   application = create_app()
   ```

5. Press **Reload**, then create the admin registration code:

   ```bash
   cd ~/Tasks && flask --app app admin-code
   ```

Register the admin right away. Back up the `instance/` folder regularly; it contains the local database, uploaded files, and secret key.

## Keep public code separate from private data

This repository is public. Do not commit real user data, uploaded documents, database files, credentials, or deployment secrets. Keep `instance/` and `.env` out of Git, and configure production secrets through your hosting provider's environment settings. Check the files selected for each commit before pushing.

## Tests

Install the development dependencies and run the test suite:

```text
pip install -r requirements-dev.txt
python -m pytest
```

## Current limitations

- No email or push notifications.
- No way to assign one competition to multiple students at once.
- Students cannot be moved to another teacher.
- Database migrations are not automatic; `create_all()` only creates missing tables.
