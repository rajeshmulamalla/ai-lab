# Phase 1 lab commands

.PHONY: certs lab-up lab-down lab-logs verify-phase1

certs:
	$(MAKE) -C infra/certs all

lab-up: certs
	docker compose up -d --build

lab-down:
	docker compose down

lab-logs:
	docker compose logs -f

verify-phase1:
	bash scripts/verify-phase1.sh
