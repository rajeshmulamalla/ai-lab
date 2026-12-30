# Host agent (Patchless Mitigation Platform — Phase 3)

Lightweight Linux daemon enforcing kernel-level observability and eBPF/LSM
sandboxing, reconciling signed profiles over mTLS.

Phase 1 ships only a stub enroller (`enroll.py`): enroll + heartbeat host
facts (kernel version, BTF presence). Real eBPF/LSM probes arrive in Phase 3.
