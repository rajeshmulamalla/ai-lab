#!/usr/bin/env bash
# Internal dev CA + control-plane server certificate (Phase 1 lab).
# Everything lands in out/ (gitignored). Requires openssl (macOS LibreSSL ok).
set -euo pipefail

OUT="$(cd "$(dirname "$0")" && pwd)/out"
CA_DAYS="${CA_DAYS:-3650}"
CERT_DAYS="${CERT_DAYS:-825}"

mkdir -p "$OUT"

if [ ! -f "$OUT/ca.key" ]; then
  echo "-> generating dev CA (CN=ai-lab dev CA)"
  openssl genrsa -out "$OUT/ca.key" 4096
  openssl req -x509 -new -nodes -key "$OUT/ca.key" -sha256 -days "$CA_DAYS" \
    -out "$OUT/ca.crt" -subj "/CN=ai-lab dev CA"
else
  echo "-> reusing existing dev CA"
fi

if [ ! -f "$OUT/server.crt" ]; then
  echo "-> issuing control-plane server certificate"
  openssl genrsa -out "$OUT/server.key" 2048
  openssl req -new -key "$OUT/server.key" -out "$OUT/server.csr" \
    -subj "/CN=control-plane"
  printf "subjectAltName=DNS:control-plane,DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n" \
    > "$OUT/server.ext"
  openssl x509 -req -in "$OUT/server.csr" -CA "$OUT/ca.crt" -CAkey "$OUT/ca.key" \
    -CAcreateserial -out "$OUT/server.crt" -days "$CERT_DAYS" -sha256 \
    -extfile "$OUT/server.ext"
  rm -f "$OUT/server.csr" "$OUT/server.ext"
else
  echo "-> reusing existing server certificate"
fi

echo "CA material ready in $OUT"
