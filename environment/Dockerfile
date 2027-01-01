# Harbor task environment image — reference only (not executed on the authoring host: no Docker on Windows dev box).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-16 postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY task/initial/ /workspace/
RUN pip install --no-cache-dir -r requirements.txt
ENV PYTHONUTF8=1 RELAY_DB_HOST=db RELAY_DB_PORT=5432 RELAY_DB_USER=postgres RELAY_DB_NAME=relay
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate --noinput && python scripts/seed.py --scale small && python manage.py runserver 0.0.0.0:8000 --noreload"]
