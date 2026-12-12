FROM python:3.13-slim

# LibreOffice (без графичен интерфейс) и шрифтове със същите размери като Calibri,
# Cambria, Arial и Times, за да изглеждат документите като оригинала.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libreoffice-writer-nogui libreoffice-impress-nogui \
        fonts-dejavu fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY run.py .

RUN useradd --create-home site
USER site
CMD ["python", "run.py"]
