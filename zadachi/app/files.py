import uuid
import zipfile
from pathlib import Path

from flask import current_app

# разширение -> файл, който задължително присъства в истински Office документ
OFFICE_MARKERS = {".docx": "word/document.xml", ".pptx": "ppt/presentation.xml"}


class UploadError(ValueError):
    pass


def save_upload(upload):
    """Проверява и записва файл. Връща (оригинално име, име на диска, размер)."""
    if upload is None or not upload.filename:
        raise UploadError("Изберете файл.")
    name = upload.filename.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable())
    suffix = Path(name).suffix.lower()
    if suffix != ".pdf" and suffix not in OFFICE_MARKERS:
        raise UploadError("Позволени са само PDF, DOCX и PPTX файлове.")
    if not _content_matches(upload.stream, suffix):
        raise UploadError("Съдържанието на файла не отговаря на разширението му.")

    name = Path(name).stem[:190] + suffix
    stored = uuid.uuid4().hex + suffix
    path = file_path(stored)
    upload.stream.seek(0)
    upload.save(path)
    return name, stored, path.stat().st_size


def _content_matches(stream, suffix):
    stream.seek(0)
    if suffix == ".pdf":
        return stream.read(5) == b"%PDF-"
    try:
        with zipfile.ZipFile(stream) as archive:
            return OFFICE_MARKERS[suffix] in archive.namelist()
    except zipfile.BadZipFile:
        return False


def file_path(stored_name):
    return Path(current_app.config["UPLOAD_DIR"]) / stored_name


def delete_files(stored_names):
    for name in stored_names:
        file_path(name).unlink(missing_ok=True)
