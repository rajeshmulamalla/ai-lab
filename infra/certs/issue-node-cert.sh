#!/usr/bin/env bash
# Mint a node (client) certificate from the dev CA.
# usage: issue-node-cert.sh <out-dir> <node-name>
set -euo pipefail

OUT="$1"
NAME="$2"

if [ ! -f "$OUT/ca.key" ] || [ ! -f "$OUT/ca.crt" ]; then
  echo "error: $OUT/ca.key not found — run init-ca.sh first" >&2
  exit 1
fi

if [ -f "$OUT/node-$NAME.crt" ]; then
  echo "-> reusing existing node-$NAME certificate"
  exit 0
fi

openssl genrsa -out "$OUT/node-$NAME.key" 2048
openssl req -new -key "$OUT/node-$NAME.key" -out "$OUT/node-$NAME.csr" -subj "/CN=$NAME"
printf "extendedKeyUsage=clientAuth\n" > "$OUT/node-$NAME.ext"
openssl x509 -req -in "$OUT/node-$NAME.csr" -CA "$OUT/ca.crt" -CAkey "$OUT/ca.key" \
  -CAcreateserial -out "$OUT/node-$NAME.crt" -days 825 -sha256 \
  -extfile "$OUT/node-$NAME.ext"
rm -f "$OUT/node-$NAME.csr" "$OUT/node-$NAME.ext"

echo "issued node certificate: $OUT/node-$NAME.crt (CN=$NAME)"
