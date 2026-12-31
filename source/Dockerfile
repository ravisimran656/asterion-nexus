ARG BASE=python:3.12-slim
FROM ${BASE}
WORKDIR /app
COPY model model
COPY backend backend
COPY frontend frontend
RUN useradd --system --uid 10001 nexus && mkdir /data && chown nexus /data
USER nexus
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 NEXUS_DB=/data/nexus.sqlite3 PORT=8000
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=5s CMD ["python3", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health', timeout=3)"]
CMD ["sh", "-c", "exec python3 -m backend.server --host 0.0.0.0 --port ${PORT}"]
