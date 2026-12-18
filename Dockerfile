FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Hugging Face Spaces roda o container como usuário não-root (uid 1000) e
# espera o app na porta 7860. O SQLite da demo fica em /tmp (sempre
# gravável); em produção, DATABASE_URL externa (PostgreSQL) sobrescreve.
RUN mkdir -p /tmp/data && chmod 777 /tmp/data && chown -R 1000:1000 /app
ENV DATABASE_URL=sqlite:////tmp/data/app.db

EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
