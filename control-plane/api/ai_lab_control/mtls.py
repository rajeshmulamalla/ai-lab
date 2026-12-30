"""Best-effort client-certificate fingerprinting.

TLS enforcement happens at uvicorn (--ssl-certfile/--ssl-keyfile/
--ssl-ca-certs with --ssl-cert-reqs=CERT_REQUIRED): unauthenticated or
untrusted connections are refused before any request handler runs. The peer
certificate is not standardized in the ASGI scope, so this helper reads it
from the underlying transport when available (uvicorn exposes it via the
connection's ssl object); if not, the fingerprint stays empty.
"""

from __future__ import annotations

import hashlib

from fastapi import Request


def _fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def client_fingerprint(request: Request) -> str:
    transport = request.scope.get("transport") or getattr(request, "transport", None)
    if transport is None:
        return ""
    try:
        ssl_object = transport.get_extra_info("ssl_object")
        der = transport.get_extra_info("ssl_object").getpeercert(binary_form=True) \
            if ssl_object else None
        if not der:
            # some servers expose the raw binary cert under a different key
            der = transport.get_extra_info("peercert_binary")
        return _fingerprint(der) if der else ""
    except Exception:
        return ""
