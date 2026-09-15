FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[postgres]"

# Run as an unprivileged user; SQLite data (when no DATABASE_URL is set) goes to /app/instance.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/instance \
    && chown app:app /app/instance
USER app

ENV FLASK_APP=cti_clusterer \
    CTI_INSTANCE_PATH=/app/instance

EXPOSE 8000

# --preload creates the database tables once, before the workers start.
CMD ["gunicorn", "--preload", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "120", \
     "--access-logfile", "-", "cti_clusterer:create_app()"]
