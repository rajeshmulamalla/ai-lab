# Dev CA & mTLS bootstrap (Phase 1 lab)

Internal development CA for the local compose lab. Everything generated lives
in `out/` and is **gitignored** — only the scripts are tracked. Root CA keys
never leave the machine that generated them (per the platform's IP/security
hygiene rules; production signing moves offline in a later phase).

## Usage

```bash
make -C infra/certs all                    # CA + server cert + rag-chatbot node cert
make -C infra/certs issue-node NAME=foo    # mint another node client cert
make -C infra/certs clean                  # start over
```

Then `make lab-up` from the repo root. The control plane picks the material
up from `out/` (mounted at `/certs`) and starts requiring client
certificates; until then it serves plain HTTP with a loud warning.

## What is what

| File | Purpose |
|------|---------|
| `out/ca.crt` | Dev CA certificate (trust anchor for clients and the server) |
| `out/ca.key` | Dev CA private key — gitignored, never leaves this machine |
| `out/server.{crt,key}` | Control plane TLS identity (`CN=control-plane`, SAN: `control-plane`, `localhost`, `127.0.0.1`) |
| `out/node-<name>.{crt,key}` | Node/client identity (`CN=<name>`, clientAuth EKU) |
