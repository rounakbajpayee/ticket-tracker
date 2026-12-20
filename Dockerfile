FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TICKET_TRACKER_HOST=0.0.0.0 \
    TICKET_TRACKER_PORT=8765 \
    TICKET_TRACKER_SESSION_DB=/data/sessions.db \
    TICKET_TRACKER_CONFIG_OVERRIDE=/data/config.json

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY app.py config.json ./
COPY web ./web
RUN pip install --no-cache-dir -e . && useradd --uid 1000 --create-home appuser && mkdir /data && chown appuser /data && chmod 700 /data

USER appuser
VOLUME ["/data"]
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=4)"
CMD ["python", "app.py"]
