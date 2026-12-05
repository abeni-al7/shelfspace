FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY pyproject.toml ./
COPY shelfspace ./shelfspace
RUN pip install --no-cache-dir . && useradd --system --uid 10001 app
COPY web ./web
USER app
EXPOSE 8000
# One process on purpose: spend lives in this process's memory (see README, "Scaling out").
CMD ["uvicorn", "shelfspace.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "20"]
