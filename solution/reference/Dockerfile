# Relay app image (reference only; not executed on the authoring host: no Docker there).
FROM python:3.12-slim
WORKDIR /workspace
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PYTHONUTF8=1 RELAY_DB_HOST=db RELAY_DB_PORT=5432 RELAY_DB_USER=postgres RELAY_DB_NAME=relay
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate --noinput && python scripts/seed.py --scale small && python manage.py runserver 0.0.0.0:8000 --noreload"]
