FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
# tesseract-ocr = mesin OCR (membaca tulisan dari gambar)
# tesseract-ocr-ind / -eng = kamus bahasa Indonesia & Inggris agar hasil baca lebih akurat (FR-RKM-004)
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libpq-dev \
        tesseract-ocr tesseract-ocr-ind tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
# Perintah start untuk hosting (Back4app): siapkan tabel, isi data demo (dilewati bila sudah ada), jalankan API.
# docker-compose.yml memakai perintahnya sendiri, jadi baris ini tidak memengaruhi Docker di laptop.
CMD sh -c "alembic upgrade head && python -m seed.generate --seed 42 --if-empty && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"
