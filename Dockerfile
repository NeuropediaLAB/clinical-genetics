FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data PUBLIC_DIR=/app/public PORT=8080
WORKDIR /app
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home app \
    && mkdir -p /data /opt/seed /app/public && chown app:app /data
COPY --chmod=0444 server.py structured_entries.py /app/
COPY --chmod=0444 index.html /app/public/
COPY --chmod=0444 *.pdf /app/public/
COPY --chmod=0444 docker/seed/genetics_reference.db docker/seed/structured_entries.json /opt/seed/
COPY --chmod=0444 docker/entrypoint.py /app/entrypoint.py
USER 10001:10001
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD ["python", "-c", "import json,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/stats',timeout=3)); assert d['total_entries'] > 0 and d['total_entries']==d['fts_entries']"]
ENTRYPOINT ["python", "/app/entrypoint.py"]
