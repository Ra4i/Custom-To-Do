"""Преглед на файлове в сайта.

PDF страниците се превръщат в картинки, а DOCX и PPTX първо минават през
LibreOffice, за да изглеждат като оригинала.
"""
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pypdfium2 as pdfium

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
MAX_XML = 10 * 1024 * 1024  # пази от "zip бомби"
MAX_PAGES = 100
PAGE_WIDTH = 1400  # пиксели - четливо и на голям екран
_pdfium_lock = threading.Lock()  # PDFium не е безопасен за няколко нишки
_office_lock = threading.Lock()  # по едно LibreOffice наведнъж, заради паметта
CONVERT_TIMEOUT = 180  # секунди; безплатните сървъри са бавни


def find_libreoffice():
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    # На Windows LibreOffice обикновено не е в PATH.
    windows = Path("C:/Program Files/LibreOffice/program/soffice.exe")
    return str(windows) if windows.is_file() else None


def to_pdf(source):
    """Прави PDF копие до оригинала. Връща пътя или None, ако не може."""
    target = source.with_name(source.name + ".pdf")
    if target.is_file():
        return target
    office = find_libreoffice()
    if office is None:
        return None
    with _office_lock:
        if target.is_file():  # друга заявка го е направила, докато чакахме
            return target
        with tempfile.TemporaryDirectory() as work:
            profile = (Path(work) / "profile").as_uri()
            try:
                subprocess.run(
                    [office, f"-env:UserInstallation={profile}", "--headless",
                     "--convert-to", "pdf", "--outdir", work, str(source.resolve())],
                    check=True, capture_output=True, timeout=CONVERT_TIMEOUT)
                shutil.move(Path(work) / (source.stem + ".pdf"), target)
            except (OSError, subprocess.SubprocessError):
                return None
    return target


def page_count(pdf):
    """Брой страници за показване. 0, ако PDF файлът е повреден."""
    with _pdfium_lock:
        try:
            document = pdfium.PdfDocument(pdf)
        except pdfium.PdfiumError:
            return 0
        try:
            return min(len(document), MAX_PAGES)
        finally:
            document.close()


def page_image(pdf, number):
    """PNG на страница (от 1). Прави се веднъж и се пази."""
    target = pdf.with_name(f"{pdf.name}.{number}.png")
    with _pdfium_lock:
        if not target.is_file():
            document = pdfium.PdfDocument(pdf)
            try:
                page = document[number - 1]
                bitmap = page.render(scale=PAGE_WIDTH / page.get_width())
                bitmap.to_pil().save(target, "PNG")
            finally:
                document.close()
    return target


def extract_text(source):
    """[(заглавие, [редове])] - само текстът, без снимки и оформление."""
    try:
        with zipfile.ZipFile(source) as archive:
            if source.suffix == ".docx":
                return [(None, _paragraphs(archive, "word/document.xml", WORD))]
            slides = sorted(
                (name for name in archive.namelist()
                 if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                key=lambda name: int(re.findall(r"\d+", name)[0]))
            return [(f"Слайд {number}", _paragraphs(archive, name, DRAW))
                    for number, name in enumerate(slides, 1)]
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, ValueError):
        return []


def _paragraphs(archive, name, namespace):
    if archive.getinfo(name).file_size > MAX_XML:
        raise ValueError("too large")
    root = ElementTree.fromstring(archive.read(name))
    lines = ("".join(t.text or "" for t in p.iter(namespace + "t"))
             for p in root.iter(namespace + "p"))
    return [line for line in lines if line.strip()]
