#!/usr/bin/env python3
"""Phase 1 host stub enroller (no eBPF yet — Phase 3).

Enrolls a Linux host with the control plane over mTLS and sends 30 s
heartbeats (hostname, kernel version, BTF presence). Uses the same client
code as the SDK, so both paths exercise the same mTLS identity.

Usage:
  python agent/host-daemon/enroll.py \
    --control-plane-url https://localhost:8443 \
    --cert infra/certs/out/node-host-01.crt \
    --key infra/certs/out/node-host-01.key \
    --ca infra/certs/out/ca.crt
"""

from __future__ import annotations

import argparse
import logging
import socket
import sys
import time

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("ai-lab-host-daemon")


def main() -> int:
    ap = argparse.ArgumentParser(description="Phase 1 host stub enroller")
    ap.add_argument("--control-plane-url", default="https://localhost:8443")
    ap.add_argument("--cert", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--ca", required=True)
    ap.add_argument("--host-id", default=socket.gethostname())
    ap.add_argument("--interval", type=float, default=30.0)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()

    try:
        from ai_lab_guard.guard import Guard
    except ImportError:
        log.error("ai_lab_guard is not installed — pip install -e sdk/python-plugin")
        return 2

    guard = Guard(
        base_url=args.control_plane_url,
        cert=args.cert,
        key=args.key,
        ca=args.ca,
        host_id=args.host_id,
        workload_id="host-daemon",
        app_name="host-daemon",
        interval_seconds=args.interval,
    )
    guard.start()
    log.info("enrolled/registered host %s; heartbeating every %.0fs", args.host_id, args.interval)
    if args.once:
        guard.stop()
        return 0
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    guard.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
