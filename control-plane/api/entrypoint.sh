#!/bin/sh
# Control plane entrypoint: run migrations, then serve — over mTLS when the
# cert material exists (make certs), plain HTTP otherwise (unit-test mode).
set -e

alembic -c db/migrations/alembic.ini upgrade head

SSL_ARGS=""
if [ -n "$SSL_CERTFILE" ] && [ -f "$SSL_CERTFILE" ] \
   && [ -n "$SSL_KEYFILE" ] && [ -f "$SSL_KEYFILE" ] \
   && [ -n "$SSL_CA_CERTS" ] && [ -f "$SSL_CA_CERTS" ]; then
  echo "mTLS: requiring client certificates signed by $SSL_CA_CERTS"
  # 2 == ssl.CERT_REQUIRED (uvicorn accepts the raw enum value)
  SSL_ARGS="--ssl-certfile $SSL_CERTFILE --ssl-keyfile $SSL_KEYFILE --ssl-ca-certs $SSL_CA_CERTS --ssl-cert-reqs 2"
else
  echo "WARNING: TLS material not found — serving plain HTTP (local lab without 'make certs')"
fi

exec uvicorn ai_lab_control.main:app --host 0.0.0.0 --port 8443 $SSL_ARGS
