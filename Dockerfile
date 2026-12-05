FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      poppler-utils tesseract-ocr nodejs npm \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ /srv/app/
COPY samples/ /srv/samples/
COPY frontend/ /srv/frontend/
RUN npm --prefix /srv/frontend ci && npm --prefix /srv/frontend run build

ENV DATA_DIR=/data PYTHONPATH=/srv/app
VOLUME /data
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
