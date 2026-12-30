# Build context is ./control-plane (see compose.yaml) — paths below are
# relative to that directory.
FROM python:3.11-slim

WORKDIR /srv

COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api ./api
RUN pip install --no-cache-dir ./api

COPY db ./db
COPY api/entrypoint.sh .
RUN chmod +x entrypoint.sh

# Runs migrations, then serves — over mTLS when cert material exists
# (see entrypoint.sh), plain HTTP otherwise.
ENTRYPOINT ["./entrypoint.sh"]
